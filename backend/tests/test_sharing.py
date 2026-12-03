"""Notícias iguais entre meios (/api/front/sharing/): % partilhada, matriz e grupos, sobre o take real da Lusa."""

from datetime import timedelta

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from api.sharing import pair_similarity
from duplicates import service
from duplicates.models import ClusterMember
from tests.test_analysis import JN, OBS, make_version

pytestmark = pytest.mark.django_db


@pytest.fixture
def lusa_pair(seeded):
    now = timezone.now()
    jn = make_version(*JN, published_at=now - timedelta(hours=3))
    obs = make_version(*OBS, published_at=now - timedelta(hours=2))
    service.detect(obs.pk)
    service.detect(jn.pk)
    # Uma notícia do Observador sem igual, para a % não ser 100%.
    make_version(OBS[0], "observador_noticia.html", published_at=now - timedelta(hours=1))
    return jn.article, obs.article


def test_percentagens_e_matriz(lusa_pair):
    jn, obs = lusa_pair
    d = APIClient().get("/api/front/sharing/?days=7").json()
    sites = {s["site"]: s for s in d["sites"]}
    assert sites["jn"] == {**sites["jn"], "n_articles": 1, "n_shared": 1, "pct_shared": 1.0,
                           "n_original": 1, "n_replica": 0}
    assert sites["observador"]["n_articles"] == 2 and sites["observador"]["pct_shared"] == 0.5
    assert sites["observador"]["n_replica"] == 1
    m = {(x["from"], x["to"]): x for x in d["matrix"]}
    sim = ClusterMember.objects.get(article=obs).similarity
    assert m[("observador", "jn")]["pct"] == 0.5 and m[("jn", "observador")]["pct"] == 1.0
    assert m[("jn", "observador")]["similarity_avg"] == round(sim, 3)
    assert m[("jn", "publico")]["n"] == 0
    assert d["totals"]["n_clusters"] == 1 and d["totals"]["by_origin"] == {"lusa": 1}
    (c,) = d["clusters"]
    assert [x["site"] for x in c["members"]] == ["jn", "observador"] and c["members"][0]["is_original"]


def test_periodo_sem_noticias(lusa_pair):
    d = APIClient().get("/api/front/sharing/?since=2020-01-01&until=2020-01-31").json()
    assert d["totals"]["n_articles"] == 0 and d["clusters"] == [] and all(x["pct"] is None for x in d["matrix"])


def test_similaridade_do_par():
    o, r1, r2 = ({"is_original": True, "similarity": 1.0}, {"is_original": False, "similarity": 0.9},
                 {"is_original": False, "similarity": 0.8})
    assert pair_similarity(o, r1) == 0.9 and pair_similarity(r2, o) == 0.8 and pair_similarity(r1, r2) == 0.8
