"""Parser do Expresso sobre as amostras (offline). Os agentes Claude não fazem pedidos ao expresso.pt.

Fixtures:
- expresso_homepage.html — homepage real (2026-12-03 16:52), fornecida pelo utilizador;
- expresso_article_e8c60b9d_premium.html — artigo exclusivo real (PragmaCharge), corpo integral no payload;
- expresso_article_1d0047ff_reconstruido_sintetico.html — o Article.content real do artigo do Vox (com PICTURE e
  LINK no corpo), num HTML reescrito à mão (o original foi apagado antes de ser copiado);
- expresso_sitemap_news_sintetico.xml / _sitemap_index_sintetico.xml / _feed_sintetico.xml — formatos padrão,
  sem amostra real.
"""

import pytest

from parsers import expresso, registry
from tests.conftest import fixture_text

PRAGMA = "expresso_article_e8c60b9d_premium.html"
VOX = "expresso_article_1d0047ff_reconstruido_sintetico.html"


@pytest.fixture(scope="module")
def home_all():
    return expresso.parse_homepage(fixture_text("expresso_homepage.html"), include_excluded=True)


# --- URL e ID -------------------------------------------------------------------------------

def test_url_id_and_normalization():
    u = expresso.normalize_url("/espanha/2026-12-03-a-entrada-1d0047ff?utm_source=expresso#comentarios")
    assert u == "https://expresso.pt/espanha/2026-12-03-a-entrada-1d0047ff"
    assert expresso.extract_id(u) == "1d0047ff"
    assert expresso.normalize_url("https://www.expresso.pt/x") == "https://expresso.pt/x"
    assert expresso.match_article_url("https://expresso.pt/autores/2015-05-02-miguel-prado-14b44dbf") is None
    assert expresso.match_article_url("https://tribuna.expresso.pt/raguebi/2026-12-02-x-48a396a8") is None


def test_initial_data_tolerates_undefined():
    html = '<script id="gs-init-info">window.__INITIAL_DATA__ = {"a":undefined,"b":"undefined","c":[1]};</script>'
    assert expresso._initial_data(html) == {"a": None, "b": "undefined", "c": [1]}


# --- Homepage -------------------------------------------------------------------------------

def test_homepage_items(home_all):
    kept = [i for i in home_all if not i.excluded_reason]
    assert len(kept) >= 50
    assert len({i.site_article_id for i in home_all}) == len(home_all)
    top = kept[0]
    assert top.site_article_id == "e8c60b9d" and top.zone == "manchete" and top.rank == 0
    assert top.access == "premium" and top.authors[0].name == "Miguel Prado"
    assert top.published_at == "2026-12-03T16:00:00+00:00" and top.published_at_precision == "datetime"
    assert top.section == "Energia" and top.extraction_debug["published_at"].startswith("payload")
    assert all(i.url.startswith("https://expresso.pt/") for i in kept)


def test_homepage_premium_is_visible(home_all):
    kept = [i for i in home_all if not i.excluded_reason]
    assert sum(i.access == "premium" for i in kept) >= 30
    assert sum(i.access == "free" for i in kept) >= 10


def test_homepage_piece_types_and_brand(home_all):
    by_id = {i.site_article_id: i for i in home_all}
    assert by_id["06eb3374"].piece_type == "opiniao"            # semanario-opinion
    assert by_id["b4380592"].piece_type == "analise"            # /opiniao/analise/
    assert by_id["db105900"].piece_type == "entrevista"         # rótulo "Entrevista SIC Notícias"
    assert by_id["86cf66c6"].site_meta.get("brand") == "Revista E" and not by_id["86cf66c6"].excluded_reason


@pytest.mark.parametrize("aid,reason", [
    ("5dbf8a02", "patrocinado"),          # /publicidade/
    ("f893775c", "parceria"),             # /iniciativaseprodutos/
    ("47139373", "podcast"),
    ("5c150bd8", "video"),                # /curtas/
    ("095d4c98", "revista-do-grupo"),     # Blitz
    ("2524e128", "revista-do-grupo"),     # Boa Cama Boa Mesa
    ("11cc7409", "revista-do-grupo"),     # tribuna.expresso.pt
    ("70cdbbf0", "outro-meio-do-grupo"),  # sicnoticias.pt
    ("97325e1f", "satira"),               # Inimigo Público
    ("4d1f366b", "newsletter"),
])
def test_homepage_exclusions(home_all, aid, reason):
    item = next(i for i in home_all if i.site_article_id == aid)
    assert item.excluded_reason.split(":")[0] == reason


def test_homepage_default_hides_excluded():
    items = expresso.parse_homepage(fixture_text("expresso_homepage.html"))
    assert items and not any(i.excluded_reason for i in items)


# --- Artigo premium com texto integral no source -------------------------------------------

def test_article_premium_full_text_from_payload():
    a = expresso.parse_article(fixture_text(PRAGMA), None)
    assert a.site_article_id == "e8c60b9d"
    assert a.canonical_url.endswith("-e8c60b9d")
    assert a.access == "premium" and a.out_of_scope is None
    assert a.body_complete is True and a.body_source == "payload"
    assert len(a.body) == 10 and a.word_count > 500
    assert "item-1-10" in a.extraction_debug["body_complete"]
    assert a.body[-1].text.endswith("Global Wind Energy Council.")
    assert [x.name for x in a.authors] == ["Miguel Prado"]
    assert a.authors[0].url == "https://expresso.pt/autores/2015-05-02-miguel-prado-14b44dbf"
    assert a.published_at == "2026-12-03T16:00:00+00:00"
    assert a.updated_at is None   # lastModifiedDate anterior à publicação (agendada)
    assert a.section == "Energia" and a.tags == ["Energia"]
    assert a.piece_type == "noticia" and a.piece_type_raw == "article"
    main = a.images[0]
    assert main.is_main and main.credit_raw == "D.R." and main.photographers == [] and main.agency is None
    assert a.site_meta["uuid"] == "304cf4eb-9afe-4705-9727-65c1a1deb3ef"
    assert a.site_meta["summary_type"] == "ai-generated"


def test_article_premium_without_payload_is_out(monkeypatch):
    monkeypatch.setattr(expresso, "PREMIUM_FULLTEXT_FROM_PAYLOAD", False)
    a = expresso.parse_article(fixture_text(PRAGMA), None)
    assert a.out_of_scope == "premium_sem_texto_integral"
    assert a.body == [] and a.body_complete is False and a.word_count is None


def test_article_reconstructed_vox_body_images_related():
    a = expresso.parse_article(fixture_text(VOX), "https://expresso.pt/espanha/x-1d0047ff")
    assert a.site_article_id == "1d0047ff" and a.access == "premium" and a.out_of_scope is None
    assert a.body_complete is True and a.word_count > 1500
    texts = " ".join(b.text for b in a.body)
    assert "Espanha supera a Suíça" not in texts        # elementos LINK ("leia também") ficam fora
    assert a.images[0].agency == "Europa Press" and a.images[0].is_main
    assert a.images[1].photographers == ["Raquel Perez"] and not a.images[1].is_main
    assert a.updated_at == "2026-12-03T13:59:41.277000+00:00"
    assert a.piece_type == "noticia" and a.piece_type_raw == "semanario"
    assert a.site_meta["edition"] == "semanario"
    assert a.aliases == ["https://expresso.pt/espanha/x-1d0047ff"]


@pytest.mark.parametrize("credit,expected", [
    ("Europa Press News", ([], "Europa Press", False)),
    ("Raquel Perez", (["Raquel Perez"], None, False)),
    ("Tiago Miranda/Arquivo", (["Tiago Miranda"], None, True)),
    ("Getty Images/AFP", ([], "Getty Images/AFP", False)),
    ("D.R.", ([], None, False)),
])
def test_photo_credit(credit, expected):
    assert expresso.parse_photo_credit(credit) == expected


def test_collective_and_split_authors():
    authors, agencies, notes, byline = expresso._authors_from_payload([
        {"type": "PERSON", "name": "Agência Lusa"},
        {"type": "PERSON", "name": "Adérito Vicente e Manuel Galileo"},
        {"type": "PERSON", "name": "Tiago Miranda", "profession": "Fotojornalista"},
        {"type": "TVSHOW", "title": "Programa"},
    ])
    assert [a.name for a in authors] == ["Agência Lusa", "Adérito Vicente", "Manuel Galileo", "Tiago Miranda"]
    assert agencies == ["Lusa"] and authors[-1].role == "fotografia"
    assert byline == "Agência Lusa, Adérito Vicente e Manuel Galileo, Tiago Miranda"
    assert any("TVSHOW" in n for n in notes)


# --- Sitemaps e feed (sintéticos) ----------------------------------------------------------

def test_news_sitemap_synthetic():
    xml = fixture_text("expresso_sitemap_news_sintetico.xml")
    items = expresso.parse_sitemap(xml, include_excluded=True)
    by_id = {i.site_article_id: i for i in items}
    assert set(by_id) == {"e8c60b9d", "209bd00e", "47139373", "5dbf8a02"}   # página de autor ignorada
    p = by_id["e8c60b9d"]
    assert p.access == "premium" and p.published_at == "2026-12-03T16:00:00+00:00"
    assert p.site_meta["keywords"] == ["Energia", "Economia"] and p.site_meta["lastmod"]
    o = by_id["209bd00e"]
    assert o.url == "https://expresso.pt/opiniao/2026-12-03-santo-bastao-209bd00e"
    assert o.piece_type == "opiniao" and o.published_at == "2026-12-03T07:00:00+00:00"
    assert by_id["47139373"].excluded_reason.startswith("podcast")
    assert by_id["5dbf8a02"].excluded_reason.startswith("patrocinado")
    assert {i.site_article_id for i in expresso.parse_sitemap(xml)} == {"e8c60b9d", "209bd00e"}


def test_sitemap_index_and_feed_synthetic():
    assert expresso.parse_sitemap_index(fixture_text("expresso_sitemap_index_sintetico.xml")) == [
        "https://expresso.pt/sitemap/2026-12.xml", "https://expresso.pt/sitemap/2026-11.xml"]
    items = expresso.parse_feed(fixture_text("expresso_feed_sintetico.xml"))
    assert [i.site_article_id for i in items] == ["d2f7ac97"]
    assert items[0].authors[0].name == "Isabel Vicente" and items[0].lead == "A garantia pública vai continuar"
    assert items[0].published_at == "2026-12-03T11:14:09+00:00"


# --- Via registry ---------------------------------------------------------------------------

def test_registry_expresso():
    items = registry.discover("expresso", "homepage", fixture_text("expresso_homepage.html"), "x")
    assert len(items) >= 50 and all(i.url.startswith("http") for i in items)
    assert registry.discover("expresso", "sitemap_news", fixture_text("expresso_sitemap_news_sintetico.xml"), "x")
    assert registry.discover("expresso", "feed", fixture_text("expresso_feed_sintetico.xml"), "x")
    assert registry.sitemap_index("expresso", fixture_text("expresso_sitemap_index_sintetico.xml"), {"latest": 1}) == [
        "https://expresso.pt/sitemap/2026-12.xml"]
    a = registry.article("expresso", fixture_text(PRAGMA), "https://expresso.pt/x")
    assert a.title and a.body and a.out_of_scope is None
