"""Parser do Página UM (paginaum.pt).

A homepage é uma amostra real (sites/pagina_um/homepage.html, 2026-12-03). Os artigos, o sitemap e o feed são
amostras SINTÉTICAS (`*_sintetico*`): o site devolveu 429 e não houve acesso a páginas de artigo. Os testes de
artigo validam só a lógica defensiva do parser, não o formato real do site.
"""

import json

from parsers import paginaum, registry
from tests.conftest import fixture_text

HOME = "paginaum_homepage.html"
ART_URL = "https://paginaum.pt/2026/12/02/aeroporto-de-lisboa-estudo-colisoes-com-aves"


# ------------------------------------------------------------------------------------------ homepage

def _home(include_excluded=False):
    return registry.discover("paginaum", "homepage", fixture_text(HOME), "https://paginaum.pt/",
                             include_excluded=include_excluded)


def test_homepage_items_and_urls():
    items = _home()
    assert len(items) >= 120
    urls = [i.url for i in items]
    assert len(urls) == len(set(urls))
    assert all(paginaum.is_article_url(u) and u.startswith("https://paginaum.pt/") and not u.endswith("/")
               for u in urls)


def test_homepage_first_card_and_dates():
    items = _home()
    top = items[0]
    assert top.rank == 0 and top.zone == "destaque"
    assert top.title.startswith("Demissão de directora clínica")
    assert top.lead and top.site_meta["kicker"].startswith("TRIBUNAL ADMINISTRATIVO")
    assert top.published_at == "2026-12-03" and top.published_at_precision == "date"
    assert top.site_meta["image"]["url"].startswith("https://p1-media-uploads.s3-accelerate.amazonaws.com/")
    # Bloco Cultura: <time datetime> sem fuso = Lisboa (Novembro: UTC+0).
    cultura = next(i for i in items if i.zone == "cultura")
    assert cultura.section == "Cultura" and cultura.published_at_precision == "datetime"
    assert cultura.published_at.endswith("+00:00")


def test_homepage_piece_types_and_authors():
    by_title = {i.title: i for i in _home()}
    ed = by_title["Entregaram a regulação da imprensa a cinco biltres"]
    assert ed.piece_type == "editorial" and [a.name for a in ed.authors] == ["Pedro Almeida Vieira"]
    rep = by_title["E a Rússia ali tão perto: Narva já não é a cidade das pontes"]
    assert rep.piece_type == "reportagem" and rep.authors[0].name == "Boštjan Videmšek"
    op = by_title["Entre o apito final e o direito de defesa"]
    assert op.piece_type == "opiniao" and op.section == "Opinião"
    assert op.authors[0].url == "https://paginaum.pt/author/bruno"
    col = by_title["Novos bandidos em Espanha, desta vez de direita"]
    assert col.piece_type == "opiniao" and "heurística" in col.extraction_debug["piece_type"]


def test_homepage_zones_merge():
    items = _home()
    multi = [i for i in items if len(i.zones) > 1]
    assert multi, "peças repetidas noutros blocos acumulam zonas"
    assert {"opiniao", "cronica", "editorial", "memoria-de-elefante"} <= {i.zone for i in items}


def test_homepage_exclusions():
    excl = [i for i in _home(include_excluded=True) if i.excluded_reason]
    reasons = {i.excluded_reason for i in excl}
    assert reasons == {"podcast", "promocao_institucional"}
    assert sum(1 for i in excl if i.excluded_reason == "podcast") >= 10
    kept = {i.url for i in _home()}
    assert not kept & {i.url for i in excl}


# --------------------------------------------------------------------------------- sitemaps e feed

def test_sitemap_sintetico():
    items = registry.discover("paginaum", "sitemap", fixture_text("paginaum_sitemap_sintetico.xml"), "x")
    assert [i.url for i in items] == [
        "https://paginaum.pt/2026/12/03/novos-bandidos-em-espanha-desta-vez-de-direita",
        "https://paginaum.pt/2026/12/01/famalicao-4-0"]
    assert items[0].published_at == "2026-12-03T09:30:00+00:00" and items[0].title
    assert items[1].published_at == "2026-12-01" and items[1].published_at_precision == "date"
    assert items[1].site_meta["lastmod"] == "2026-12-01T22:00:00+00:00"


def test_sitemap_index_sintetico():
    xml = fixture_text("paginaum_sitemap_index_sintetico.xml")
    assert len(paginaum.parse_sitemap_index(xml)) == 4
    urls = registry.sitemap_index("paginaum", xml, {"post_types": ["post"], "latest_per_type": 1})
    assert urls == ["https://paginaum.pt/wp-sitemap-posts-post-2.xml"]


def test_feed_sintetico():
    items = registry.discover("paginaum", "feed", fixture_text("paginaum_feed_sintetico.xml"), "x",
                              include_excluded=True)
    op, pod = items
    assert op.site_article_id == "987654" and op.piece_type == "opiniao" and op.authors[0].name == "Luís Gomes"
    assert op.lead.endswith("espanhola") and op.excluded_reason is None
    assert pod.excluded_reason == "podcast"


# ---------------------------------------------------------------------------- artigo (sintético)

def test_article_sintetico():
    a = registry.article("paginaum", fixture_text("paginaum_article_sintetico.html"), ART_URL)
    assert a.out_of_scope is None and a.access == "free" and a.body_complete is True
    assert a.site_article_id == "123456"
    assert a.canonical_url == ART_URL
    assert a.title.startswith("Aeroporto de Lisboa") and a.lead
    assert a.published_at == "2026-12-02T09:15:00+00:00" and a.updated_at == "2026-12-02T11:40:00+00:00"
    assert [x.name for x in a.authors] == ["Elisabete Tavares", "Redacção PÁGINA UM"]
    assert a.authors[0].url == "https://paginaum.pt/author/elisabetetavares"
    assert a.section == "Sociedade" and a.tags == ["Aeroporto", "ANA", "aves"]
    assert a.body_source == "html" and a.word_count > 100
    kinds = [b.kind for b in a.body]
    assert {"p", "h2", "quote", "li"} <= set(kinds)
    texts = " ".join(b.text for b in a.body)
    assert "Leia também" not in texts and "newsletter" not in texts and "depende dos leitores" not in texts
    assert a.body[0].links[0].url == "https://www.exemplo-revista.org/artigo?id=7"   # sem utm_*
    assert {e.platform for e in a.embeds} == {"x", "youtube"}
    assert a.embeds[0].url == "https://twitter.com/conta/status/1234567890"
    main, body_img = a.images
    assert main.is_main and main.photographers == ["Tiago Petinga"] and main.agency == "Lusa"
    assert main.caption == "Avião a aterrar no Aeroporto Humberto Delgado."
    assert body_img.credit_raw == "D.R" and body_img.photographers == []
    assert "por validar" in a.extraction_debug["aviso"]


def test_article_premium_sem_texto_integral():
    a = registry.article("paginaum", fixture_text("paginaum_article_premium_sintetico.html"),
                         "https://paginaum.pt/2026/11/29/luis-amado-o-discreto-facilitador")
    assert a.access == "premium" and a.out_of_scope == "premium_sem_texto_integral"
    assert a.body == [] and a.body_complete is False and a.word_count == 0
    assert a.title


def test_article_body_from_rsc():
    """Sem corpo no HTML: o conteúdo WordPress passado por dangerouslySetInnerHTML no RSC payload."""
    content = "<p>" + " ".join(["palavra"] * 30) + ".</p><p>" + " ".join(["outra"] * 30) + ".</p>"
    chunk = json.dumps('1:["$","div",null,{"dangerouslySetInnerHTML":{"__html":' + json.dumps(content) + '}}]\n')
    html = ("<html><head><script type=\"application/ld+json\">{\"@type\":\"NewsArticle\",\"headline\":\"T\","
            "\"articleSection\":\"Política\"}</script></head><body><main><h1>T</h1></main>"
            f"<script>self.__next_f.push([1,{chunk}])</script></body></html>")
    a = paginaum.parse_article(html, "https://paginaum.pt/2026/12/01/t")
    assert a.body_source == "rsc" and len(a.body) == 2 and a.word_count == 60
    assert a.published_at == "2026-12-01" and a.published_at_precision == "date"


def test_article_podcast_and_video_out_of_scope():
    html = ("<html><head><script type=\"application/ld+json\">{\"@type\":\"NewsArticle\",\"headline\":\"Ep\","
            "\"articleSection\":\"P1 Podcast\"}</script></head><body><article><div class=\"prose\">"
            "<p>Curto.</p></div></article></body></html>")
    assert paginaum.parse_article(html, "https://paginaum.pt/2026/11/14/ep").out_of_scope == "podcast"
    html = ("<html><head><script type=\"application/ld+json\">{\"@type\":\"NewsArticle\",\"headline\":\"V\"}"
            "</script></head><body><article><div class=\"prose\"><p>" + " ".join(["v"] * 45) + "</p>"
            "<iframe src=\"https://www.youtube.com/embed/abcdefghijk\"></iframe></div></article></body></html>")
    a = paginaum.parse_article(html, "https://paginaum.pt/2026/11/14/v")
    assert a.out_of_scope == "video" and a.embeds[0].url == "https://www.youtube.com/watch?v=abcdefghijk"


def test_parse_credit():
    assert paginaum.parse_credit("Legenda. Foto: TIAGO PETINGA/LUSA") == (["Tiago Petinga"], "Lusa",
                                                                         "TIAGO PETINGA/LUSA")
    assert paginaum.parse_credit("(Imagem: Unsplash)") == ([], "Unsplash", "Unsplash")
    assert paginaum.parse_credit("Legenda sem crédito") == ([], None, None)


def test_unwrap_next_image():
    src = "/_next/image?url=https%3A%2F%2Fp1-media-uploads.s3-accelerate.amazonaws.com%2F2026%2F12%2Fa.png&w=640&q=75"
    assert paginaum.unwrap_image_url(src) == "https://p1-media-uploads.s3-accelerate.amazonaws.com/2026/12/a.png"


def test_artigo_real_coluna():
    """Amostra real (2026-12-03): coluna "Estátua da Liberdade" de Luís Gomes."""
    url = "https://paginaum.pt/2026/12/03/novos-bandidos-em-espanha-desta-vez-de-direita"
    a = registry.article("paginaum", fixture_text("paginaum_article_coluna.html"), url)
    assert a.canonical_url == url and a.title == "Novos bandidos em Espanha, desta vez de direita"
    assert [x.name for x in a.authors] == ["Luís Gomes"]
    assert a.published_at == "2026-12-03T12:32:57+00:00"
    assert a.body_complete and a.word_count > 1500 and len(a.body) >= 20
    assert a.body[-1].text.startswith("Luís Gomes é gestor")
    assert (a.piece_type, a.piece_type_raw) == ("opiniao", "bio-final")
    assert a.access == "free" and a.out_of_scope is None

