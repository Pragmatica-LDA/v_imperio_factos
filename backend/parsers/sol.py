"""Parser do SOL (sol.iol.pt, Media Capital) — contrato v2.2 (parsers/base.py).

Ver docs/sites/sol.md para os padrões de URL, a estrutura da homepage, a origem de cada campo
e a estratégia de descoberta (RSS, homepage, /ultimas; os sitemaps de artigos estão vazios).

CMS próprio da Media Capital (templates Thymeleaf, metas `iol:*`). Cada artigo tem um ID hexadecimal de 24
caracteres no fim do URL: /<secção>/noticias/<slug>/<AAAAMMDD>/<id>.

Uso:
    python3 -m parsers.sol <homepage.html> <artigo.html> [xml…]
    (cada xml é detectado pela raiz: <rss> → parse_feed, <urlset> → parse_sitemap,
     <sitemapindex> → parse_sitemap_index)
"""

from __future__ import annotations

import html as html_lib
import json
import re
import sys
import unicodedata
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit

from bs4 import BeautifulSoup, NavigableString, Tag

from parsers.base import (
    ACCESS_FREE,
    ACCESS_PREMIUM,
    LISBON,
    Article,
    Author,
    Block,
    Embed,
    HomepageItem,
    Image,
    Link,
    to_utc_iso,
)

SITE = "sol"
BASE_URL = "https://sol.iol.pt/"
HOST = "sol.iol.pt"

# ------------------------------------------------------------------------------------- configuração

# Artigo actual: /<secção>/<tipo>/<slug>/<AAAAMMDD>/<id hex 24>. O <tipo> é sempre "noticias" nas amostras
# (também na opinião e no multimédia), mas aceita-se qualquer slug.
ARTICLE_PATH_RE = re.compile(
    r"^/(?P<section>[a-z0-9-]+)/(?P<kind>[a-z0-9-]+)/(?P<slug>[^/]+)/(?P<date>\d{8})/(?P<id>[0-9a-f]{24})/?$"
)
# URLs antigos (era WordPress, ainda ligados nos "Relacionados"): /AAAA/MM/DD/<slug>. Sem ID.
LEGACY_PATH_RE = re.compile(r"^/(?P<date>\d{4}/\d{2}/\d{2})/(?P<slug>[^/]+)/?$")
# Vídeos (sitemap de vídeos, videocasts como "Mulheres às Direitas"): /videos/<slug>/<id>.
VIDEO_PATH_RE = re.compile(r"^/videos/[^/]+/[0-9a-f]{24}/?$")

# Âmbito por secção (1.º segmento do URL / iol:section).
#  - branded: "Branded Content" (conteúdo patrocinado).
#  - full-power: por decidir (ver docs/sites/sol.md) → fica dentro até haver amostra.
SECTION_OUT_OF_SCOPE = {"branded": "patrocinado"}
# Nomes das secções (fallback quando a página não traz o menu).
SECTION_NAMES = {
    "politica": "Política", "sociedade": "Sociedade", "economia": "Economia", "internacional": "Internacional",
    "cultura": "Cultura", "vida": "Vida&Lifestyle", "desporto": "Desporto", "tecnologia": "Tecnologia",
    "opiniao": "Opinião", "multimedia": "Multimédia", "full-power": "Full Power", "branded": "Branded Content",
}
# Secção → piece_type (o resto é "noticia"; as entrevistas detectam-se pelas tags).
SECTION_PIECE = {"opiniao": "opiniao"}
INTERVIEW_TAG_RE = re.compile(r"^entrevistas?$", re.I)
# Texto que resume um episódio de videocast/podcast do próprio jornal (tag "Videocast", ex.: "Mulheres às
# Direitas"). Tem corpo editorial próprio (≈800 palavras na amostra) → fica no âmbito, marcado em
# site_meta.programme_tag. Pôr False para o excluir como "podcast" (decisão pendente, ver docs/sites/sol.md).
PROGRAMME_TAG_RE = re.compile(r"^(?:videocast|podcast|videopodcast)s?$", re.I)
PROGRAMME_ARTICLES_IN_SCOPE = True

# Zonas da homepage: classe section--<x> do <section> ou is--<x> da barra lateral.
ZONE_CLASS_RE = re.compile(r"^(?:section|is)--([a-z0-9-]+)$")
ZONE_ALIASES = {"buzz": "mais-vistos", "headlines": "destaque", "two": "grelha-2", "three": "grelha-3",
                "supplement": "foco"}
ZONE_IGNORE = {"subnav", "themes", "main-nav"}

# Corpo: o que não é texto editorial dentro de #articleContent.
NOISE_CLASS_RE = re.compile(
    r"block--group-media|block--destaque-fixo|block--group-relacionados|artigos--relacionados|pub-outer-wrapper|"
    r"iol-comercial|premium-bar|premium-cta|googlenews|block--social|newsletter|taboola"
)
# Parágrafos promocionais curtos com link ("Leia também", redes sociais, alertas).
PROMO_PARA_RE = re.compile(
    r"^(?:Leia (?:também|mais|aqui)|Veja (?:também|aqui)|Siga|Subscreva|Receba|Saiba mais|Ouça|"
    r"Também (?:pode|o pode) (?:ver|ouvir))\b", re.I)
PROMO_PARA_MAX_LEN = 200
# Opinião: o último parágrafo curto todo em itálico é a apresentação do colunista ("Empresário").
COLUMNIST_TAIL_MAX_LEN = 120

# Embeds: macros do CMS (<iol-<plataforma>-macro ...>) e embeds standard.
MACRO_RE = re.compile(r"^iol-([a-z0-9]+)-macro$")
MACRO_URLS = {
    "instagram": ("post-id", "https://www.instagram.com/p/{}/"),
    "youtube": ("video-id", "https://www.youtube.com/watch?v={}"),
    "twitter": ("tweet-id", "https://twitter.com/i/status/{}"),
    "x": ("tweet-id", "https://twitter.com/i/status/{}"),
    "tiktok": ("video-id", "https://www.tiktok.com/embed/v2/{}"),
}
EMBED_BLOCKQUOTE_PLATFORMS = {"twitter-tweet": "x", "twitter-video": "x", "instagram-media": "instagram",
                              "tiktok-embed": "tiktok"}
EMBED_HOST_PLATFORMS = {"youtube.com": "youtube", "youtube-nocookie.com": "youtube", "youtu.be": "youtube",
                        "vimeo.com": "vimeo", "facebook.com": "facebook", "instagram.com": "instagram",
                        "twitter.com": "x", "x.com": "x", "tiktok.com": "tiktok", "spotify.com": "spotify",
                        "flourish.studio": "flourish", "datawrapper.de": "datawrapper", "iol.pt": "iol"}
EMBED_IFRAME_IGNORE_HOSTS = ("googletagmanager.com", "doubleclick.net", "googlesyndication.com", "taboola.com")
TRACKING_PARAM_RE = re.compile(r"^(?:utm_\w+|fbclid|gclid|igshid|ref_src|ref_url|mc_cid|mc_eid|cta)$", re.I)

# Paywall: o SOL não tem paywall nas amostras. "premium.iol.pt" ("TORNE-SE PREMIUM") é a subscrição da
# Media Capital (benefícios/sem publicidade), não fecha artigos. Marcas que, se aparecerem, indicam premium:
PREMIUM_CLASS_RE = re.compile(r"paywall|premium-content|premium--article|is--premium|conteudo-premium|exclusivo-premium")
# dateModified até X s depois de datePublished é a gravação do próprio CMS (2 s nas amostras), não uma revisão.
UPDATED_MIN_DELTA_S = 60
# Corpo com menos palavras do que isto num artigo marcado como premium → texto truncado.
PREMIUM_MIN_WORDS = 150

# Autores e agências.
AGENCIES = {"lusa": "Lusa", "agência lusa": "Lusa", "afp": "AFP", "reuters": "Reuters", "efe": "EFE",
            "ap": "AP", "associated press": "AP", "bloomberg": "Bloomberg"}
AGENCY_TAIL_RE = re.compile(r"(?:^|[\s(—–-])\(?(Lusa|AFP|Reuters|EFE)\)?\s*\.?$")
COLLECTIVE_RE = re.compile(r"^(?:Reda[cç][aã]o|SOL|Jornal SOL|Nascer do SOL)(?:\s+SOL)?$", re.I)
# Créditos fotográficos (figcaption.block--post-meta): "AP", "Lusa", "Instagram", "Nome/Lusa"…
PHOTO_AGENCIES = {"LUSA": "Lusa", "EPA": "EPA", "AFP": "AFP", "REUTERS": "Reuters", "AP": "AP",
                  "GETTY IMAGES": "Getty Images", "GETTYIMAGES": "Getty Images", "EFE": "EFE",
                  "ANADOLU": "Anadolu", "SOL": "SOL", "NASCER DO SOL": "SOL", "DR": "DR", "D.R.": "DR",
                  "IOL": "IOL", "TVI": "TVI", "CNN PORTUGAL": "CNN Portugal", "SHUTTERSTOCK": "Shutterstock",
                  "UNSPLASH": "Unsplash"}
# Créditos que são a origem da imagem (rede social), não um fotógrafo.
SOCIAL_CREDITS = {"INSTAGRAM", "FACEBOOK", "X", "TWITTER", "TIKTOK", "YOUTUBE", "REDES SOCIAIS"}
CREDIT_NOISE = {"POOL", "HANDOUT", "ARQUIVO", "ARCHIVE", "FILE"}
ARCHIVE_RE = re.compile(r"\b(arquivo|archive|file photo)\b", re.I)
NAME_PARTICLES = {"de", "da", "do", "das", "dos", "e"}

# <time datetime="Thu Dec 03 15:24:15 WET 2026"> (java.util.Date.toString, hora de Lisboa).
JAVA_DATE_RE = re.compile(r"^\w{3} (\w{3}) (\d{2}) (\d{2}):(\d{2}):(\d{2}) (\w+) (\d{4})$")
EN_MONTHS = {m: i for i, m in enumerate(
    ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"], start=1)}

NS = {"sm": "http://www.sitemaps.org/schemas/sitemap/0.9",
      "news": "http://www.google.com/schemas/sitemap-news/0.9",
      "image": "http://www.google.com/schemas/sitemap-image/1.1",
      "video": "http://www.google.com/schemas/sitemap-video/1.1"}


# --------------------------------------------------------------------------------------------- utils

def _clean(text: str | None) -> str | None:
    if text is None:
        return None
    text = html_lib.unescape(text)
    text = re.sub(r"\s+", " ", text.replace("\xa0", " ")).strip()
    return text or None


def normalize_url(href: str | None, base_url: str = BASE_URL) -> str | None:
    """URL absoluto https em sol.iol.pt, sem query/fragmento e sem barra final. None se for de outro host."""
    if not href or href.startswith(("#", "javascript:", "mailto:", "${")):
        return None
    parts = urlsplit(urljoin(base_url, href.strip()))
    host = parts.netloc.lower()
    if host not in {HOST, "sol.pt", "www.sol.pt"}:
        return None
    path = parts.path.rstrip("/") or "/"
    return urlunsplit(("https", HOST, path, "", ""))


def _abs_url(href: str | None) -> str | None:
    """URL absoluto sem fragmento (para links inline, que podem ser externos)."""
    if not href or href.startswith(("#", "javascript:", "mailto:", "tel:", "${")):
        return None
    return urljoin(BASE_URL, href.strip()).split("#")[0] or None


def _strip_tracking(url: str) -> str:
    parts = urlsplit(url)
    if not parts.query:
        return url
    q = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if not TRACKING_PARAM_RE.match(k)]
    return urlunsplit(parts._replace(query=urlencode(q)))


def _host(url: str) -> str:
    return urlsplit(url).netloc.lower().split(":")[0].removeprefix("www.")


def _platform(url: str) -> str | None:
    host = _host(url)
    return next((p for h, p in EMBED_HOST_PLATFORMS.items() if host == h or host.endswith("." + h)), None)


def _classes(tag: Tag) -> list[str]:
    return tag.get("class") or []


def _slugify(text: str) -> str:
    t = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", t).strip("-")


def _fold(text: str) -> str:
    return _slugify(text).replace("-", " ")


def url_info(url: str) -> dict | None:
    """{'kind': 'article'|'legacy'|'video', 'section', 'id', 'date' (AAAA-MM-DD)} ou None se não for peça."""
    path = urlsplit(url).path
    m = ARTICLE_PATH_RE.match(path)
    if m:
        d = m.group("date")
        return {"kind": "article", "section": m.group("section"), "type": m.group("kind"), "id": m.group("id"),
                "date": f"{d[:4]}-{d[4:6]}-{d[6:]}"}
    m = LEGACY_PATH_RE.match(path)
    if m:
        return {"kind": "legacy", "section": None, "type": None, "id": None,
                "date": m.group("date").replace("/", "-")}
    if VIDEO_PATH_RE.match(path):
        return {"kind": "video", "section": "videos", "type": "video", "id": path.rstrip("/").rsplit("/", 1)[-1],
                "date": None}
    return None


def _scope_reason(info: dict) -> str | None:
    if info["kind"] == "video":
        return "video"
    return SECTION_OUT_OF_SCOPE.get(info.get("section") or "")


def _section_names(soup: BeautifulSoup) -> dict[str, str]:
    """slug -> nome, a partir dos links de secção de topo (/<slug>) do menu (rel ausente, texto curto)."""
    names = dict(SECTION_NAMES)
    for a in soup.select(".side--nav-links a[href], .block--navigation-item a[href]"):
        parts = [p for p in urlsplit(urljoin(BASE_URL, a["href"])).path.split("/") if p]
        text = _clean(a.get_text(" "))
        if len(parts) == 1 and text and len(text) < 40:
            names[parts[0]] = text
    return names


def _date_from_java(value: str | None) -> str | None:
    """'Thu Dec 03 15:24:15 WET 2026' → UTC ISO. WET/WEST/GMT/UTC conhecidos; outros → hora de Lisboa."""
    m = JAVA_DATE_RE.match((value or "").strip())
    if not m or m.group(1) not in EN_MONTHS:
        return None
    mon, day, hh, mi, ss, tz, year = m.groups()
    dt = datetime(int(year), EN_MONTHS[mon], int(day), int(hh), int(mi), int(ss))
    offsets = {"WET": 0, "GMT": 0, "UTC": 0, "WEST": 1}
    if tz in offsets:
        return (dt - timedelta(hours=offsets[tz])).replace(tzinfo=timezone.utc).isoformat()
    return to_utc_iso(dt.replace(tzinfo=LISBON))


def _url_date_with_hhmm(date: str, hhmm: str) -> str | None:
    m = re.match(r"^(\d{1,2}):(\d{2})$", hhmm or "")
    if not m:
        return None
    y, mo, d = map(int, date.split("-"))
    return to_utc_iso(datetime(y, mo, d, int(m.group(1)), int(m.group(2)), tzinfo=LISBON))


# ------------------------------------------------------------------------------------------ autores

def _title_name(name: str) -> str:
    name = _clean(name) or ""
    if name != name.upper():
        return name
    return " ".join(w if w.lower() not in NAME_PARTICLES else w.lower() for w in name.title().split())


def parse_byline(byline: str | None, url: str | None = None) -> tuple[list[Author], list[str]]:
    """Assinatura → (autores, agências). "SOL/Lusa" é colectiva (autor) e indica a agência Lusa.

    "Nome e Nome", "Nome, Nome" → vários autores; "Nome (TSF)" → affiliation.
    """
    byline = _clean(byline)
    if not byline:
        return [], []
    agencies: list[str] = []
    parts_slash = [p.strip() for p in byline.split("/") if p.strip()]
    if len(parts_slash) > 1 and any(p.lower() in AGENCIES for p in parts_slash):
        # Assinatura colectiva com agência ("SOL/Lusa", "Redação/Lusa"): fica inteira como autor.
        for p in parts_slash:
            ag = AGENCIES.get(p.lower())
            if ag and ag not in agencies:
                agencies.append(ag)
        return [Author(name=byline, role="texto", url=url)], agencies
    if byline.lower() in AGENCIES:
        return [Author(name=byline, role="texto", url=url)], [AGENCIES[byline.lower()]]
    names = [n.strip() for n in re.split(r",\s*|\s+e\s+", byline) if n.strip()]
    authors = []
    for n in names:
        m = re.match(r"^(.*?)\s*\(([^)]+)\)$", n)
        name, aff = (m.group(1), m.group(2)) if m else (n, None)
        authors.append(Author(name=_title_name(name), role="texto", url=url if len(names) == 1 else None,
                              affiliation=aff))
    return authors, agencies


# ------------------------------------------------------------------------------------------ homepage

def _container(a: Tag) -> Tag | None:
    """Bloco da peça: .block--post (grelhas, swipers), li.block--list (listas) ou .swiper-slide."""
    for parent in a.parents:
        if not isinstance(parent, Tag) or parent.name in {"section", "main", "body"}:
            return None
        cls = _classes(parent)
        if "block--post" in cls or "block--list" in cls or "swiper-slide" in cls:
            return parent
    return None


def _zone(a: Tag) -> str:
    """Zona: título da lista (data-title) dentro de section--four/five; senão a classe da secção/barra lateral."""
    for parent in a.parents:
        if not isinstance(parent, Tag):
            continue
        cls = _classes(parent)
        if "block--group-wrapper" in cls or "block--grid-list" in cls:
            head = parent.select_one(".block--heading[data-title]")
            if head and head.find_parent(class_="block--group-wrapper") in (parent, None):
                return _slugify(head["data-title"])
            if parent.get("data-title"):
                return _slugify(parent["data-title"])
        for c in cls:
            m = ZONE_CLASS_RE.match(c)
            if m and m.group(1) not in ZONE_IGNORE:
                z = m.group(1)
                return ZONE_ALIASES.get(z, z)
    return "grelha"


def _item_from(a: Tag, url: str, info: dict, names: dict[str, str]) -> HomepageItem:
    box = _container(a)
    dbg: dict = {"url": "html:a[href]"}
    meta: dict = {}
    item = HomepageItem(url=url, site_article_id=info.get("id"))
    if info.get("id"):
        dbg["site_article_id"] = "url (id hex de 24 caracteres no fim)"

    title_el = None
    if box:
        title_el = box.select_one(".block--post-title a, .block--query-title a, .supplement a")
    title = _clean((title_el or a).get_text(" "))
    dbg["title"] = ("html:.block--post-title a" if title_el else "html:a") if title else None
    if not title:
        img = (box or a).find("img", alt=True)
        title = _clean(img["alt"]) if img and img.get("alt") and "avatar" not in _classes(img) else None
        dbg["title"] = "html:img[alt]" if title else None
    item.title = title

    if box:
        ex = box.select_one(".block--post-excerpt")
        if ex:
            item.lead = _clean(ex.get_text(" "))
            dbg["lead"] = "html:.block--post-excerpt"
        auth = box.select_one(".block--post-author-name a")
        if auth:
            item.byline_raw = _clean(auth.get_text(" "))
            item.authors, item.agencies = parse_byline(item.byline_raw, normalize_url(auth.get("href")))
            dbg["authors"] = "html:.block--post-author-name a (perfil /perfil/<slug>/<id>)"
        term = box.select_one(".block--post-terms a[href]")
        if term:
            item.section = _clean(term.get_text(" "))
            dbg["section"] = "html:.block--post-terms a"
        t = box.select_one(".block--query-time")
        if t and info.get("date"):
            item.published_at = _url_date_with_hhmm(info["date"], _clean(t.get_text()) or "")
            if item.published_at:
                item.published_at_precision = "datetime"
                dbg["published_at"] = "html:.block--query-time (HH:MM Lisboa) + data do URL"
        if box.select_one(".icon--video"):
            meta["has_video"] = True
        img = box.select_one(".post--thumbnail-wrapper img[src], figure img[src]")
        if img and "avatar" not in _classes(img):
            meta["image"] = {"url": img["src"]}

    sec_slug = info.get("section")
    if sec_slug:
        meta["section_slug"] = sec_slug
        if not item.section:
            item.section = names.get(sec_slug, sec_slug)
            dbg["section"] = "url (slug → nome do menu)"
    if not item.published_at and info.get("date"):
        item.published_at, item.published_at_precision = info["date"], "date"
        dbg["published_at"] = "url (AAAAMMDD, só data)"
    pt = SECTION_PIECE.get(sec_slug or "")
    item.piece_type = pt or ("noticia" if info["kind"] in {"article", "legacy"} else None)
    item.piece_type_raw = sec_slug if pt else (info.get("type") or None)
    dbg["piece_type"] = "url (secção opiniao → opiniao; resto → noticia; entrevistas só no artigo, pelas tags)"
    dbg["access"] = "sem marca de premium na homepage (o SOL não tem paywall nas amostras)"
    item.site_meta = meta
    item.extraction_debug = {k: v for k, v in dbg.items() if v}
    return item


def _merge(cur: HomepageItem, new: HomepageItem) -> None:
    for f in ("title", "lead", "byline_raw", "section"):
        if not getattr(cur, f) and getattr(new, f):
            setattr(cur, f, getattr(new, f))
            cur.extraction_debug[f] = new.extraction_debug.get(f)
    if not cur.authors and new.authors:
        cur.authors, cur.agencies = new.authors, new.agencies
        cur.extraction_debug["authors"] = new.extraction_debug.get("authors")
    if new.published_at and (cur.published_at_precision != "datetime") and new.published_at_precision == "datetime":
        cur.published_at, cur.published_at_precision = new.published_at, "datetime"
        cur.extraction_debug["published_at"] = new.extraction_debug.get("published_at")
    for k, v in new.site_meta.items():
        cur.site_meta.setdefault(k, v)
    if new.zone and new.zone not in cur.zones:
        cur.zones.append(new.zone)


def parse_homepage(html: str, base_url: str = BASE_URL, include_excluded: bool = False) -> list[HomepageItem]:
    """Peças da homepage (também serve para /ultimas e páginas de secção, que usam os mesmos blocos)."""
    soup = BeautifulSoup(html, "lxml")
    names = _section_names(soup)
    root = soup.find("main") or soup
    for noise in root.select("header, nav, footer, .side--nav, .section--subnav, .section--themes"):
        noise.decompose()
    items: dict[str, HomepageItem] = {}
    order: list[str] = []
    for a in root.find_all("a", href=True):
        url = normalize_url(a["href"], base_url)
        if not url:
            continue
        info = url_info(url)
        if not info:
            continue
        reason = _scope_reason(info)
        if reason and not include_excluded:
            continue
        key = info.get("id") or url
        new = _item_from(a, url, info, names)
        new.zone = _zone(a)
        new.zones = [new.zone]
        new.excluded_reason = reason
        if key in items:
            _merge(items[key], new)
        else:
            new.rank = len(order)
            items[key] = new
            order.append(key)
    return [items[k] for k in order]


# ------------------------------------------------------------------------------------ sitemaps / RSS

def _xml_soup(xml: str) -> BeautifulSoup:
    return BeautifulSoup(xml, "xml")


def parse_sitemap_index(xml: str) -> list[str]:
    """URLs dos sitemaps filhos (o /sitemaps/index.xml só tem item_1.xml, vazio nas amostras)."""
    soup = _xml_soup(xml)
    return [_clean(loc.get_text()) for loc in soup.select("sitemap > loc") if _clean(loc.get_text())]


def parse_sitemap(xml: str, base_url: str = BASE_URL, include_excluded: bool = False) -> list[HomepageItem]:
    """urlset (news/item/vídeos). Os de artigos (news.xml, item_N.xml) vinham vazios em 2026-12-03."""
    soup = _xml_soup(xml)
    out: list[HomepageItem] = []
    seen: set[str] = set()
    for node in soup.find_all("url"):
        loc = node.find("loc")
        url = normalize_url(_clean(loc.get_text()) if loc else None, base_url)
        info = url_info(url) if url else None
        if not info:
            continue
        reason = _scope_reason(info)
        if (reason and not include_excluded) or url in seen:
            continue
        seen.add(url)
        dbg: dict = {"url": "sitemap:loc"}
        item = HomepageItem(url=url, site_article_id=info.get("id"), excluded_reason=reason, rank=len(out))
        if info.get("id"):
            dbg["site_article_id"] = "url"
        news_title = node.find("title")   # news:title ou video:title (o parser xml ignora o prefixo)
        if news_title and _clean(news_title.get_text()):
            item.title = _clean(news_title.get_text())
            dbg["title"] = f"sitemap:{news_title.prefix or ''}:title"
        pub = node.find("publication_date")
        if pub and to_utc_iso(_clean(pub.get_text())):
            item.published_at, item.published_at_precision = to_utc_iso(_clean(pub.get_text())), "datetime"
            dbg["published_at"] = f"sitemap:{pub.prefix or ''}:publication_date"
        elif info.get("date"):
            item.published_at, item.published_at_precision = info["date"], "date"
            dbg["published_at"] = "url (AAAAMMDD, só data)"
        lastmod = node.find("lastmod")
        if lastmod and _clean(lastmod.get_text()):
            item.site_meta["lastmod"] = to_utc_iso(_clean(lastmod.get_text()))
        kw = node.find("keywords") or node.find("tag")
        if kw and _clean(kw.get_text()):
            item.site_meta["keywords"] = _clean(kw.get_text())
        if info.get("section"):
            item.site_meta["section_slug"] = info["section"]
            item.section = SECTION_NAMES.get(info["section"], info["section"])
            dbg["section"] = "url (slug)"
        pt = SECTION_PIECE.get(info.get("section") or "")
        item.piece_type = pt or ("noticia" if info["kind"] in {"article", "legacy"} else None)
        item.piece_type_raw = info.get("section") if pt else info.get("type")
        item.extraction_debug = dbg
        out.append(item)
    return out


def parse_feed(xml: str, base_url: str = BASE_URL, include_excluded: bool = False) -> list[HomepageItem]:
    """RSS /rss.xml ("Últimas", 50 itens ≈ 25 h). Só title, pubDate, link/guid e description (imagem + lead).

    A description traz um <img> como elemento XML e o lead em CDATA com entidades HTML (`&#xe1;`).
    """
    soup = _xml_soup(xml)
    out: list[HomepageItem] = []
    seen: set[str] = set()
    for node in soup.find_all("item"):
        link = node.find("link")
        guid = node.find("guid")
        raw = _clean(link.get_text()) if link and _clean(link.get_text()) else (_clean(guid.get_text()) if guid else None)
        url = normalize_url(raw, base_url)
        info = url_info(url) if url else None
        if not info:
            continue
        reason = _scope_reason(info)
        if (reason and not include_excluded) or url in seen:
            continue
        seen.add(url)
        dbg: dict = {"url": "rss:link"}
        item = HomepageItem(url=url, site_article_id=info.get("id"), excluded_reason=reason, rank=len(out))
        if info.get("id"):
            dbg["site_article_id"] = "url"
        title = node.find("title")
        if title:
            item.title = _clean(title.get_text())
            dbg["title"] = "rss:title"
        desc = node.find("description")
        if desc:
            img = desc.find("img")
            if img and img.get("src"):
                item.site_meta["image"] = {"url": img["src"]}
            text = "".join(s for s in desc.strings)
            lead = _clean(BeautifulSoup(html_lib.unescape(text), "lxml").get_text(" "))
            if lead:
                item.lead = lead
                dbg["lead"] = "rss:description (CDATA, entidades HTML)"
        pub = node.find("pubDate")
        if pub and to_utc_iso(_clean(pub.get_text())):
            item.published_at, item.published_at_precision = to_utc_iso(_clean(pub.get_text())), "datetime"
            dbg["published_at"] = "rss:pubDate"
        if info.get("section"):
            item.site_meta["section_slug"] = info["section"]
            item.section = SECTION_NAMES.get(info["section"], info["section"])
            dbg["section"] = "url (slug; o RSS não tem category)"
        pt = SECTION_PIECE.get(info.get("section") or "")
        item.piece_type = pt or ("noticia" if info["kind"] in {"article", "legacy"} else None)
        item.piece_type_raw = info.get("section") if pt else info.get("type")
        dbg["authors"] = "o RSS não tem autor"
        item.extraction_debug = dbg
        out.append(item)
    return out


# ------------------------------------------------------------------------------------------- artigo

def _jsonld(soup: BeautifulSoup) -> tuple[dict, dict]:
    """(NewsArticle, BreadcrumbList) do JSON-LD."""
    article, crumbs = {}, {}
    for s in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(s.string or s.get_text() or "")
        except (ValueError, TypeError):
            continue
        for d in data if isinstance(data, list) else (data.get("@graph") or [data]):
            if not isinstance(d, dict):
                continue
            t = d.get("@type")
            t = t if isinstance(t, list) else [t]
            if not article and any(x in {"NewsArticle", "Article", "ReportageNewsArticle", "OpinionNewsArticle",
                                         "AnalysisNewsArticle", "BlogPosting"} for x in t):
                article = d
            elif not crumbs and "BreadcrumbList" in t:
                crumbs = d
    return article, crumbs


def _meta(soup: BeautifulSoup, key: str) -> str | None:
    el = soup.find("meta", attrs={"property": key}) or soup.find("meta", attrs={"name": key})
    return _clean(el.get("content")) if el and el.get("content") is not None else None


def _iframe_url(src: str) -> str:
    src = _abs_url(src) or src
    m = re.search(r"youtube(?:-nocookie)?\.com/embed/([\w-]{6,})", src)
    if m:
        return f"https://www.youtube.com/watch?v={m.group(1)}"
    return _strip_tracking(src)


def _embed_from(el: Tag) -> Embed | None:
    m = MACRO_RE.match(el.name or "")
    if m:
        platform = m.group(1)
        attr, tpl = MACRO_URLS.get(platform, (None, None))
        val = el.get(attr) if attr else None
        if not val:   # macro desconhecida: primeiro atributo que pareça um ID/URL
            val = next((v for k, v in el.attrs.items() if isinstance(v, str) and v), None)
            if val and val.startswith("http"):
                return Embed(url=val, platform=platform)
        if val and tpl:
            return Embed(url=tpl.format(val), platform="x" if platform == "twitter" else platform)
        return None
    cls = _classes(el)
    if el.name == "blockquote":
        plat = next((p for c, p in EMBED_BLOCKQUOTE_PLATFORMS.items() if c in cls), None)
        if not plat:
            return None
        url = el.get("data-instgrm-permalink") or el.get("cite")
        if not url:
            links = [a["href"] for a in el.find_all("a", href=True)]
            url = next((u for u in reversed(links) if "/status/" in u or "/p/" in u or "/video/" in u),
                       links[-1] if links else None)
        if not url:
            return None
        text = el.find("p")
        return Embed(url=_strip_tracking(_abs_url(url) or url), platform=plat,
                     text=_clean(text.get_text(" ")) if text else None)
    if el.name == "iframe" and el.get("src"):
        src = el["src"]
        if any(h in src for h in EMBED_IFRAME_IGNORE_HOSTS):
            return None
        url = _iframe_url(src)
        return Embed(url=url, platform=_platform(url), text=_clean(el.get("title")))
    return None


def _inline_links(el: Tag) -> list[Link]:
    links = []
    for a in el.find_all("a", href=True):
        url = _abs_url(a["href"])
        text = _clean(a.get_text(" "))
        if not url or not text or url.startswith(("https://premium.iol.pt", "http://premium.iol.pt")):
            continue
        links.append(Link(text=text, url=_strip_tracking(url)))
    return links


def _is_noise(el: Tag) -> bool:
    for node in [el, *el.parents]:
        if not isinstance(node, Tag) or node.get("id") == "articleContent":
            break
        if NOISE_CLASS_RE.search(" ".join(_classes(node))) or node.name in {"aside", "script", "style", "form"}:
            return True
    return False


BLOCK_TAGS = {"p": "p", "h2": "h2", "h3": "h3", "h4": "h3", "h5": "h3", "li": "li", "blockquote": "quote"}


def _is_embed(el: Tag) -> bool:
    if MACRO_RE.match(el.name or "") or el.name == "iframe":
        return True
    return el.name == "blockquote" and bool(set(_classes(el)) & set(EMBED_BLOCKQUOTE_PLATFORMS))


def _text(el: Tag) -> str | None:
    """Texto do bloco sem inserir espaços nas tags inline (<strong>x</strong>, → "x,"); <br> conta como espaço."""
    parts = []
    for node in el.descendants:
        if isinstance(node, NavigableString):
            if type(node).__name__ in {"Comment", "Script", "Stylesheet"} or node.parent and node.parent.name in {"script", "style"}:
                continue
            parts.append(str(node))
        elif isinstance(node, Tag) and node.name == "br":
            parts.append(" ")
    return _clean("".join(parts))


def _body(content: Tag) -> tuple[list[Block], list[Embed], list[str]]:
    """Blocos e embeds do #articleContent, pela ordem do HTML."""
    blocks: list[Block] = []
    embeds: list[Embed] = []
    notes: list[str] = []
    for el in content.find_all(True):
        if _is_noise(el):
            continue
        # Dentro de um embed ou de outro bloco (p dentro de blockquote/li): conta uma vez, no contentor exterior.
        ancestors = [t for t in el.parents if isinstance(t, Tag) and content in t.parents]
        if any(_is_embed(t) or t.name in BLOCK_TAGS for t in ancestors):
            continue
        if _is_embed(el):
            emb = _embed_from(el)
            if emb:
                emb.block_index = len(blocks)
                embeds.append(emb)
            else:
                notes.append(f"embed <{el.name}> sem URL ignorado")
            continue
        kind = BLOCK_TAGS.get(el.name)
        text = _text(el) if kind else None
        if not text:
            continue
        links = _inline_links(el)
        if kind == "p" and links and len(text) <= PROMO_PARA_MAX_LEN and PROMO_PARA_RE.match(text):
            notes.append(f"parágrafo promocional removido: {text[:60]!r}")
            continue
        blocks.append(Block(kind=kind, text=text, links=links))
    return blocks, embeds, notes


def parse_credit(raw: str | None) -> tuple[list[str], str | None, str | None]:
    """Crédito fotográfico → (fotógrafos, agência, crédito tal como aparece).

    Vistos: "AP", "Instagram". Formatos previstos: "Nome/Lusa", "Lusa/Nome", "Nome", "DR".
    Redes sociais ("Instagram") são origem da imagem: vão para `agency`, sem fotógrafo.
    """
    raw = _clean(raw)
    if not raw:
        return [], None, None
    raw_noprefix = re.sub(r"^(?:Foto(?:grafia)?s?|Imagem|Créditos?)\s*:\s*", "", raw, flags=re.I)
    parts = [p.strip() for p in re.split(r"\s*/\s*|\s*\|\s*", raw_noprefix) if p.strip()]
    up = [p.upper() for p in parts]
    agency = next((PHOTO_AGENCIES[u] for u in up if u in PHOTO_AGENCIES), None)
    if agency is None:
        social = next((p for p, u in zip(parts, up) if u in SOCIAL_CREDITS), None)
        if social:
            return [], social, raw
    people = [_title_name(p) for p, u in zip(parts, up)
              if u not in PHOTO_AGENCIES and u not in CREDIT_NOISE and u not in SOCIAL_CREDITS
              and not ARCHIVE_RE.search(p)]
    if agency is None and len(people) > 1:
        # Sem agência conhecida não se distingue fotógrafo de fonte ("INE/Pordata"): só o crédito bruto.
        return [], None, raw
    return people, agency, raw


def _images(content: Tag | None, soup: BeautifulSoup, ld: dict) -> tuple[list[Image], str]:
    out: list[Image] = []
    notes = []
    figs = []
    if content:
        head = content.select_one(".block--group-media figure")
        if head:
            figs.append((head, True))
        figs += [(f, False) for f in content.find_all("figure")
                 if f is not head and not _is_noise(f) and not f.find_parent(class_="block--group-media")]
    for fig, is_main in figs:
        img = fig.find("img")
        url = _abs_url(img.get("src") or img.get("data-src")) if img else None
        if not url:
            continue
        cap_el = fig.find("figcaption")
        credit_src = None
        credit_text = None
        caption = None
        if cap_el is not None:
            credit_text = _clean(cap_el.get("content")) or _clean(cap_el.get_text(" "))
            credit_src = "html:figcaption.block--post-meta[content]"
            legend = fig.select_one(".legenda, .caption, .block--post-caption")
            caption = _clean(legend.get_text(" ")) if legend else None
        people, agency, credit = parse_credit(credit_text)
        out.append(Image(url=url, caption=caption, photographers=people, credit_raw=credit, agency=agency,
                         is_main=is_main, is_archive=bool(credit and ARCHIVE_RE.search(credit))))
        notes.append(f"{'principal' if is_main else 'corpo'}: {credit_src if credit else 'sem crédito'}"
                     + ("" if caption else ", sem legenda (o alt repete o título)"))
    if not out:
        ld_img = ld.get("image")
        ld_img = ld_img[0] if isinstance(ld_img, list) and ld_img else ld_img
        if isinstance(ld_img, dict) and ld_img.get("url"):
            out.append(Image(url=ld_img["url"], is_main=True))
            notes.append("principal: jsonld:image (sem crédito)")
        elif not ld_img:
            notes.append("sem imagem editorial")
    return out, "; ".join(notes)


def _piece_type(section_slug: str | None, tags: list[str]) -> tuple[str, str, str]:
    if section_slug in SECTION_PIECE:
        return SECTION_PIECE[section_slug], section_slug, "secção (iol:section / URL)"
    tag = next((t for t in tags if INTERVIEW_TAG_RE.match(_fold(t))), None)
    if tag:
        return "entrevista", f"tag:{tag}", "tag 'Entrevista' (tema /topicos/entrevista)"
    return "noticia", "artigo", "iol:content_type=artigo (sem marca de tipo de peça → noticia)"


def parse_article(html: str, url: str | None = None) -> Article:
    soup = BeautifulSoup(html, "lxml")
    ld, crumbs = _jsonld(soup)
    dbg: dict = {}
    meta: dict = {}
    art = Article(url=url)

    # URL e ID
    canon = soup.find("link", rel="canonical")
    art.canonical_url = normalize_url(canon.get("href")) if canon else None
    dbg["canonical_url"] = "link[rel=canonical]" if art.canonical_url else None
    if not art.canonical_url:
        art.canonical_url = normalize_url(_meta(soup, "og:url")) or (normalize_url(url) if url else None)
        dbg["canonical_url"] = "meta og:url / url" if art.canonical_url else None
    if url and normalize_url(url) and art.canonical_url and normalize_url(url) != art.canonical_url:
        art.aliases.append(normalize_url(url))
    art.site_article_id = _meta(soup, "iol:content")
    dbg["site_article_id"] = "meta iol:content" if art.site_article_id else None
    info = url_info(art.canonical_url or url or "") or {}
    if not art.site_article_id and info.get("id"):
        art.site_article_id = info["id"]
        dbg["site_article_id"] = "url"

    # Título e lead
    h1 = soup.select_one("article h1.block--post-title") or soup.find("h1")
    art.title = _clean(ld.get("headline")) or _meta(soup, "og:title") or (_clean(h1.get_text(" ")) if h1 else None)
    dbg["title"] = "jsonld:headline" if ld.get("headline") else ("meta og:title" if _meta(soup, "og:title") else "html:h1")
    ex = soup.select_one("article .block--post-excerpt")
    if ex and _clean(ex.get_text(" ")):
        art.lead = _clean(ex.get_text(" "))
        dbg["lead"] = "html:.block--post-excerpt"
    elif ld.get("description"):
        art.lead = _clean(ld["description"])
        dbg["lead"] = "jsonld:description"

    # Autores: o HTML visível manda. O JSON-LD erra na opinião ("Redação SOL" em vez do colunista).
    auth_links = soup.select("article .block--post-author-name a")
    ld_auth = ld.get("author")
    ld_names = [_clean(a.get("name")) for a in (ld_auth if isinstance(ld_auth, list) else [ld_auth])
                if isinstance(a, dict) and a.get("name")]
    if auth_links:
        art.byline_raw = ", ".join(_clean(a.get_text(" ")) for a in auth_links if _clean(a.get_text(" ")))
        for a in auth_links:
            authors, agencies = parse_byline(a.get_text(" "), normalize_url(a.get("href")))
            art.authors += authors
            art.agencies += [x for x in agencies if x not in art.agencies]
        dbg["authors"] = "html:.block--post-author-name a (url = /perfil/<slug>/<id>)"
        if ld_names and [_fold(n) for n in ld_names] != [_fold(a.name) for a in art.authors]:
            meta["jsonld_author"] = ld_names
            dbg["authors"] += f"; jsonld:author diverge ({', '.join(ld_names)}) → ignorado"
    else:
        byline = ", ".join(ld_names) or _meta(soup, "iol:author")
        if byline:
            art.byline_raw = byline
            art.authors, art.agencies = parse_byline(byline)
            dbg["authors"] = "jsonld:author" if ld_names else "meta iol:author"
    for au in art.authors:
        if COLLECTIVE_RE.match(au.name) or "/" in au.name:
            meta.setdefault("collective_byline", au.name)

    # Datas
    pub = to_utc_iso(ld.get("datePublished"))
    if pub:
        art.published_at, dbg["published_at"] = pub, "jsonld:datePublished"
    else:
        tm = soup.select_one("article .block--post-date time[datetime]")
        art.published_at = to_utc_iso(_meta(soup, "publish-date")) or (_date_from_java(tm["datetime"]) if tm else None)
        dbg["published_at"] = "meta publish-date / html:time[datetime]" if art.published_at else None
    if art.published_at:
        art.published_at_precision = "datetime"
    mod = to_utc_iso(ld.get("dateModified"))
    if mod and art.published_at:
        if mod < art.published_at:
            # Peça agendada (ex.: edição semanal às 07:00): última edição antes de sair → não é actualização.
            meta["modified_before_publish"] = mod
            dbg["updated_at"] = "jsonld:dateModified < datePublished (peça agendada) → None"
        elif mod != art.published_at:
            delta = (datetime.fromisoformat(mod) - datetime.fromisoformat(art.published_at)).total_seconds()
            if delta < UPDATED_MIN_DELTA_S:
                meta["cms_modified"] = mod
                dbg["updated_at"] = (f"jsonld:dateModified {delta:.1f} s depois da publicação (< UPDATED_MIN_DELTA_S="
                                     f"{UPDATED_MIN_DELTA_S}): gravação do CMS → None")
            else:
                art.updated_at, dbg["updated_at"] = mod, "jsonld:dateModified"

    # Secção e tags
    sec_slug = _meta(soup, "iol:section") or info.get("section")
    parent_slug = _meta(soup, "iol:section_parent")
    names = _section_names(soup)
    crumb_names = [(_clean(e.get("name")), e.get("position", 0)) for e in crumbs.get("itemListElement", [])
                   if isinstance(e, dict)]
    crumb_names = [n for n, _ in sorted(crumb_names, key=lambda x: x[1]) if n and n not in {"Início"}]
    term = soup.select_one("article .block--post-terms a")
    if parent_slug:
        art.section = names.get(parent_slug, parent_slug)
        art.subsection = (crumb_names[-1] if len(crumb_names) > 1 else None) or names.get(sec_slug, sec_slug)
        dbg["section"] = "meta iol:section_parent / iol:section"
    elif crumb_names:
        art.section = crumb_names[0]
        art.subsection = crumb_names[1] if len(crumb_names) > 1 else None
        dbg["section"] = "jsonld:BreadcrumbList"
    elif term:
        art.section = _clean(term.get_text(" "))
        dbg["section"] = "html:.block--post-terms a"
    elif sec_slug:
        art.section = names.get(sec_slug, sec_slug)
        dbg["section"] = "meta iol:section (slug → nome)"
    meta["section_slug"] = sec_slug
    if _meta(soup, "iol:ctags"):
        meta["ctags"] = [t.strip() for t in _meta(soup, "iol:ctags").split(",") if t.strip()]
    raw_tags = [t.strip() for t in (_meta(soup, "iol:tags") or "").split(",") if t.strip()]
    tag_src = "meta iol:tags"
    if not raw_tags:
        raw_tags = [_clean(a.get_text(" ")) for a in soup.select(".block--group-tags .block--tag a")]
        tag_src = "html:.block--group-tags a"
    seen = set()
    for t in raw_tags:
        if t and _fold(t) not in seen:
            seen.add(_fold(t))
            art.tags.append(t)
    dbg["tags"] = tag_src if art.tags else None
    if _meta(soup, "category"):
        meta["category"] = _meta(soup, "category")

    # Tipo de peça
    art.piece_type, art.piece_type_raw, dbg["piece_type"] = _piece_type(sec_slug, art.tags)
    meta["content_type"] = _meta(soup, "iol:content_type")

    # Âmbito
    reason = None
    ct = meta["content_type"]
    if info.get("kind") == "video" or (ct and "video" in ct.lower()):
        reason = "video"
        dbg["out_of_scope"] = f"vídeo (url /videos/ ou iol:content_type={ct})"
    elif ct and ct != "artigo":
        dbg["content_type"] = f"iol:content_type={ct} desconhecido (só 'artigo' visto nas amostras)"
    if not reason and (sec_slug in SECTION_OUT_OF_SCOPE or parent_slug in SECTION_OUT_OF_SCOPE):
        reason = SECTION_OUT_OF_SCOPE.get(sec_slug) or SECTION_OUT_OF_SCOPE.get(parent_slug)
        dbg["out_of_scope"] = f"secção {sec_slug or parent_slug}"
    if not reason and _meta(soup, "iol:pub_tag") and re.search(r"patrocin|branded|parceria", _meta(soup, "iol:pub_tag"), re.I):
        reason = "patrocinado"
        dbg["out_of_scope"] = "meta iol:pub_tag"
    if _meta(soup, "iol:episode") or _meta(soup, "iol:programme_name"):
        meta["programme"] = {"episode": _meta(soup, "iol:episode"), "name": _meta(soup, "iol:programme_name")}
        reason = reason or "podcast"
        dbg["out_of_scope"] = "meta iol:episode/iol:programme_name preenchido"

    prog = next((t for t in art.tags if PROGRAMME_TAG_RE.match(_fold(t))), None)
    if prog:
        meta["programme_tag"] = prog
        if not PROGRAMME_ARTICLES_IN_SCOPE:
            reason = reason or "podcast"
            dbg["out_of_scope"] = f"tag {prog} (PROGRAMME_ARTICLES_IN_SCOPE=False)"

    # Corpo
    content = soup.select_one("#articleContent") or soup.select_one("article .block--group-text")
    blocks, embeds, notes = _body(content) if content else ([], [], ["sem #articleContent"])
    if art.piece_type == "opiniao" and blocks:
        last_el = None
        for p in reversed(content.find_all("p")):
            if _clean(p.get_text(" ")):
                last_el = p
                break
        tail = blocks[-1]
        if (last_el is not None and len(tail.text) <= COLUMNIST_TAIL_MAX_LEN and last_el.find(["em", "i"])
                and _clean("".join(e.get_text(" ") for e in last_el.find_all(["em", "i"]))) == tail.text):
            meta["columnist_description"] = tail.text
            blocks.pop()
            notes.append("último parágrafo em itálico = apresentação do colunista → site_meta.columnist_description")
    art.body, art.embeds = blocks, embeds
    art.body_source = "html" if blocks else None
    art.word_count = sum(len(b.text.split()) for b in blocks)
    dbg["body"] = "html:#articleContent (p, h2–h4, li, blockquote; sem media, destaque fixo, relacionados, pub)"
    if notes:
        dbg["body"] += "; " + "; ".join(notes)
    if embeds:
        dbg["embeds"] = "html:<iol-*-macro> / blockquote / iframe em #articleContent"

    # Agências: assinatura ou "(Lusa)" no fim do último parágrafo.
    if blocks and not art.agencies:
        m = AGENCY_TAIL_RE.search(blocks[-1].text)
        if m:
            art.agencies.append(AGENCIES[m.group(1).lower()])
            dbg["agencies"] = "fim do último parágrafo"
    if art.agencies and "agencies" not in dbg:
        dbg["agencies"] = "assinatura (ex.: SOL/Lusa)"

    # Acesso
    premium_marks = []
    if ld.get("isAccessibleForFree") in (False, "false", "False"):
        premium_marks.append("jsonld:isAccessibleForFree=false")
    if soup.find(class_=PREMIUM_CLASS_RE) and not soup.find(class_=PREMIUM_CLASS_RE).find_parent(
            class_=re.compile(r"premium-bar|premium-cta|pub-outer")):
        premium_marks.append("html:classe de paywall")
    if premium_marks:
        art.access = ACCESS_PREMIUM
        dbg["access"] = ", ".join(premium_marks)
        if art.word_count < PREMIUM_MIN_WORDS:
            reason = reason or "premium_sem_texto_integral"
            art.body, art.embeds, art.body_complete, art.word_count = [], [], False, 0
            art.body_source = None
            dbg["body"] = f"premium com corpo truncado (< {PREMIUM_MIN_WORDS} palavras) → body=[]"
        else:
            art.body_complete = True
    else:
        art.access = ACCESS_FREE
        dbg["access"] = ("sem marca de paywall (JSON-LD sem isAccessibleForFree; 'TORNE-SE PREMIUM' é a "
                         "subscrição premium.iol.pt, não fecha artigos)")
        art.body_complete = bool(blocks)
    dbg["body_complete"] = ("sem paywall e corpo não vazio (o JSON-LD não traz articleBody para comparar)"
                            if art.body_complete else "corpo vazio ou truncado")
    art.out_of_scope = reason
    if reason == "premium_sem_texto_integral":
        art.body_complete = False

    # Imagens
    art.images, dbg["images"] = _images(content, soup, ld)
    ld_img = ld.get("image")
    if isinstance(ld_img, dict) and ld_img.get("name"):
        meta["image_name"] = ld_img["name"]

    meta = {k: v for k, v in meta.items() if v not in (None, "", [], {})}
    art.site_meta = meta
    art.extraction_debug = {k: v for k, v in dbg.items() if v}
    return art


# -------------------------------------------------------------------------------------------- runner

def _summary_items(label: str, items: list[HomepageItem], n: int = 10) -> None:
    def cnt(f):
        return sum(1 for i in items if f(i))
    print(f"== {label}: {len(items)} artigos")
    print(f"   com ID: {cnt(lambda i: i.site_article_id)} · data: {cnt(lambda i: i.published_at)} · "
          f"secção: {cnt(lambda i: i.section)} · lead: {cnt(lambda i: i.lead)} · autores: {cnt(lambda i: i.authors)} · "
          f"piece_type: {cnt(lambda i: i.piece_type)}")
    for i in items[:n]:
        print(f"   {i.rank:>3} [{i.site_article_id or '-'}] {i.published_at or '-'} | {i.zone or '-'} | "
              f"{i.section or '-'} | {i.piece_type or '-'} | {i.title}")


def _xml_kind(text: str) -> str | None:
    head = re.sub(r"<\?xml[^>]*\?>", "", text[:2000]).lstrip()
    m = re.match(r"<\s*([a-zA-Z:]+)", head)
    return m.group(1).split(":")[-1].lower() if m else None


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        print(__doc__.split("Uso:")[1], file=sys.stderr)
        return 2
    hp_path, art_path, *xml_paths = map(Path, argv)
    out_dir = Path(__file__).resolve().parents[2] / "sites" / "out"   # raiz do projecto, independente do cwd
    out_dir.mkdir(parents=True, exist_ok=True)

    def dump(name: str, data) -> None:
        (out_dir / f"{SITE}_{name}.json").write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    hp_html = hp_path.read_text(encoding="utf-8")
    items = parse_homepage(hp_html)
    dump("homepage", [i.to_dict() for i in items])
    _summary_items("Homepage", items)
    excl = [i for i in parse_homepage(hp_html, include_excluded=True) if i.excluded_reason]
    dump("homepage_excluded", [i.to_dict() for i in excl])
    reasons: dict[str, int] = {}
    for i in excl:
        reasons[i.excluded_reason] = reasons.get(i.excluded_reason, 0) + 1
    print(f"   excluídos: {len(excl)} {reasons}")

    for p in xml_paths:
        text = p.read_text(encoding="utf-8")
        kind = _xml_kind(text)
        if kind == "rss":
            fd = parse_feed(text)
            dump("feed", [i.to_dict() for i in fd])
            _summary_items(f"RSS {p.name}", fd, n=3)
        elif kind == "urlset":
            sm = parse_sitemap(text, include_excluded=True)
            dump(f"sitemap_{p.stem}", [i.to_dict() for i in sm])
            print(f"== Sitemap {p.name}: {sum(1 for i in sm if not i.excluded_reason)} artigos, "
                  f"{sum(1 for i in sm if i.excluded_reason)} excluídos")
        elif kind == "sitemapindex":
            print(f"== Índice {p.name}: {parse_sitemap_index(text)}")
        else:
            print(f"== {p.name}: formato desconhecido ({kind})")

    article = parse_article(art_path.read_text(encoding="utf-8"))
    dump("article", article.to_dict())
    kinds = {k: sum(1 for b in article.body if b.kind == k) for k in {b.kind for b in article.body}}
    print("== Artigo")
    print(f"   título:     {article.title}")
    print(f"   ID:         {article.site_article_id} · tipo: {article.piece_type} ({article.piece_type_raw})")
    print(f"   acesso:     {article.access} · corpo completo: {article.body_complete} · fonte: {article.body_source}")
    print(f"   autores:    {', '.join(f'{a.name} ({a.role})' for a in article.authors) or '-'}")
    print(f"   agências:   {', '.join(article.agencies) or '-'}")
    print(f"   publicado:  {article.published_at} · actualizado: {article.updated_at}")
    print(f"   secção:     {article.section} / {article.subsection} · tags: {', '.join(article.tags) or '-'}")
    for im in article.images:
        print(f"   imagem:     {'principal' if im.is_main else 'corpo'} · {im.credit_raw} → {im.photographers} / {im.agency}")
    print(f"   âmbito:     {article.out_of_scope or 'ok'}")
    print(f"   corpo:      {len(article.body)} blocos {kinds} · {article.word_count} palavras · "
          f"{sum(len(b.links) for b in article.body)} links inline · {len(article.embeds)} embeds")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
