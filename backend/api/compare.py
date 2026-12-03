"""Comparação de entidades (front-office `#/comparar` e análises guardadas `entities.Comparison`).

Para cada entidade, no período: notícias (última análise de cada notícia activa), quota de atenção, sentimento,
tom médio (sentiment_score, ou ±1/0 pelo rótulo), por meio, série diária, tipos de peça, papéis, cargos e temas.
Em conjunto: pares de entidades na mesma notícia, temas partilhados e as notícias que citam várias.
As datas das notícias são `published_at` (ou `first_seen_at`), em hora de Lisboa.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import date, timedelta
from itertools import combinations

from django.utils import timezone
from rest_framework.exceptions import ValidationError

from analysis.models import Analysis
from api.front import P, _active_articles, _t, enrich, latest_analyses
from entities.models import ArticleEntity, Entity
from topics.models import ArticleTopic

SENT = ("positivo", "neutro", "negativo")
SENT_VALUE = {"positivo": 1.0, "neutro": 0.0, "negativo": -1.0}


def parse_ids(raw: str | None) -> list[int]:
    try:
        ids = list(dict.fromkeys(int(x) for x in (raw or "").split(",") if x.strip()))
    except ValueError:
        raise ValidationError({"detail": "e: lista de IDs de entidades separados por vírgulas"})
    return ids


def period(days=None, since=None, until=None, now=None) -> tuple[date, date]:
    """(início, fim) inclusivos, em datas de Lisboa. `days` tem prioridade; sem nada, `compare.default_days`."""
    today = timezone.localtime(now or timezone.now()).date()
    max_days = int(P("compare.max_days"))
    try:
        if days not in (None, ""):
            n = int(days)
            if not 1 <= n <= max_days:
                raise ValueError
            return today - timedelta(days=n - 1), today
        if since or until:
            d0 = date.fromisoformat(str(since)) if since else today - timedelta(days=int(P("compare.default_days")) - 1)
            d1 = date.fromisoformat(str(until)) if until else today
            if d1 < d0 or (d1 - d0).days + 1 > max_days:
                raise ValueError
            return d0, d1
    except (TypeError, ValueError):
        raise ValidationError({"detail": f"período inválido (days 1–{max_days}, ou since ≤ until em AAAA-MM-DD)"})
    n = int(P("compare.default_days"))
    return today - timedelta(days=n - 1), today


def limits() -> dict:
    return {"min_entities": 2, "max_entities": int(P("compare.max_entities")),
            "max_days": int(P("compare.max_days")), "default_days": int(P("compare.default_days"))}


def _tone(scores: list[float]) -> float | None:
    return round(sum(scores) / len(scores), 3) if scores else None


def compare(entity_ids: list[int], d0: date, d1: date) -> dict:
    max_n = int(P("compare.max_entities"))
    if not 2 <= len(entity_ids) <= max_n:
        raise ValidationError({"detail": f"escolhe entre 2 e {max_n} entidades"})
    ents = {e.pk: e for e in Entity.objects.filter(pk__in=entity_ids)}
    if missing := [i for i in entity_ids if i not in ents]:
        raise ValidationError({"detail": f"entidades inexistentes: {missing}"})

    # Notícias activas do período e a última análise de cada uma; só contam menções nessa análise.
    # `t__date` usa o fuso actual (Lisboa).
    tz = timezone.get_current_timezone()
    in_period = _active_articles().filter(t__date__gte=d0, t__date__lte=d1)
    mentions = list(ArticleEntity.objects.filter(entity_id__in=entity_ids, is_location=False,
                                                 analysis__status="done",
                                                 analysis__version__article_id__in=in_period.values("pk"))
                    .values("analysis_id", "analysis__version__article_id", "entity_id", "sentiment",
                            "sentiment_score", "roles", "position_at_time"))
    arts = {a.pk: a for a in in_period.filter(pk__in={m["analysis__version__article_id"] for m in mentions})}
    latest = latest_analyses({m["analysis__version__article_id"] for m in mentions})
    by_ent: dict[int, dict[int, dict]] = defaultdict(dict)   # entidade → artigo → menção
    for m in mentions:
        art = m["analysis__version__article_id"]
        if latest.get(art) == m["analysis_id"]:
            by_ent[m["entity_id"]][art] = m

    aids = {latest[a] for e in by_ent.values() for a in e}
    piece = dict(Analysis.objects.filter(id__in=aids).values_list("id", "piece_type"))
    topics_of: dict[int, list[tuple[int, str]]] = defaultdict(list)
    for an, tid, name in (ArticleTopic.objects.filter(analysis_id__in=aids).exclude(topic__status="merged")
                          .values_list("analysis_id", "topic_id", "topic__name")):
        topics_of[an].append((tid, name))

    days = [d0 + timedelta(days=i) for i in range((d1 - d0).days + 1)]
    total = sum(len(by_ent[i]) for i in entity_ids) or 1
    out, topic_counts, topic_names = [], {}, {}
    for eid in entity_ids:
        e, rows = ents[eid], by_ent[eid]
        score = lambda m: m["sentiment_score"] if m["sentiment_score"] is not None else SENT_VALUE.get(m["sentiment"])
        scores = [s for m in rows.values() if (s := score(m)) is not None]
        sites: dict[str, dict] = {}
        site_scores: dict[str, list] = defaultdict(list)
        for art, m in rows.items():
            slug = arts[art].site.slug
            row = sites.setdefault(slug, {"n": 0, **{k: 0 for k in SENT}})
            row["n"] += 1
            if m["sentiment"] in SENT:
                row[m["sentiment"]] += 1
            if (s := score(m)) is not None:
                site_scores[slug].append(s)
        for slug, row in sites.items():
            row["tone_avg"] = _tone(site_scores[slug])
        per_day = Counter(timezone.localtime(_t(arts[a]), tz).date() for a in rows)
        tc = Counter()
        for art in rows:
            for tid, name in topics_of.get(latest[art], []):
                tc[tid] += 1
                topic_names[tid] = name
        topic_counts[eid] = tc
        out.append({
            "id": eid, "name": e.canonical_name, "type": e.type,
            "n_articles": len(rows), "share": round(len(rows) / total, 3),
            "sentiment": {k: sum(1 for m in rows.values() if m["sentiment"] == k) for k in SENT},
            "tone_avg": _tone(scores),
            "sites": sites,
            "series": [{"date": d.isoformat(), "n": per_day.get(d, 0)} for d in days],
            "piece_types": dict(Counter(piece.get(latest[a]) or "desconhecido" for a in rows).most_common()),
            "roles": dict(Counter(r for m in rows.values() for r in (m["roles"] or [])).most_common(6)),
            "positions": [p for p, _ in Counter(m["position_at_time"] for m in rows.values()
                                                if m["position_at_time"]).most_common(3)],
            "topics": [{"id": t, "name": topic_names[t], "n": n}
                       for t, n in tc.most_common(int(P("compare.topics_limit")))],
        })

    sets = {eid: set(by_ent[eid]) for eid in entity_ids}
    pairs = [{"a": a, "b": b, "n": len(sets[a] & sets[b])} for a, b in combinations(entity_ids, 2)]
    shared = [t for t in topic_names if sum(1 for eid in entity_ids if topic_counts[eid].get(t)) >= 2]
    shared.sort(key=lambda t: -sum(topic_counts[eid].get(t, 0) for eid in entity_ids))
    counts = Counter(a for s in sets.values() for a in s)
    together_ids = sorted((a for a, n in counts.items() if n >= 2), key=lambda a: _t(arts[a]), reverse=True)
    together = enrich([arts[a] for a in together_ids[: int(P("compare.together_limit"))]], with_entities=True)
    return {
        "period": {"since": d0.isoformat(), "until": d1.isoformat(), "days": len(days)},
        "limits": limits(),
        "thresholds": {"tone": float(P("front.tone_threshold"))},
        "entities": out,
        "pairs": pairs,
        "shared_topics": [{"id": t, "name": topic_names[t],
                           "by_entity": {str(eid): topic_counts[eid].get(t, 0) for eid in entity_ids}}
                          for t in shared[: int(P("compare.topics_limit"))]],
        "together": together,
    }


def comparison_period(c) -> tuple[date, date]:
    if c.days:
        return period(days=c.days)
    return period(since=c.since, until=c.until)


def comparison_summary(c) -> dict:
    ents = sorted(c.entities.all(), key=lambda e: e.pk)   # a mesma ordem de data.entities (ids ordenados)
    return {"id": c.pk, "title": c.title, "description": c.description,
            "entities": [{"id": e.pk, "name": e.canonical_name, "type": e.type} for e in ents],
            "days": c.days, "since": c.since.isoformat() if c.since and not c.days else None,
            "until": c.until.isoformat() if c.until and not c.days else None,
            "updated_at": c.updated_at.isoformat()}
