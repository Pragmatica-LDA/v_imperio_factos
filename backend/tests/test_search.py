"""Pesquisa do front-office: Typesense (pedidos, ordem, sincronização) e o fallback para o Postgres."""

import json

import httpx
import pytest
from rest_framework.test import APIClient

from api import search
from entities.models import Entity
from tests.test_analysis import fake, set_param  # noqa: F401
from tests.test_front import corpus  # noqa: F401

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def ts_settings(settings):
    settings.TYPESENSE_URL = "http://typesense.test:8108"
    settings.TYPESENSE_API_KEY = "k"
    settings.TYPESENSE_PREFIX = "t_"


def fake_typesense(hits: dict[str, list[int]], seen: list | None = None):
    """Typesense falso: devolve `hits` por coleção e guarda os pedidos em `seen`."""
    def handler(req: httpx.Request) -> httpx.Response:
        assert req.headers["X-TYPESENSE-API-KEY"] == "k"
        if seen is not None:
            seen.append(req)
        path = req.url.path
        if path.endswith("/documents/search"):
            coll = path.split("/")[2].removeprefix("t_")
            return httpx.Response(200, json={"hits": [{"document": {"id": str(i)}} for i in hits.get(coll, [])]})
        if path.endswith("/documents/import"):
            n = len([x for x in req.content.decode().splitlines() if x])
            return httpx.Response(200, text="\n".join(['{"success": true}'] * n))
        if req.method == "GET" and path.startswith("/collections/"):
            return httpx.Response(404, json={"message": "Not Found"})
        return httpx.Response(201, json={})
    return httpx.Client(base_url="http://typesense.test:8108", headers={"X-TYPESENSE-API-KEY": "k"},
                        transport=httpx.MockTransport(handler))


def test_pesquisa_pede_tolerancia_a_erros_e_respeita_a_ordem(corpus, monkeypatch):
    ana = Entity.objects.get(canonical_name="Ana Costa")
    rui = Entity.objects.get(canonical_name="Rui Lopes")
    seen = []
    client = fake_typesense({"entities": [rui.pk, ana.pk]}, seen)
    monkeypatch.setattr(search, "_client", lambda c=None: client)
    set_param("search.num_typos", 2)
    d = APIClient().get("/api/front/search/?q=rui lpes").json()
    assert d["engine"] == "typesense"
    assert [e["name"] for e in d["entities"]] == ["Rui Lopes", "Ana Costa"]   # a ordem do Typesense
    ent_req = next(r for r in seen if "/t_entities/" in r.url.path)
    p = ent_req.url.params
    assert p["query_by"] == "name,aliases" and p["num_typos"] == "2" and p["prefix"] == "true"
    assert p["filter_by"] == "status:!=merged"


def test_sem_typesense_usa_o_postgres(corpus, monkeypatch):
    def boom(c=None):
        return httpx.Client(transport=httpx.MockTransport(lambda r: (_ for _ in ()).throw(httpx.ConnectError("x"))),
                            base_url="http://typesense.test:8108")
    monkeypatch.setattr(search, "_client", boom)
    d = APIClient().get("/api/front/search/?q=Ana").json()
    assert d["engine"] == "postgres" and [e["name"] for e in d["entities"]] == ["Ana Costa"]


def test_desligado_por_parametro(corpus):
    set_param("search.enabled", False)
    assert APIClient().get("/api/front/search/?q=Ana").json()["engine"] == "postgres"


def test_sync_indexa_entidades_com_aliases_temas_e_noticias(corpus, monkeypatch):
    from django.core.cache import cache

    cache.clear()
    seen = []
    client = fake_typesense({}, seen)
    r = search.sync(client=client)
    assert r["failed"] == 0 and r["entities"] >= 2 and r["articles"] == 4
    created = {json.loads(x.content)["name"] for x in seen if x.method == "POST" and x.url.path == "/collections"}
    assert created == {"t_entities", "t_topics", "t_articles"}
    docs = [json.loads(line) for x in seen if x.url.path == "/collections/t_entities/documents/import"
            for line in x.content.decode().splitlines()]
    ana = next(d for d in docs if d["name"] == "Ana Costa")
    assert ana["n"] == 3 and ana["status"] and isinstance(ana["aliases"], list)
    # Sincronização seguinte, fora da margem de 60 s: sem notícias novas nem versões novas, não reenvia notícias.
    from datetime import timedelta

    from django.utils import timezone

    cache.set(search.LAST_SYNC_KEY, (timezone.now() + timedelta(minutes=5)).isoformat(), None)
    assert search.sync(client=client)["articles"] == 0
