"""Comparação de entidades: /api/front/compare/, análises guardadas (backoffice) e /api/front/comparisons/."""

import pytest
from django.contrib.auth import get_user_model
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from core.models import Actor
from entities.models import Comparison, Entity
from tests.test_analysis import fake  # noqa: F401
from tests.test_front import corpus  # noqa: F401

pytestmark = pytest.mark.django_db


@pytest.fixture
def ids(corpus):
    return [Entity.objects.get(canonical_name=n).pk for n in ("Ana Costa", "Rui Lopes")]


@pytest.fixture
def backoffice(seeded):
    u = get_user_model().objects.create_user("editor", password="x")
    Actor.objects.create(user=u, kind="human")
    c = APIClient()
    c.credentials(HTTP_AUTHORIZATION=f"Token {Token.objects.create(user=u).key}")
    return c


def get(path):
    return APIClient().get(path)


def test_compara_duas_entidades(ids):
    ana, rui = ids
    r = get(f"/api/front/compare/?e={ana},{rui}&days=7")
    assert r.status_code == 200
    d = r.json()
    assert d["period"]["days"] == 7 and [e["id"] for e in d["entities"]] == [ana, rui]
    a, b = d["entities"]
    # corpus: Ana e Rui aparecem juntos em 3 notícias (2 de política, 1 de desporto).
    assert a["n_articles"] == b["n_articles"] == 3 and a["share"] == b["share"] == 0.5
    assert a["sentiment"] == {"positivo": 1, "neutro": 2, "negativo": 0}
    assert b["sentiment"] == {"positivo": 1, "neutro": 1, "negativo": 1}
    assert a["tone_avg"] > b["tone_avg"]
    assert set(a["sites"]) == {"jn", "observador"} and a["sites"]["jn"]["n"] == 2
    assert len(a["series"]) == 7 and sum(p["n"] for p in a["series"]) == 3
    assert d["pairs"] == [{"a": ana, "b": rui, "n": 3}]
    assert len(d["together"]) == 3 and all("entities" in c for c in d["together"])
    shared = {t["name"]: t["by_entity"] for t in d["shared_topics"]}
    assert any(v == {str(ana): 2, str(rui): 2} for v in shared.values())


def test_periodo_exclui_noticias_fora(ids):
    """Hoje só: a notícia de desporto (30 h atrás) pode cair fora; nunca entram datas futuras nem negativas."""
    ana, rui = ids
    d = get(f"/api/front/compare/?e={ana},{rui}&days=1").json()
    assert d["period"]["days"] == 1 and d["entities"][0]["n_articles"] <= 3


@pytest.mark.parametrize("qs", ["e=1", "e=a,b", "e=999998,999999", "e={ana},{rui}&days=0",
                                "e={ana},{rui}&since=2026-02-01&until=2026-01-01"])
def test_pedidos_invalidos(ids, qs):
    ana, rui = ids
    assert get("/api/front/compare/?" + qs.format(ana=ana, rui=rui)).status_code == 400


def test_maximo_de_entidades_configuravel(ids):
    from tests.test_analysis import set_param

    set_param("compare.max_entities", 1)
    assert get(f"/api/front/compare/?e={ids[0]},{ids[1]}").status_code == 400


def test_analise_guardada_no_backoffice_aparece_no_front(ids, backoffice):
    r = backoffice.post("/api/comparisons/", {"title": "Ana vs Rui", "description": "Teste", "entities": ids,
                                              "days": 30}, format="json")
    assert r.status_code == 201, r.json()
    cid = r.json()["id"]
    assert Comparison.objects.get(pk=cid).created_by.username == "editor"

    lst = get("/api/front/comparisons/").json()["results"]
    assert [c["title"] for c in lst] == ["Ana vs Rui"] and {e["id"] for e in lst[0]["entities"]} == set(ids)
    det = get(f"/api/front/comparisons/{cid}/").json()
    assert det["days"] == 30 and det["data"]["entities"][0]["n_articles"] == 3

    backoffice.patch(f"/api/comparisons/{cid}/", {"published": False}, format="json")
    assert get("/api/front/comparisons/").json()["results"] == []
    assert get(f"/api/front/comparisons/{cid}/").status_code == 404


def test_backoffice_valida_entidades_e_periodo(ids, backoffice):
    assert backoffice.post("/api/comparisons/", {"title": "x", "entities": ids[:1], "days": 30},
                           format="json").status_code == 400
    assert backoffice.post("/api/comparisons/", {"title": "x", "entities": ids}, format="json").status_code == 400
    r = backoffice.post("/api/comparisons/", {"title": "x", "entities": ids, "since": "2026-11-01",
                                              "until": "2026-11-30"}, format="json")
    assert r.status_code == 201
    assert get(f"/api/front/comparisons/{r.json()['id']}/").json()["data"]["period"]["days"] == 30


def test_escrita_exige_autenticacao(ids):
    assert APIClient().post("/api/comparisons/", {"title": "x", "entities": ids, "days": 7},
                            format="json").status_code == 401
