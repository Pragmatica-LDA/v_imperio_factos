"""Pesquisa do front-office no Typesense: entidades (nome + aliases), temas e títulos de notícias.

Porquê Typesense: tolerância a erros ("montenrgro" → Montenegro) e acentos ignorados ("andre" → André), com prefixo
enquanto se escreve. O Typesense normaliza os diacríticos por omissão (locale vazio), por isso não é preciso guardar
uma versão sem acentos.

Sincronização (`sync`, tarefa periódica `api.tasks.sync_search`):
- entidades e temas: upsert de todos a cada execução (são poucos milhares; o nº de menções muda sempre);
- notícias: as novas (id > último indexado) e as que tiveram versão nova desde a última sincronização.
Os documentos levam `status`; as entidades/temas fundidos e as notícias não activas são filtrados na pesquisa.
`reindex()` apaga e recria as coleções (comando `manage.py search_reindex`).

Se o Typesense falhar, `SearchView` volta à pesquisa no Postgres (sem tolerância a erros), e o erro fica no log.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta

import httpx
from django.conf import settings
from django.core.cache import cache
from django.db.models import Count, Q
from django.utils import timezone

from core import parameters

log = logging.getLogger(__name__)

SCHEMAS = {
    "entities": {"fields": [
        {"name": "name", "type": "string"},
        {"name": "aliases", "type": "string[]"},
        {"name": "type", "type": "string", "facet": True},
        {"name": "status", "type": "string"},
        {"name": "n", "type": "int32"},
    ], "default_sorting_field": "n"},
    "topics": {"fields": [
        {"name": "name", "type": "string"},
        {"name": "status", "type": "string"},
        {"name": "temperature", "type": "float"},
    ], "default_sorting_field": "temperature"},
    "articles": {"fields": [
        {"name": "title", "type": "string"},
        {"name": "site", "type": "string", "facet": True},
        {"name": "status", "type": "string"},
        {"name": "t", "type": "int64"},
    ], "default_sorting_field": "t"},
}
LAST_SYNC_KEY = "search:last_sync"
LAST_ARTICLE_KEY = "search:last_article_id"


class SearchUnavailable(Exception):
    pass


def P(key):
    return parameters.get(key)


def collection(name: str) -> str:
    return f"{settings.TYPESENSE_PREFIX}{name}"


def _client(client: httpx.Client | None = None) -> httpx.Client:
    return client or httpx.Client(base_url=settings.TYPESENSE_URL.rstrip("/"),
                                  headers={"X-TYPESENSE-API-KEY": settings.TYPESENSE_API_KEY},
                                  timeout=float(P("search.timeout_s")))


def _check(resp: httpx.Response) -> httpx.Response:
    if resp.status_code >= 400:
        raise SearchUnavailable(f"Typesense {resp.status_code}: {resp.text[:300]}")
    return resp


# --- Coleções e documentos ----------------------------------------------------------------------------------------

def ensure_collections(client: httpx.Client | None = None, drop: bool = False) -> list[str]:
    c = _client(client)
    created = []
    for name, schema in SCHEMAS.items():
        full = collection(name)
        if drop:
            c.delete(f"/collections/{full}")
        if c.get(f"/collections/{full}").status_code == 404:
            _check(c.post("/collections", json={"name": full, **schema}))
            created.append(full)
    return created


def _import(c: httpx.Client, name: str, docs: list[dict]) -> int:
    """Upsert em lote (JSONL). Devolve quantos falharam (ficam no log)."""
    if not docs:
        return 0
    body = "\n".join(json.dumps(d, ensure_ascii=False) for d in docs)
    resp = _check(c.post(f"/collections/{collection(name)}/documents/import", params={"action": "upsert"},
                         content=body.encode(), headers={"Content-Type": "text/plain"}))
    failed = [line for line in resp.text.splitlines() if line and not json.loads(line).get("success")]
    if failed:
        log.warning("Typesense: %s documentos de %s falharam (ex.: %s)", len(failed), name, failed[0][:300])
    return len(failed)


def entity_docs(qs=None) -> list[dict]:
    from entities.models import Entity, EntityAlias

    qs = qs if qs is not None else Entity.objects.all()
    rows = qs.annotate(n_mentions=Count("mentions")).values("pk", "canonical_name", "type", "status", "n_mentions")
    aliases: dict[int, list[str]] = {}
    for eid, alias in EntityAlias.objects.filter(entity__in=qs).values_list("entity_id", "alias"):
        aliases.setdefault(eid, []).append(alias)
    return [{"id": str(r["pk"]), "name": r["canonical_name"], "type": r["type"] or "", "status": r["status"] or "",
             "n": r["n_mentions"], "aliases": sorted(set(aliases.get(r["pk"], [])) - {r["canonical_name"]})}
            for r in rows]


def topic_docs() -> list[dict]:
    from topics.models import Topic

    return [{"id": str(pk), "name": name, "status": status or "", "temperature": float(temp or 0)}
            for pk, name, status, temp in Topic.objects.values_list("pk", "name", "status", "temperature")]


def article_docs(qs) -> list[dict]:
    out = []
    for pk, title, slug, status, pub, seen in qs.values_list("pk", "title", "site__slug", "status", "published_at",
                                                             "first_seen_at"):
        if title:
            out.append({"id": str(pk), "title": title, "site": slug, "status": status,
                        "t": int((pub or seen).timestamp())})
    return out


def sync(full: bool = False, client: httpx.Client | None = None) -> dict:
    """Actualiza o índice. `full`: todas as notícias (senão só as novas e as com versão nova desde a última vez)."""
    from crawl.models import Article

    c = _client(client)
    ensure_collections(c)
    # Estado na cache (Redis): se for despejado, a próxima sincronização é completa (idempotente).
    now = timezone.now()
    last_sync = cache.get(LAST_SYNC_KEY)
    last_id = int(cache.get(LAST_ARTICLE_KEY) or 0)
    if full or last_sync is None:
        arts = Article.objects.all()
    else:
        since = datetime.fromisoformat(last_sync)
        since -= timedelta(seconds=60)   # margem para transacções que terminaram durante a última sincronização
        arts = Article.objects.filter(Q(pk__gt=last_id) | Q(versions__created_at__gte=since)).distinct()
    batch = int(P("search.import_batch"))
    failed, n_arts = 0, 0
    ents, tops = entity_docs(), topic_docs()
    for i in range(0, len(ents), batch):
        failed += _import(c, "entities", ents[i:i + batch])
    for i in range(0, len(tops), batch):
        failed += _import(c, "topics", tops[i:i + batch])
    max_id = last_id
    for start in range(0, arts.count(), batch):
        chunk = list(arts.order_by("pk")[start:start + batch])
        docs = article_docs(Article.objects.filter(pk__in=[a.pk for a in chunk]))
        failed += _import(c, "articles", docs)
        n_arts += len(docs)
        max_id = max([max_id] + [a.pk for a in chunk])
    cache.set(LAST_SYNC_KEY, now.isoformat(), None)
    cache.set(LAST_ARTICLE_KEY, max_id, None)
    return {"entities": len(ents), "topics": len(tops), "articles": n_arts, "failed": failed}


def reindex(client: httpx.Client | None = None) -> dict:
    c = _client(client)
    ensure_collections(c, drop=True)
    cache.delete_many([LAST_SYNC_KEY, LAST_ARTICLE_KEY])
    return sync(full=True, client=c)


# --- Pesquisa -------------------------------------------------------------------------------------------------------

def _search(c: httpx.Client, name: str, q: str, query_by: str, limit: int, **extra) -> list[int]:
    params = {
        "q": q, "query_by": query_by, "per_page": limit, "prefix": "true",
        "num_typos": str(P("search.num_typos")),
        "min_len_1typo": int(P("search.min_len_1typo")), "min_len_2typo": int(P("search.min_len_2typo")),
        "typo_tokens_threshold": limit, "drop_tokens_threshold": 0, **extra,
    }
    data = _check(c.get(f"/collections/{collection(name)}/documents/search", params=params)).json()
    return [int(h["document"]["id"]) for h in data.get("hits", [])]


def search(q: str, client: httpx.Client | None = None) -> dict[str, list[int]]:
    """IDs por coleção, pela ordem de relevância do Typesense. Lança SearchUnavailable se o Typesense falhar."""
    if not P("search.enabled") or not settings.TYPESENSE_API_KEY:
        raise SearchUnavailable("pesquisa Typesense desligada (search.enabled ou TYPESENSE_API_KEY)")
    c = _client(client)
    try:
        return {
            "entities": _search(c, "entities", q, "name,aliases", int(P("search.entities_limit")),
                                query_by_weights="2,1", filter_by="status:!=merged",
                                sort_by="_text_match:desc,n:desc"),
            "topics": _search(c, "topics", q, "name", int(P("search.topics_limit")),
                              filter_by="status:!=merged", sort_by="_text_match:desc,temperature:desc"),
            "articles": _search(c, "articles", q, "title", int(P("search.articles_limit")),
                                filter_by="status:=active", sort_by="_text_match:desc,t:desc"),
        }
    except httpx.HTTPError as exc:
        raise SearchUnavailable(f"Typesense: {type(exc).__name__}: {exc}") from exc
    finally:
        if client is None:
            c.close()
