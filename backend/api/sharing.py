"""Notícias iguais entre meios (front-office `#/iguais`), a partir dos clusters de duplicados (duplicates/).

Um cluster junta notícias de meios diferentes com texto quase igual (MinHash ≥ `duplicates.threshold`); cada membro
guarda a similaridade com o original (a 1.ª publicação). No período:
- por meio: notícias, quantas têm uma igual noutro meio (% partilhada), quantas são o original e quantas réplicas;
- matriz A → B: % das notícias de A que também saíram em B, e a similaridade média do par;
- os clusters mais recentes, com o original, as réplicas e a % de cada uma.

Similaridade de um par: se um dos dois é o original, é a similaridade do outro (medida); entre duas réplicas é uma
aproximação, o mínimo das duas similaridades com o original (`pair_similarity`).
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date
from itertools import combinations

from django.db.models import Count, Q

from api.compare import limits
from api.front import P, _active_articles, _t
from duplicates.models import Cluster, ClusterMember
from sources.models import Site


def pair_similarity(a: dict, b: dict) -> float:
    if a["is_original"]:
        return b["similarity"]
    if b["is_original"]:
        return a["similarity"]
    return min(a["similarity"], b["similarity"])


def sharing(d0: date, d1: date) -> dict:
    sites = list(Site.objects.filter(active=True).order_by("name").values("slug", "name"))
    slugs = [s["slug"] for s in sites]
    in_period = _active_articles().filter(t__date__gte=d0, t__date__lte=d1, site__slug__in=slugs)
    totals = dict(in_period.values("site__slug").annotate(n=Count("pk")).values_list("site__slug", "n"))

    rows = list(ClusterMember.objects.filter(article__in=in_period.values("pk"))
                .values("cluster_id", "article_id", "article__site__slug", "similarity", "is_original",
                        "article__published_at", "article__first_seen_at"))
    by_cluster: dict[int, list[dict]] = defaultdict(list)
    for r in rows:
        by_cluster[r["cluster_id"]].append(r)
    # Só contam clusters com mais de um meio dentro do período.
    by_cluster = {c: m for c, m in by_cluster.items() if len({x["article__site__slug"] for x in m}) > 1}

    shared, originals, replicas = defaultdict(set), defaultdict(int), defaultdict(int)
    pair_arts: dict[tuple[str, str], set] = defaultdict(set)
    pair_sims: dict[tuple[str, str], list] = defaultdict(list)
    for members in by_cluster.values():
        for m in members:
            s = m["article__site__slug"]
            shared[s].add(m["article_id"])
            if m["is_original"]:
                originals[s] += 1
            else:
                replicas[s] += 1
        for a, b in combinations(members, 2):
            sa, sb = a["article__site__slug"], b["article__site__slug"]
            if sa == sb:
                continue
            pair_arts[(sa, sb)].add(a["article_id"])
            pair_arts[(sb, sa)].add(b["article_id"])
            sim = pair_similarity(a, b)
            pair_sims[(sa, sb)].append(sim)
            pair_sims[(sb, sa)].append(sim)

    def pct(n, d):
        return round(n / d, 3) if d else None

    per_site = [{
        "site": s["slug"], "name": s["name"], "n_articles": totals.get(s["slug"], 0),
        "n_shared": len(shared[s["slug"]]), "pct_shared": pct(len(shared[s["slug"]]), totals.get(s["slug"], 0)),
        "n_original": originals[s["slug"]], "n_replica": replicas[s["slug"]],
    } for s in sites]
    matrix = [{
        "from": a, "to": b, "n": len(pair_arts[(a, b)]), "pct": pct(len(pair_arts[(a, b)]), totals.get(a, 0)),
        "similarity_avg": round(sum(pair_sims[(a, b)]) / len(pair_sims[(a, b)]), 3) if pair_sims[(a, b)] else None,
    } for a in slugs for b in slugs if a != b]

    # Mais recentes = a publicação mais recente do grupo (published_at, ou first_seen_at sem data).
    newest = {c: max(x["article__published_at"] or x["article__first_seen_at"] for x in m) for c, m in by_cluster.items()}
    recent_ids = sorted(by_cluster, key=lambda c: newest[c], reverse=True)
    recent_ids = recent_ids[: int(P("front.duplicates_clusters_limit"))]
    clusters = {c.pk: c for c in Cluster.objects.filter(pk__in=recent_ids)}
    arts = {a.pk: a for a in in_period.filter(pk__in=[x["article_id"] for c in recent_ids for x in by_cluster[c]])}
    out_clusters = []
    for cid in recent_ids:
        members = sorted(by_cluster[cid], key=lambda x: (not x["is_original"], _t(arts[x["article_id"]])))
        out_clusters.append({
            "id": cid, "origin": clusters[cid].origin,
            "members": [{"article": m["article_id"], "site": m["article__site__slug"],
                         "title": arts[m["article_id"]].title, "url": arts[m["article_id"]].canonical_url,
                         "published_at": _t(arts[m["article_id"]]), "is_original": m["is_original"],
                         "similarity": round(m["similarity"], 3)} for m in members],
        })
    n_total = sum(totals.values())
    n_shared = sum(len(v) for v in shared.values())
    return {
        "period": {"since": d0.isoformat(), "until": d1.isoformat(), "days": (d1 - d0).days + 1},
        "limits": {k: v for k, v in limits().items() if k in ("max_days", "default_days")},
        "threshold": float(P("duplicates.threshold")),
        "totals": {"n_articles": n_total, "n_shared": n_shared, "pct_shared": pct(n_shared, n_total),
                   "n_clusters": len(by_cluster),
                   "by_origin": dict(Cluster.objects.filter(pk__in=list(by_cluster)).values("origin")
                                     .annotate(n=Count("pk")).values_list("origin", "n"))},
        "sites": per_site,
        "matrix": matrix,
        "clusters": out_clusters,
    }
