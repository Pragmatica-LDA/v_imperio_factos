"""Parser do SOL (sol.iol.pt) sobre amostras reais de 2026-12-03 (offline)."""

import re

import pytest

from parsers import registry, sol
from tests.conftest import fixture_text

BANGLADESH = ("https://sol.iol.pt/politica/noticias/governo-defende-criacao-de-canais-de-retorno-voluntario-"
              "para-o-bangladesh/20261203/6b11899f0cf22114c9129d6f")


# ------------------------------------------------------------------------------------------ homepage

def test_homepage_items():
    items = registry.discover("sol", "homepage", fixture_text("sol_homepage.html"), "https://sol.iol.pt/")
    assert len(items) >= 50
    ids = [i.site_article_id for i in items]
    assert len(ids) == len(set(ids)) and all(re.fullmatch(r"[0-9a-f]{24}", i) for i in ids)
    assert all(i.url.startswith("https://sol.iol.pt/") and "?" not in i.url for i in items)
    assert all(i.title and i.section and i.published_at for i in items)
    assert [i.rank for i in items] == list(range(len(items)))


def test_homepage_top_story_and_zones():
    items = sol.parse_homepage(fixture_text("sol_homepage.html"))
    by_id = {i.site_article_id: i for i in items}
    top = by_id["6b11899f0cf22114c9129d6f"]
    assert top.url == BANGLADESH
    assert top.zone == "destaque" and "ultimas" in top.zones
    assert top.section == "Política" and top.piece_type == "noticia"
    assert top.lead.startswith("O Executivo defende")
    # Hora da lista "Últimas" (Lisboa) + data do URL → UTC (dezembro: WET = UTC).
    assert top.published_at == "2026-12-03T15:24:00+00:00" and top.published_at_precision == "datetime"


def test_homepage_opinion_has_columnist():
    items = sol.parse_homepage(fixture_text("sol_homepage.html"))
    op = next(i for i in items if i.site_article_id == "6b11879e0cf294b9345eca46")
    assert op.piece_type == "opiniao" and op.zone == "opiniao"
    assert [a.name for a in op.authors] == ["Pedro Antunes"]
    assert op.authors[0].url.startswith("https://sol.iol.pt/perfil/pedro-antunes/")


def test_homepage_date_only_from_url():
    items = sol.parse_homepage(fixture_text("sol_homepage.html"))
    dated = [i for i in items if i.published_at_precision == "date"]
    assert dated and all(re.fullmatch(r"\d{4}-\d{2}-\d{2}", i.published_at) for i in dated)


def test_ultimas_page_uses_same_parser():
    items = registry.discover("sol", "homepage", fixture_text("sol_ultimas.html"), "https://sol.iol.pt/ultimas")
    assert len(items) >= 20
    assert items[0].site_article_id == "6b11954e0cf29f111c0f59a4"


def test_scope_by_url():
    assert sol.url_info("https://sol.iol.pt/videos/mulheres-as-direitas-episodio-11/6b05c5ae0cf2c0fc744b76f3")["kind"] == "video"
    assert sol._scope_reason(sol.url_info("https://sol.iol.pt/branded/noticias/x/20261203/6b11899f0cf22114c9129d6f")) == "patrocinado"
    legacy = sol.url_info("https://sol.iol.pt/2025/01/15/aviacao-dos-maiores-fabricantes-aos-mais-recentes")
    assert legacy["kind"] == "legacy" and legacy["id"] is None and legacy["date"] == "2025-01-15"
    assert sol.url_info("https://sol.iol.pt/topicos/Chega") is None
    assert sol.normalize_url("/politica/noticias/a/20261203/6b11899f0cf22114c9129d6f/?utm_source=x#c") == \
        "https://sol.iol.pt/politica/noticias/a/20261203/6b11899f0cf22114c9129d6f"


def test_homepage_include_excluded():
    html = fixture_text("sol_homepage.html").replace(
        "</main>", '<div class="block--post"><h2 class="block--post-title"><a href="/branded/noticias/promo/20261203/'
                   'aaaaaaaaaaaaaaaaaaaaaaaa">Promo</a></h2></div></main>', 1)
    assert not any(i.site_article_id == "a" * 24 for i in sol.parse_homepage(html))
    excl = [i for i in sol.parse_homepage(html, include_excluded=True) if i.excluded_reason]
    assert [(i.site_article_id, i.excluded_reason) for i in excl] == [("a" * 24, "patrocinado")]


# ---------------------------------------------------------------------------------------- RSS e sitemaps

def test_feed():
    items = registry.discover("sol", "feed", fixture_text("sol_rss.xml"), "https://sol.iol.pt/rss.xml")
    assert len(items) == 50
    first = items[0]
    assert first.site_article_id == "6b11954e0cf29f111c0f59a4"
    assert first.published_at == "2026-12-03T16:14:06+00:00"
    assert first.lead.startswith("O tribunal considerou inválidos")   # entidades HTML resolvidas
    assert "&#x" not in first.lead and "<img" not in first.lead
    assert first.site_meta["image"]["url"].startswith("https://img.iol.pt/")
    assert first.section == "Sociedade"
    assert sum(i.piece_type == "opiniao" for i in items) == 8


def test_sitemaps_empty_and_videos_excluded():
    assert registry.discover("sol", "sitemap_news", fixture_text("sol_sitemap_news_vazio.xml"), "x") == []
    assert registry.discover("sol", "sitemap", fixture_text("sol_sitemap_videos.xml"), "x") == []
    vids = registry.discover("sol", "sitemap", fixture_text("sol_sitemap_videos.xml"), "x", include_excluded=True)
    assert len(vids) == 33 and {v.excluded_reason for v in vids} == {"video"}
    assert vids[0].title == "Mulheres às Direitas - Episódio 11"
    assert vids[0].published_at == "2026-11-24T17:13:04.323000+00:00"


def test_sitemap_news_format():
    """Formato Google News (o news.xml estava vazio na amostra: XML sintético no mesmo formato)."""
    xml = """<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"
      xmlns:news="http://www.google.com/schemas/sitemap-news/0.9"><url>
      <loc>https://sol.iol.pt/politica/noticias/x/20261203/6b11899f0cf22114c9129d6f</loc>
      <lastmod>2026-12-03T15:30:00Z</lastmod>
      <news:news><news:publication_date>2026-12-03T15:24:15Z</news:publication_date>
      <news:title>Governo defende</news:title></news:news></url></urlset>"""
    [item] = sol.parse_sitemap(xml)
    assert item.site_article_id == "6b11899f0cf22114c9129d6f"
    assert item.published_at == "2026-12-03T15:24:15+00:00" and item.title == "Governo defende"
    assert item.site_meta["lastmod"] == "2026-12-03T15:30:00+00:00"


def test_sitemap_index():
    assert registry.sitemap_index("sol", fixture_text("sol_sitemap_index.xml")) == \
        ["https://sol.iol.pt/sitemaps/item_1.xml"]


# ------------------------------------------------------------------------------------------- artigos

def test_article_lusa():
    a = registry.article("sol", fixture_text("sol_article_6b11899f_lusa.html"), BANGLADESH)
    assert a.canonical_url == BANGLADESH and a.aliases == []
    assert a.site_article_id == "6b11899f0cf22114c9129d6f"
    assert a.title == "Governo defende criação de canais de retorno voluntário para o Bangladesh"
    assert a.lead.startswith("O Executivo defende mecanismos")
    assert [x.name for x in a.authors] == ["SOL/Lusa"] and a.agencies == ["Lusa"]
    assert a.authors[0].url.startswith("https://sol.iol.pt/perfil/sol-lusa/")
    assert a.byline_raw == "SOL/Lusa"
    assert a.published_at == "2026-12-03T15:24:15.556000+00:00"
    assert a.updated_at is None and a.site_meta["cms_modified"]   # dateModified 2 s depois = gravação do CMS
    assert a.section == "Política" and a.site_meta["section_slug"] == "politica"
    assert a.tags == ["Imigração", "Chega", "Governo", "Retorno de migrantes", "Bangladesh"]
    assert (a.piece_type, a.access, a.out_of_scope) == ("noticia", "free", None)
    assert a.body_complete is True and a.body_source == "html"
    assert [b.kind for b in a.body].count("h3") == 4
    assert a.body[0].text.startswith("Portugal quer assumir um papel de destaque")
    assert a.body[-1].text.endswith("é um desses casos\", concluiu.")
    text = " ".join(b.text for b in a.body)
    for noise in ("TORNE-SE PREMIUM", "Benefícios exclusivos", "Alugou um carro", "Leia também", "Google News"):
        assert noise not in text
    assert 600 < a.word_count < 720
    assert len(a.images) == 1 and a.images[0].is_main and a.images[0].credit_raw is None
    assert a.extraction_debug["authors"] and a.extraction_debug["body"] and a.extraction_debug["access"]


def test_article_opinion_html_author_beats_jsonld():
    a = registry.article("sol", fixture_text("sol_article_6b11879e_opiniao.html"), None)
    assert a.piece_type == "opiniao"
    assert [x.name for x in a.authors] == ["Pedro Antunes"]   # JSON-LD diz "Redação SOL"
    assert a.site_meta["jsonld_author"] == ["Redação SOL"]
    assert a.site_meta["columnist_description"] == "Empresário"
    assert a.body[-1].text.startswith("Quem assinou um contrato de cinco anos")
    assert all(b.text for b in a.body)
    assert a.images == [] and a.agencies == []


def test_article_embed_and_social_credit():
    a = registry.article("sol", fixture_text("sol_article_6b0e986b_multimedia_embed.html"), None)
    assert a.out_of_scope is None and a.section == "Multimédia"
    assert [(e.url, e.platform, e.block_index) for e in a.embeds] == \
        [("https://www.instagram.com/p/DgNToMZQ8oW/", "instagram", 1)]
    img = a.images[0]
    assert (img.credit_raw, img.agency, img.photographers) == ("Instagram", "Instagram", [])
    assert [x.name for x in a.authors] == ["Redação"] and a.agencies == []
    # Texto de <strong> sem espaços parasitas antes da pontuação.
    assert any("reduzida. A criança" in b.text for b in a.body)
    assert not any(re.search(r"\s[,.;:]", b.text) for b in a.body)


def test_article_scheduled_and_related_removed():
    a = registry.article("sol", fixture_text("sol_article_6aff4f77_agendado.html"), None)
    assert a.published_at == "2026-11-20T07:00:00+00:00"
    assert a.updated_at is None and a.site_meta["modified_before_publish"].startswith("2026-11-19")
    assert a.images[0].credit_raw == "AP" and a.images[0].agency == "AP"
    assert a.body[0].text.startswith("Um dos três jatos Falcon 50")   # "Relacionados" fora do corpo
    assert not any("Aviação. Dos maiores fabricantes" in b.text for b in a.body)
    assert [x.name for x in a.authors] == ["Bruno Horta"]


def test_premium_truncated_is_out_of_scope():
    """Sem amostra premium no SOL: simula JSON-LD isAccessibleForFree=false com o corpo truncado."""
    html = fixture_text("sol_article_6b11899f_lusa.html")
    html = html.replace('"@type":"NewsArticle"}', '"@type":"NewsArticle","isAccessibleForFree":false}')
    start = html.index("<p>Em declarações aos jornalistas")
    end = html.index("</article>")
    html = html[:start] + "</div>" + html[end:]
    a = sol.parse_article(html, BANGLADESH)
    assert a.access == "premium" and a.out_of_scope == "premium_sem_texto_integral"
    assert a.body == [] and a.body_complete is False and a.word_count == 0


def test_premium_with_full_text_stays():
    html = fixture_text("sol_article_6b11899f_lusa.html").replace(
        '"@type":"NewsArticle"}', '"@type":"NewsArticle","isAccessibleForFree":false}')
    a = sol.parse_article(html, BANGLADESH)
    assert a.access == "premium" and a.out_of_scope is None and a.body_complete is True


@pytest.mark.parametrize("raw,expected", [
    ("AP", ([], "AP")),
    ("Instagram", ([], "Instagram")),
    ("Miguel Silva/Lusa", (["Miguel Silva"], "Lusa")),
    ("EPA/JOHN SMITH", (["John Smith"], "EPA")),
    ("Bruno Gonçalves", (["Bruno Gonçalves"], None)),
    ("INE/Pordata", ([], None)),
])
def test_parse_credit(raw, expected):
    people, agency, credit = sol.parse_credit(raw)
    assert (people, agency) == expected and credit == raw


@pytest.mark.parametrize("byline,names,agencies", [
    ("SOL/Lusa", ["SOL/Lusa"], ["Lusa"]),
    ("Redação", ["Redação"], []),
    ("Lusa", ["Lusa"], ["Lusa"]),
    ("Ana Silva e Rui Costa", ["Ana Silva", "Rui Costa"], []),
    ("Ana Silva (TVI)", ["Ana Silva"], []),
])
def test_parse_byline(byline, names, agencies):
    authors, ags = sol.parse_byline(byline)
    assert [a.name for a in authors] == names and ags == agencies


def test_java_date():
    assert sol._date_from_java("Thu Dec 03 15:24:15 WET 2026") == "2026-12-03T15:24:15+00:00"
    assert sol._date_from_java("Wed Jul 08 10:00:00 WEST 2026") == "2026-07-08T09:00:00+00:00"


def test_videocast_article_in_scope_with_youtube_embed(monkeypatch):
    html = fixture_text("sol_article_6b05b829_videocast.html")
    a = registry.article("sol", html, None)
    assert a.out_of_scope is None and a.site_meta["programme_tag"] == "Videocast"
    assert a.word_count > 700
    assert not any("podcast no Spotify" in b.text for b in a.body)   # promo do episódio removida
    assert [(e.url, e.platform) for e in a.embeds] == [("https://www.youtube.com/watch?v=-Vlet8d-Yvo", "youtube")]
    assert a.embeds[0].block_index == len(a.body)
    monkeypatch.setattr(sol, "PROGRAMME_ARTICLES_IN_SCOPE", False)
    assert sol.parse_article(html, None).out_of_scope == "podcast"
