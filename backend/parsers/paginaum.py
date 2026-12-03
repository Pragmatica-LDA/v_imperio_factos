"""Parser do Página UM (paginaum.pt) — contrato v2.2 (parsers/base.py).

Frontend Next.js (App Router, `self.__next_f.push`, deploy Vercel `?dpl=`) com um WordPress "headless" por trás
(media em `p1-media-uploads.s3…/AAAA/MM/<ficheiro>`, miniaturas `-150x150`, utilizadores `/author/<nicename>`).
A homepage não tem JSON-LD nem dados estruturados: o RSC payload é só a árvore de render (as mesmas strings do
HTML), por isso a homepage lê-se do HTML.

ATENÇÃO: `parse_article`, `parse_sitemap*` e `parse_feed` NÃO estão validados com amostras reais (o site devolveu
429 ao robots.txt; ver docs/sites/paginaum.md). São defensivos: dados estruturados (JSON-LD, meta og:/article:)
primeiro, depois o HTML, depois o RSC; tudo o que é heurística fica em `extraction_debug`.

Uso:
    python3 -m parsers.paginaum <homepage.html> <artigo.html> [sitemap.xml|feed.xml ...]
"""

from __future__ import annotations

import html as html_lib
import json
import re
import sys
import unicodedata
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path
from urllib.parse import parse_qs, parse_qsl, unquote, urlencode, urljoin, urlsplit, urlunsplit

from bs4 import BeautifulSoup, Tag

from parsers.base import (
    ACCESS_FREE,
    ACCESS_PREMIUM,
    AGENCY_GENERIC,
    Article,
    Author,
    Block,
    Embed,
    HomepageItem,
    Image,
    Link,
    to_utc_iso,
)

SITE = "paginaum"
BASE_URL = "https://paginaum.pt/"
HOST = "paginaum.pt"

# ------------------------------------------------------------------------------------- configuração

# Artigos: /AAAA/MM/DD/<slug> (a homepage usa as duas formas, com e sem barra final; normaliza-se sem barra).
ARTICLE_PATH_RE = re.compile(r"^/(?P<y>\d{4})/(?P<m>\d{2})/(?P<d>\d{2})/(?P<slug>[^/]+)/?$")
CATEGORY_PATH_RE = re.compile(r"^/cat/(?P<slug>[^/]+)/?$")
AUTHOR_PATH_RE = re.compile(r"^/author/(?P<slug>[^/]+)/?$")

# Categorias (/cat/<slug>) -> piece_type. As outras (rubricas: corpus, arranhadelas, visaodomundo…) ficam None.
CATEGORY_PIECE = {"opiniao": "opiniao", "editorial": "editorial", "cronica": "cronica",
                  "entrevistas": "entrevista", "horapolitica": "entrevista"}
# Categorias fora de âmbito (motivo).
CATEGORY_EXCLUDED = {"p1podcast": "podcast", "podcast": "podcast", "podcasts": "podcast", "video": "video",
                     "videos": "video", "patrocinado": "patrocinado", "publireportagem": "patrocinado"}

# Antetítulo (kicker) dos cartões grandes: a cor distingue colunas/opinião de notícias (heurística).
KICKER_OPINION_CLASSES = {"bg-blue-900"}
KICKER_NEWS_CLASSES = {"bg-primary-dark"}
# Palavra do antetítulo/etiqueta que diz o tipo de peça (sem acentos/maiúsculas): só no início ou depois de ":"
# ("AS REDES DO PODER: INVESTIGAÇÃO PÁGINA UM"), para não apanhar "…PARA SILENCIAR INVESTIGAÇÃO…".
KICKER_PIECE_RE = re.compile(r"(?:^|:\s*)(editorial|reportagem|cronica|entrevista|opiniao|analise|investigacao)\b")
KICKER_PIECE = {"editorial": "editorial", "reportagem": "reportagem", "cronica": "cronica",
                "entrevista": "entrevista", "opiniao": "opiniao", "analise": "analise",
                "investigacao": "investigacao"}
# "EDITORIAL DE PEDRO ALMEIDA VIEIRA", "REPORTAGEM DE BOŠTJAN VIDEMŠEK NA ESTÓNIA" -> autor.
KICKER_AUTHOR_RE = re.compile(
    r"^(?:editorial|reportagem|cr[óo]nica|opini[ãa]o|an[áa]lise|entrevista)\s+de\s+(?P<name>.+)$", re.I)
# O nome acaba antes de um complemento de lugar/tema ("… NA ESTÓNIA").
KICKER_NAME_STOP_RE = re.compile(r"\s+(?:na|no|nas|nos|em|sobre|para|ao|à|a partir)\s+", re.I)
# Promoções institucionais do próprio jornal (livros, loja, campanhas): antetítulo típico.
PROMO_KICKER_RE = re.compile(
    r"^(?:novidade\b|pr[ée]-venda|j[áa] (?:à|a) venda|j[áa] dispon[íi]vel|com aut[óo]grafo|edi[çc][ãa]o limitada|"
    r"encomende|garanta)", re.I)

# Zona dos cartões grandes: o primeiro é "destaque"; depois "grelha" ou o separador (h2 sem links) acima.
ZONE_FIRST = "destaque"
ZONE_DEFAULT = "grelha"
GRID_POS_RE = re.compile(r"^lg:(row|col)-start-(\d+)$")

# Hosts de imagens (S3 do WordPress) e do optimizador do Next.js.
NEXT_IMAGE_PATH = "/_next/image"

# --- Artigo (validado com 1 amostra real: coluna de opinião; resto por validar) ---
# Contentores candidatos ao corpo, por ordem de preferência (WordPress headless + Tailwind).
BODY_SELECTORS = ["[itemprop=articleBody]", ".entry-content", ".post-content", ".article-content",
                  ".article-body", ".wp-content", ".post-body", ".prose", "article .content"]
# Um contentor só conta como corpo se tiver pelo menos N palavras em blocos.
BODY_MIN_WORDS = 40
# Corpo: o JSON-LD substitui o HTML se tiver > X vezes mais texto; o HTML é "completo" se cobrir ≥ Y do JSON-LD.
BODY_TRUNCATED_RATIO = 1.1
BODY_COMPLETE_MIN_COVER = 0.9
# Vídeo puro: corpo com menos de N palavras e um embed de vídeo.
VIDEO_MAX_WORDS = 80
VIDEO_PLATFORMS = {"youtube", "vimeo", "dailymotion"}
# Ruído dentro do corpo (classes do elemento ou de um antepassado dentro do contentor).
NOISE_CLASS_RE = re.compile(
    r"newsletter|share|social|related|relacionad|donat|donativ|subscri|advert|banner|promo|paywall|"
    r"read-more|leia-tambem|author-box|tags?-list|comments?\b", re.I)
NOISE_TAGS = ("aside", "nav", "header", "footer", "form", "button", "figure", "figcaption", "script", "style",
              "noscript")
# Parágrafos/linhas promocionais (apoio financeiro, newsletter, livros) — comparação sem acentos.
PROMO_TEXT_RE = re.compile(
    r"^(?:o jornalismo independente \(so\) depende dos leitores|nao dependemos de grupos economicos|"
    r"subscreva a nossa newsletter|antecipe as noticias|contribuir$|apoie o pagina um|"
    r"leia (?:tambem|mais)\b|veja (?:tambem|aqui)\b|siga o pagina um|garanta o seu exemplar)", re.I)
PROMO_LINK_HOSTS = ("kit.com", "myshopify.com")
PROMO_LINK_PATHS = ("/donativos",)
PROMO_PARA_MAX_LEN = 220
# Marcas de paywall no HTML (o Página UM parece ser de acesso livre: por validar).
PAYWALL_CLASS_RE = re.compile(r"paywall|premium|subscriber|assinantes|exclusivo-assinantes|piano", re.I)
PAYWALL_TEXT_RE = re.compile(r"exclusivo (?:para )?assinantes|conte[úu]do (?:exclusivo|reservado) a assinantes", re.I)
# Patrocinado / live blog (texto de antetítulo, secção, tags ou JSON-LD).
SPONSORED_RE = re.compile(r"\b(conte[úu]do patrocinado|patrocinad[oa]|publireportagem|parceria comercial|"
                          r"conte[úu]do de marca|branded content)\b", re.I)
LIVEBLOG_TYPES = {"LiveBlogPosting"}
ARTICLE_LD_TYPES = {"NewsArticle", "Article", "ReportageNewsArticle", "OpinionNewsArticle", "AnalysisNewsArticle",
                    "BlogPosting", "LiveBlogPosting", "BackgroundNewsArticle", "ReviewNewsArticle"}
LD_TYPE_PIECE = {"OpinionNewsArticle": "opiniao", "ReportageNewsArticle": "reportagem",
                 "AnalysisNewsArticle": "analise", "ReviewNewsArticle": "critica"}

# Assinaturas colectivas e agências.
COLLECTIVE_RE = re.compile(r"^(?:reda[cç][çc][ãa]o|redacção|reda[cç][ãa]o)(?:\s+(?:do\s+)?p[áa]gina um)?$|^p[áa]gina um$",
                           re.I)
AGENCIES = {"lusa": "Lusa", "agência lusa": "Lusa", "agencia lusa": "Lusa", "afp": "AFP", "reuters": "Reuters",
            "efe": "EFE", "ap": "AP", "associated press": "AP", "bloomberg": "Bloomberg"}
AGENCY_TAIL_RE = re.compile(r"(?:^|[\s(—–-])\(?(Lusa|AFP|Reuters|EFE)\)?\s*\.?$")
NAME_PARTICLES = {"de", "da", "do", "das", "dos", "e"}

# Créditos fotográficos (legendas WordPress): "Foto: X", "Fotografia: X/Lusa", "(Imagem: Unsplash)", "D.R."
CREDIT_RE = re.compile(r"(?:^|[\s(|—–-])(?:fotos?|fotografias?|imagem|imagens|cr[ée]ditos?|ilustra[çc][ãa]o)\s*:\s*"
                       r"(?P<credit>[^)|]+?)\s*\)?\s*$", re.I)
PHOTO_AGENCIES = {"lusa": "Lusa", "epa": "EPA", "afp": "AFP", "reuters": "Reuters", "ap": "AP",
                  "getty images": "Getty Images", "gettyimages": "Getty Images", "unsplash": "Unsplash",
                  "pixabay": "Pixabay", "pexels": "Pexels", "wikimedia commons": "Wikimedia Commons",
                  "página um": "Página UM", "pagina um": "Página UM", "global imagens": "Global Imagens"}
NO_PHOTOGRAPHER = {"d.r.", "d.r", "dr", "d. r.", "d. r", "direitos reservados", "arquivo", "dr."}
ARCHIVE_RE = re.compile(r"\b(arquivo|archive|file photo)\b", re.I)

# Embeds.
EMBED_BLOCKQUOTE_PLATFORMS = {"twitter-tweet": "x", "twitter-video": "x", "instagram-media": "instagram",
                              "tiktok-embed": "tiktok"}
EMBED_HOST_PLATFORMS = {"youtube.com": "youtube", "youtube-nocookie.com": "youtube", "youtu.be": "youtube",
                        "vimeo.com": "vimeo", "facebook.com": "facebook", "instagram.com": "instagram",
                        "twitter.com": "x", "x.com": "x", "tiktok.com": "tiktok", "spotify.com": "spotify",
                        "soundcloud.com": "soundcloud", "dailymotion.com": "dailymotion",
                        "flourish.studio": "flourish", "datawrapper.de": "datawrapper", "scribd.com": "scribd",
                        "google.com": "google"}
EMBED_IFRAME_IGNORE_HOSTS = ("googletagmanager.com", "doubleclick.net", "googlesyndication.com")
TWEET_STATUS_RE = re.compile(r"^https?://(?:www\.|mobile\.)?(?:twitter|x)\.com/[^/]+/status/\d+", re.I)
TRACKING_PARAM_RE = re.compile(r"^(?:utm_\w+|fbclid|gclid|igshid|ref_src|ref_url|mc_cid|mc_eid)$", re.I)

NS = {"sm": "http://www.sitemaps.org/schemas/sitemap/0.9",
      "news": "http://www.google.com/schemas/sitemap-news/0.9",
      "image": "http://www.google.com/schemas/sitemap-image/1.1",
      "dc": "http://purl.org/dc/elements/1.1/",
      "content": "http://purl.org/rss/1.0/modules/content/",
      "media": "http://search.yahoo.com/mrss/",
      "atom": "http://www.w3.org/2005/Atom"}


# --------------------------------------------------------------------------------------------- utils

def _clean(text: str | None) -> str | None:
    if text is None:
        return None
    text = re.sub(r"\s+", " ", html_lib.unescape(str(text)).replace("\xa0", " ")).strip()
    return text or None


def _columnist_bio(text: str, authors: list) -> bool:
    """O parágrafo é a nota biográfica de um dos autores: começa pelo nome dele seguido de "é"/"foi" e é curto."""
    t = _fold(text)
    if not t or len(t.split()) > 60:
        return False
    return any(a.name and re.match(rf"{re.escape(_fold(a.name))}\s+(e|foi)\s", t) for a in authors)


def _fold(text: str | None) -> str:
    text = unicodedata.normalize("NFKD", text or "")
    return "".join(c for c in text if not unicodedata.combining(c)).lower().strip()


def _slugify(text: str | None) -> str | None:
    s = re.sub(r"[^a-z0-9]+", "-", _fold(text)).strip("-")
    return s or None


def _classes(tag: Tag) -> list[str]:
    return list(tag.get("class") or [])


def _host(url: str) -> str:
    return urlsplit(url).netloc.lower().split(":")[0].removeprefix("www.")


def normalize_url(href: str | None, base_url: str = BASE_URL) -> str | None:
    """URL absoluto https://paginaum.pt/<path> sem barra final, sem query/fragmento. None se for de outro host."""
    if not href or href.startswith(("#", "javascript:", "mailto:", "tel:")):
        return None
    parts = urlsplit(urljoin(base_url, href.strip()))
    if _host(parts.geturl()) != HOST:
        return None
    path = parts.path.rstrip("/") or "/"
    return urlunsplit(("https", HOST, path, "", ""))


def is_article_url(url: str | None) -> bool:
    return bool(url) and _host(url) == HOST and bool(ARTICLE_PATH_RE.match(urlsplit(url).path))


def _url_date(url: str | None) -> str | None:
    m = ARTICLE_PATH_RE.match(urlsplit(url or "").path)
    return f"{m['y']}-{m['m']}-{m['d']}" if m else None


def _abs_url(href: str | None) -> str | None:
    if not href or href.startswith(("#", "javascript:", "mailto:", "tel:")):
        return None
    return urljoin(BASE_URL, href.strip()).split("#")[0] or None


def _strip_tracking(url: str) -> str:
    parts = urlsplit(url)
    if not parts.query:
        return url
    q = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if not TRACKING_PARAM_RE.match(k)]
    return urlunsplit(parts._replace(query=urlencode(q)))


def unwrap_image_url(src: str | None) -> str | None:
    """`/_next/image?url=<original>&w=…` -> URL original (S3). Outros URLs ficam absolutos."""
    if not src or src.startswith("data:"):
        return None
    parts = urlsplit(urljoin(BASE_URL, src.strip()))
    if parts.path == NEXT_IMAGE_PATH:
        inner = parse_qs(parts.query).get("url", [None])[0]
        return urljoin(BASE_URL, unquote(inner)) if inner else None
    return parts.geturl()


def _img_src(img: Tag | None) -> str | None:
    if img is None:
        return None
    src = img.get("src") or img.get("data-src")
    if not src and img.get("srcset"):
        src = img["srcset"].split(",")[0].split()[0]
    return unwrap_image_url(src)


def _title_name(name: str) -> str:
    """'PEDRO ALMEIDA VIEIRA' -> 'Pedro Almeida Vieira' (só se vier todo em maiúsculas)."""
    name = _clean(name) or ""
    if name != name.upper():
        return name
    words = [w.lower() if w.lower() in NAME_PARTICLES else w.capitalize() for w in name.split()]
    if words:
        words[0] = words[0][0].upper() + words[0][1:]
    return " ".join(words)


def _grid_pos(block: Tag) -> tuple[int | None, int | None]:
    row = col = None
    for c in _classes(block):
        if m := GRID_POS_RE.match(c):
            if m.group(1) == "row":
                row = int(m.group(2))
            else:
                col = int(m.group(2))
    return row, col


def _author_from_name(name: str, url: str | None = None, role: str | None = "texto") -> tuple[Author, str | None]:
    """Author a partir do nome; devolve também a agência, se a assinatura for de uma agência."""
    name = _clean(name) or name
    affiliation = None
    if m := re.match(r"^(.*?)\s*\(([^()]+)\)$", name):
        name, affiliation = m.group(1).strip(), m.group(2).strip()
    agency = AGENCIES.get(_fold(name)) or (AGENCIES.get(_fold(affiliation)) if affiliation else None)
    if re.search(r"ag[êe]ncias$", _fold(name)):
        agency = AGENCY_GENERIC
    return Author(name=name, role=role, url=url, affiliation=affiliation), agency


def _split_names(byline: str) -> list[str]:
    parts = re.split(r"\s*(?:,|;|\s+e\s+|&)\s*", byline.strip())
    return [p for p in (x.strip() for x in parts) if p]


def _dedupe(values) -> list[str]:
    out, seen = [], set()
    for v in values:
        v = _clean(v)
        if v and _fold(v) not in seen:
            seen.add(_fold(v))
            out.append(v)
    return out


# ------------------------------------------------------------------------------------------ homepage

def _nav_categories(soup: BeautifulSoup) -> dict[str, str]:
    """slug -> nome das categorias do menu (`/cat/<slug>`) e de `/cultura`."""
    out = {}
    for a in soup.select("nav a[href]"):
        path = urlsplit(a["href"]).path
        name = _clean(a.get_text(" "))
        if not name:
            continue
        if m := CATEGORY_PATH_RE.match(path):
            out[m["slug"]] = name
        elif path.rstrip("/") == "/cultura":
            out["cultura"] = name
    return out


def _block_header(block: Tag) -> tuple[str | None, str | None]:
    """(título, slug da categoria) de um bloco com cabeçalho: h2 + "Ver tudo" (/cat/<slug>) ou secção Cultura."""
    for a in block.find_all("a", href=True):
        path = urlsplit(a["href"]).path
        m = CATEGORY_PATH_RE.match(path)
        if m or path.rstrip("/") == "/cultura":
            h2 = block.find("h2")
            title = _clean(h2.get_text(" ")) if h2 and not h2.find("a", href=True) else None
            if title:
                return title, (m["slug"] if m else "cultura")
    return None, None


def _is_divider(block: Tag) -> str | None:
    """Separador de zona: bloco só com um h2 e sem links (ex.: "Memória de elefante")."""
    if block.find("a", href=True):
        return None
    h2 = block.find("h2")
    return _clean(h2.get_text(" ")) if h2 else None


def _card(a: Tag, block: Tag) -> Tag:
    """Contentor do cartão de um link: slide do carrossel, <article>, <li> ou o bloco inteiro."""
    for p in a.parents:
        if p is block:
            break
        if p.name in ("article", "li") or p.get("role") == "group":
            return p
    return block


def _kicker(card: Tag) -> tuple[str | None, list[str]]:
    el = card.select_one("div.uppercase")
    if not el:
        return None, []
    return _clean(el.get_text(" ")), [c for c in _classes(el) if c.startswith("bg-")]


def _piece_from_text(text: str | None) -> str | None:
    m = KICKER_PIECE_RE.search(_fold(text))
    return KICKER_PIECE[m.group(1)] if m else None


def _author_from_label(text: str | None) -> str | None:
    m = KICKER_AUTHOR_RE.match((text or "").strip())
    if not m:
        return None
    name = KICKER_NAME_STOP_RE.split(m["name"].strip())[0]
    return _title_name(name) if name else None


def _homepage_item(a: Tag, url: str, block: Tag, ctx: dict) -> HomepageItem:
    card = _card(a, block)
    dbg: dict[str, str] = {"url": "html:a[href]"}
    meta: dict = {}
    item = HomepageItem(url=url, zone=ctx["zone"], zones=[ctx["zone"]])

    # Título: h2/h3 com serifa (carrossel: o h3 de baixo; o h3.font-sans de cima é uma etiqueta).
    title_el = (card.find("h2") if card.find("h2") and card.find("h2").find("a", href=True) else None) \
        or next((h for h in card.find_all("h3") if "font-sans" not in _classes(h)), None)
    if title_el:
        item.title = _clean(title_el.get_text(" ").strip().strip('"“”').strip())
        if item.title:
            item.title = _clean(item.title.strip('"“”'))
        dbg["title"] = f"html:{title_el.name}"
    elif _clean(a.get_text(" ")):
        item.title = _clean(a.get_text(" "))
        dbg["title"] = "html:a"

    lead_el = card.select_one("p.text-gray-600")
    if lead_el:
        item.lead = _clean(lead_el.get_text(" "))
        dbg["lead"] = "html:p.text-gray-600"

    kicker, kicker_bg = _kicker(card) if card is block else (None, [])
    if kicker:
        meta["kicker"] = kicker
        dbg["kicker"] = "html:div.uppercase (antetítulo)"
    label_el = next((h for h in card.find_all("h3") if "font-sans" in _classes(h)), None)
    label = _clean(label_el.get_text(" ")) if label_el else None
    if label:
        meta["label"] = label

    # Autores: link /author/ no cartão (listas de Opinião/Crónica); senão "EDITORIAL DE <NOME>".
    for au in card.find_all("a", href=True):
        if (m := AUTHOR_PATH_RE.match(urlsplit(au["href"]).path)) and _clean(au.get_text(" ")):
            name = _clean(au.get_text(" "))
            if all(x.name != name for x in item.authors):
                author, agency = _author_from_name(name, url=normalize_url(au["href"]))
                item.authors.append(author)
                if agency and agency not in item.agencies:
                    item.agencies.append(agency)
            dbg["authors"] = "html:a[href^=/author/]"
    if not item.authors and (name := _author_from_label(kicker) or _author_from_label(label)):
        author, _ = _author_from_name(name)
        item.authors.append(author)
        dbg["authors"] = "html:antetítulo 'X DE <NOME>' (heurística)"
    if item.authors:
        item.byline_raw = ", ".join(x.name for x in item.authors)

    # Secção: cabeçalho do bloco (carrossel/lista) com /cat/<slug>; cartões grandes não mostram secção.
    if ctx["category"]:
        item.section = ctx["categories"].get(ctx["category"]) or ctx["header"]
        if ctx["header"] and ctx["header"] != item.section:
            item.subsection = ctx["header"]
        meta["category_slug"] = ctx["category"]
        dbg["section"] = "html:cabeçalho do bloco (h2 + a[href^=/cat/])"

    # Data: <time datetime> (bloco Cultura, hora de Lisboa sem fuso) ou a data do URL.
    t = card.find("time", attrs={"datetime": True})
    if t and (dt := to_utc_iso(t["datetime"])):
        item.published_at, item.published_at_precision = dt, "datetime"
        dbg["published_at"] = "html:time[datetime] (sem fuso -> Lisboa)"
    elif d := _url_date(url):
        item.published_at, item.published_at_precision = d, "date"
        dbg["published_at"] = "url:/AAAA/MM/DD/"

    # Tipo de peça: categoria do bloco > palavra no antetítulo/etiqueta > cor do antetítulo.
    if ctx["category"] in CATEGORY_PIECE:
        item.piece_type, item.piece_type_raw = CATEGORY_PIECE[ctx["category"]], f"cat:{ctx['category']}"
        dbg["piece_type"] = "html:categoria do bloco"
    elif pt := _piece_from_text(kicker) or _piece_from_text(label):
        item.piece_type, item.piece_type_raw = pt, f"kicker:{kicker or label}"
        dbg["piece_type"] = "html:palavra no antetítulo (heurística)"
    elif set(kicker_bg) & KICKER_OPINION_CLASSES:
        item.piece_type, item.piece_type_raw = "opiniao", f"kicker-bg:{','.join(kicker_bg)}"
        dbg["piece_type"] = "html:cor do antetítulo bg-blue-900 = coluna/opinião (heurística)"
    elif set(kicker_bg) & KICKER_NEWS_CLASSES:
        item.piece_type, item.piece_type_raw = "noticia", f"kicker-bg:{','.join(kicker_bg)}"
        dbg["piece_type"] = "html:cor do antetítulo bg-primary-dark = notícia (heurística)"
    elif ctx["category"]:
        item.piece_type_raw = f"cat:{ctx['category']}"

    img = _img_src(card.find("img"))
    if img:
        alt = _clean(card.find("img").get("alt"))
        meta["image"] = {"url": img, "alt": alt}
    if ctx["grid"] != (None, None):
        meta["grid_row"], meta["grid_col"] = ctx["grid"]

    # Âmbito.
    if ctx["category"] in CATEGORY_EXCLUDED:
        item.excluded_reason = CATEGORY_EXCLUDED[ctx["category"]]
    elif kicker and PROMO_KICKER_RE.search(kicker):
        item.excluded_reason = "promocao_institucional"
        dbg["excluded_reason"] = "html:antetítulo promocional (PROMO_KICKER_RE)"
    elif kicker and SPONSORED_RE.search(kicker):
        item.excluded_reason = "patrocinado"

    item.site_meta = meta
    item.extraction_debug = dbg
    return item


def _merge(cur: HomepageItem, new: HomepageItem) -> None:
    if new.zone and new.zone not in cur.zones:
        cur.zones.append(new.zone)
    for f in ("title", "lead", "section", "subsection", "piece_type", "piece_type_raw", "byline_raw"):
        if not getattr(cur, f) and getattr(new, f):
            setattr(cur, f, getattr(new, f))
            if f in new.extraction_debug:
                cur.extraction_debug[f] = new.extraction_debug[f]
    if not cur.authors and new.authors:
        cur.authors, cur.agencies = new.authors, new.agencies
        cur.extraction_debug["authors"] = new.extraction_debug.get("authors", "")
    if new.published_at_precision == "datetime" and cur.published_at_precision != "datetime":
        cur.published_at, cur.published_at_precision = new.published_at, new.published_at_precision
        cur.extraction_debug["published_at"] = new.extraction_debug.get("published_at", "")
    for k, v in new.site_meta.items():
        cur.site_meta.setdefault(k, v)
    if new.excluded_reason and not cur.excluded_reason:
        cur.excluded_reason = new.excluded_reason


def parse_homepage(html: str, base_url: str = BASE_URL, include_excluded: bool = False) -> list[HomepageItem]:
    """Peças da homepage, pela ordem do HTML (`rank` conta também os excluídos, para ser estável)."""
    soup = BeautifulSoup(html, "lxml")
    categories = _nav_categories(soup)
    main = soup.find("main") or soup.body or soup
    grid = main.select_one("div.layout") or main
    blocks = grid.find_all(recursive=False)

    # Separadores de zona por linha da grelha (aplicam-se aos cartões grandes abaixo deles).
    dividers = sorted((row, _slugify(title)) for b in blocks
                      if (title := _is_divider(b)) and (row := _grid_pos(b)[0]) is not None)

    items: dict[str, HomepageItem] = {}
    order: list[str] = []
    first_card = True
    for block in blocks:
        header, category = _block_header(block)
        row, col = _grid_pos(block)
        if header:
            zone = _slugify(header)
        elif block.find("h2") and block.find("h2").find("a", href=True):
            if first_card:
                zone = ZONE_FIRST
            else:
                zone = next((z for r, z in reversed(dividers) if row is not None and r <= row), ZONE_DEFAULT)
            first_card = False
        else:
            zone = ZONE_DEFAULT
        ctx = {"zone": zone, "category": category, "header": header, "categories": categories,
               "grid": (row, col)}
        seen_in_block: set[str] = set()
        for a in block.find_all("a", href=True):
            url = normalize_url(a["href"], base_url)
            if not url or not is_article_url(url) or url in seen_in_block:
                continue
            seen_in_block.add(url)
            new = _homepage_item(a, url, block, ctx)
            if url in items:
                _merge(items[url], new)
            else:
                new.rank = len(order)
                items[url] = new
                order.append(url)
    out = [items[u] for u in order]
    return out if include_excluded else [i for i in out if not i.excluded_reason]


# ------------------------------------------------------------------------------- sitemaps e feeds
# NÃO validados: o formato real dos sitemaps/RSS do Página UM não foi visto (429 no robots.txt).

def _xml_root(xml: str | bytes) -> ET.Element:
    data = xml.encode("utf-8") if isinstance(xml, str) else xml
    return ET.fromstring(data.lstrip())


def parse_sitemap_index(xml: str | bytes, post_types: tuple[str, ...] | None = None) -> list[str]:
    """URLs dos sitemaps filhos, pela ordem do índice. Com `post_types`, só os de artigos desses tipos
    (WordPress core `wp-sitemap-posts-<tipo>-N.xml`, Yoast `<tipo>-sitemapN.xml`)."""
    root = _xml_root(xml)
    urls = [_clean(e.text) for e in root.iter(f"{{{NS['sm']}}}loc") if _clean(e.text)]
    if post_types:
        pat = re.compile(r"(?:-posts-(?:%s)-\d+\.xml|/(?:%s)-sitemap\d*\.xml)$"
                         % ("|".join(map(re.escape, post_types)), "|".join(map(re.escape, post_types))))
        urls = [u for u in urls if pat.search(urlsplit(u).path)]
    return urls


def _scope_from_url(url: str) -> str | None:
    return None if is_article_url(url) else "nao_artigo"


def parse_sitemap(xml: str | bytes, base_url: str = BASE_URL, include_excluded: bool = False) -> list[HomepageItem]:
    """urlset (normal, news ou image): `loc`, `lastmod`, `news:*`, `image:loc`."""
    root = _xml_root(xml)
    out, seen = [], set()
    for el in root.findall("sm:url", NS):
        url = normalize_url(_clean(el.findtext("sm:loc", namespaces=NS)), base_url)
        if not url or url in seen:
            continue
        seen.add(url)
        dbg = {"url": "sitemap:loc"}
        meta: dict = {}
        item = HomepageItem(url=url)
        if lastmod := _clean(el.findtext("sm:lastmod", namespaces=NS)):
            meta["lastmod"] = to_utc_iso(lastmod) or lastmod
        news = el.find("news:news", NS)
        if news is not None:
            if pub := to_utc_iso(_clean(news.findtext("news:publication_date", namespaces=NS))):
                item.published_at, item.published_at_precision = pub, "datetime"
                dbg["published_at"] = "sitemap:news:publication_date"
            if t := _clean(news.findtext("news:title", namespaces=NS)):
                item.title = t
                dbg["title"] = "sitemap:news:title"
            if kw := _clean(news.findtext("news:keywords", namespaces=NS)):
                meta["keywords"] = _dedupe(kw.split(","))
        if not item.published_at and (d := _url_date(url)):
            item.published_at, item.published_at_precision = d, "date"
            dbg["published_at"] = "url:/AAAA/MM/DD/"
        if (img := _clean(el.findtext("image:image/image:loc", namespaces=NS))):
            meta["image"] = {"url": img}
        item.excluded_reason = _scope_from_url(url)
        item.site_meta, item.extraction_debug = meta, dbg
        out.append(item)
    return out if include_excluded else [i for i in out if not i.excluded_reason]


def parse_feed(xml: str | bytes, base_url: str = BASE_URL, include_excluded: bool = False) -> list[HomepageItem]:
    """RSS 2.0 do WordPress (`/feed/`): link, title, description, dc:creator, category, pubDate, guid (?p=<ID>)."""
    root = _xml_root(xml)
    out, seen = [], set()
    for el in root.iter("item"):
        url = normalize_url(_clean(el.findtext("link")), base_url)
        if not url or url in seen:
            continue
        seen.add(url)
        dbg = {"url": "rss:link"}
        meta: dict = {}
        item = HomepageItem(url=url, title=_clean(el.findtext("title")))
        if item.title:
            dbg["title"] = "rss:title"
        if desc := _clean(BeautifulSoup(el.findtext("description") or "", "lxml").get_text(" ")):
            item.lead = re.sub(r"\s*(?:\[(?:…|\.\.\.|&hellip;)\]|The post .* appeared first on .*)$", "", desc) or None
            dbg["lead"] = "rss:description"
        guid = _clean(el.findtext("guid")) or ""
        if m := re.search(r"[?&]p=(\d+)", guid):
            item.site_article_id = m.group(1)
            dbg["site_article_id"] = "rss:guid ?p=<ID> (ID do post WordPress)"
        if pub := to_utc_iso(_clean(el.findtext("pubDate"))):
            item.published_at, item.published_at_precision = pub, "datetime"
            dbg["published_at"] = "rss:pubDate"
        creators = [_clean(c.text) for c in el.findall("dc:creator", NS) if _clean(c.text)]
        if creators:
            item.byline_raw = ", ".join(creators)
            for raw in creators:
                for name in _split_names(raw):
                    author, agency = _author_from_name(name)
                    item.authors.append(author)
                    if agency and agency not in item.agencies:
                        item.agencies.append(agency)
            dbg["authors"] = "rss:dc:creator"
        cats = _dedupe(c.text for c in el.findall("category"))
        if cats:
            item.section = cats[0]
            meta["categories"] = cats
            dbg["section"] = "rss:category[0] (sem hierarquia)"
            slugs = {_slugify(c) for c in cats}
            for c in cats:
                if (pt := CATEGORY_PIECE.get((_slugify(c) or "").replace("-", ""))):
                    item.piece_type, item.piece_type_raw = pt, f"cat:{c}"
                    break
            excl = next((CATEGORY_EXCLUDED[s.replace("-", "")] for s in slugs
                         if s and s.replace("-", "") in CATEGORY_EXCLUDED), None)
            if excl or any("podcast" in (s or "") for s in slugs):
                item.excluded_reason = excl or "podcast"
        if not item.excluded_reason:
            item.excluded_reason = _scope_from_url(url)
        enc = el.find("enclosure")
        if enc is not None and (enc.get("type") or "").startswith("audio/") and not item.excluded_reason:
            item.excluded_reason = "podcast"
        if (mc := el.find("media:content", NS)) is not None and mc.get("url"):
            meta["image"] = {"url": mc.get("url"), "credit_raw": _clean(el.findtext("media:content/media:credit",
                                                                                    namespaces=NS))}
        item.site_meta, item.extraction_debug = meta, dbg
        out.append(item)
    return out if include_excluded else [i for i in out if not i.excluded_reason]


# ------------------------------------------------------------------------------------------- artigo
# Validado com 1 amostra real (coluna); ver docs/sites/paginaum.md.

def _jsonld(soup: BeautifulSoup) -> list[dict]:
    items = []
    for s in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(s.string or s.get_text() or "")
        except json.JSONDecodeError:
            continue
        for d in data if isinstance(data, list) else [data]:
            if isinstance(d, dict):
                items.extend(x for x in (d["@graph"] if isinstance(d.get("@graph"), list) else [d])
                             if isinstance(x, dict))
    return items


def _ld_types(d: dict) -> set[str]:
    t = d.get("@type")
    return set(t) if isinstance(t, list) else {t} if t else set()


def _article_ld(soup: BeautifulSoup) -> tuple[dict, list[dict]]:
    items = _jsonld(soup)
    art = next((d for d in items if _ld_types(d) & ARTICLE_LD_TYPES), {})
    return art, items


def _meta(soup: BeautifulSoup, key: str) -> str | None:
    el = soup.find("meta", attrs={"property": key}) or soup.find("meta", attrs={"name": key})
    return _clean(el.get("content")) if el else None


def _metas(soup: BeautifulSoup, key: str) -> list[str]:
    return [c for el in soup.find_all("meta", attrs={"property": key}) if (c := _clean(el.get("content")))]


def _rsc_text(html: str) -> str:
    """Concatena as strings do RSC payload do Next.js."""
    out = []
    for c in re.findall(r'self\.__next_f\.push\(\[1,\s*("(?:[^"\\]|\\.)*")\]\)', html, re.S):
        try:
            out.append(json.loads(c))
        except json.JSONDecodeError:
            continue
    return "".join(out)


def _rsc_html_fragments(rsc: str) -> list[str]:
    """HTML passado por `dangerouslySetInnerHTML` (conteúdo WordPress) no RSC, do maior para o menor."""
    dec = json.JSONDecoder()
    frags = []
    for m in re.finditer(r'"__html":', rsc):
        try:
            val, _ = dec.raw_decode(rsc, m.end())
        except json.JSONDecodeError:
            continue
        if isinstance(val, str) and "<p" in val:
            frags.append(val)
    # Chunks de texto `<id>:T<hex>,<texto>` (strings longas referenciadas como "$<id>").
    for m in re.finditer(r"(?:^|\n)[0-9a-f]+:T([0-9a-f]+),", rsc):
        text = rsc[m.end():].encode("utf-8")[: int(m.group(1), 16)].decode("utf-8", errors="ignore")
        if "<p" in text:
            frags.append(text)
    return sorted(frags, key=len, reverse=True)


def _block_text(el: Tag) -> str | None:
    return _clean(re.sub(r"\s+([,.;:!?])", r"\1", el.get_text(" ")))


def _is_noise(el: Tag, root: Tag) -> bool:
    for p in [el, *el.parents]:
        if p is root or p is None:
            break
        if p.name in NOISE_TAGS:
            return True
        cls = " ".join(_classes(p)) + " " + (p.get("id") or "")
        if NOISE_CLASS_RE.search(cls):
            return True
    return False


def _is_promo_para(el: Tag, text: str) -> bool:
    if PROMO_TEXT_RE.search(_fold(text)):
        return True
    if len(text) <= PROMO_PARA_MAX_LEN:
        for a in el.find_all("a", href=True):
            href = _abs_url(a["href"]) or ""
            if any(_host(href).endswith(h) for h in PROMO_LINK_HOSTS) or \
                    (_host(href) == HOST and urlsplit(href).path.rstrip("/") in PROMO_LINK_PATHS):
                return True
    return False


def _platform(url: str) -> str | None:
    host = _host(url)
    return next((p for h, p in EMBED_HOST_PLATFORMS.items() if host == h or host.endswith("." + h)), None)


def _iframe_url(src: str) -> str:
    url = urljoin("https:", src.strip())
    parts, host = urlsplit(url), _host(url)
    if host in ("youtube.com", "youtube-nocookie.com") and (m := re.match(r"/embed/([\w-]{6,})", parts.path)):
        return f"https://www.youtube.com/watch?v={m.group(1)}"
    if host == "player.vimeo.com" and (m := re.match(r"/video/(\d+)", parts.path)):
        return f"https://vimeo.com/{m.group(1)}"
    if host == "facebook.com" and parts.path.startswith("/plugins/"):
        href = parse_qs(parts.query).get("href", [None])[0]
        return unquote(href) if href else url
    if host == "open.spotify.com" and parts.path.startswith("/embed/"):
        return urlunsplit(("https", "open.spotify.com", parts.path.removeprefix("/embed"), "", ""))
    return url


def _embed_from(el: Tag) -> tuple[Embed, str] | None:
    cls = _classes(el)
    if el.name == "blockquote" and (kind := next((c for c in cls if c in EMBED_BLOCKQUOTE_PLATFORMS), None)):
        platform = EMBED_BLOCKQUOTE_PLATFORMS[kind]
        hrefs = [a["href"] for a in el.find_all("a", href=True)]
        if platform == "x":
            url = next((h for h in reversed(hrefs) if TWEET_STATUS_RE.match(h)), None)
            if url:
                url = TWEET_STATUS_RE.match(url).group(0)
        elif platform == "instagram":
            url = el.get("data-instgrm-permalink") or next((h for h in hrefs if "instagram.com/" in h), None)
        else:
            url = el.get("cite") or (hrefs[0] if hrefs else None)
        if not url:
            return None
        text = _clean(" ".join(p.get_text(" ") for p in el.find_all("p"))) or None
        return Embed(url=_strip_tracking(url.split("#")[0]), platform=platform, text=text), f"html:blockquote.{kind}"
    if el.name == "figure" and any(c.startswith("wp-block-embed") for c in cls):
        # Gutenberg: o oEmbed pode vir por resolver (URL em texto dentro de .wp-block-embed__wrapper).
        iframe = el.find("iframe")
        if iframe is not None:
            return _embed_from(iframe)
        bq = el.find("blockquote")
        if bq is not None and (r := _embed_from(bq)):
            return r
        wrapper = el.select_one(".wp-block-embed__wrapper") or el
        url = _clean(wrapper.get_text(" "))
        if url and re.match(r"^https?://\S+$", url):
            return Embed(url=_strip_tracking(url), platform=_platform(url)), "html:figure.wp-block-embed (URL)"
        return None
    if el.name == "iframe":
        src = el.get("src") or el.get("data-src")
        if not src or src.startswith(("about:", "javascript:")):
            return None
        host = _host(urljoin("https:", src))
        if host == HOST or any(host == h or host.endswith("." + h) for h in EMBED_IFRAME_IGNORE_HOSTS):
            return None
        url = _iframe_url(src)
        return Embed(url=url, platform=_platform(url), text=_clean(el.get("title"))), "html:iframe[src]"
    return None


def _links(el: Tag) -> list[Link]:
    out = []
    for a in el.find_all("a", href=True):
        url = _abs_url(a["href"])
        if not url or AUTHOR_PATH_RE.match(urlsplit(url).path):
            continue
        out.append(Link(text=_clean(a.get_text(" ")) or "", url=_strip_tracking(url)))
    return out


KIND = {"p": "p", "h1": "h2", "h2": "h2", "h3": "h3", "h4": "h3", "h5": "h3", "h6": "h3", "blockquote": "quote",
        "li": "li"}


def _blocks(root: Tag) -> tuple[list[Block], list[Embed], list[str]]:
    """Blocos, embeds e notas de debug do corpo, por ordem do documento."""
    blocks: list[Block] = []
    embeds: list[Embed] = []
    notes: list[str] = []
    taken: set[int] = set()
    for el in root.find_all(["p", "h1", "h2", "h3", "h4", "h5", "h6", "blockquote", "li", "iframe", "figure"]):
        if any(id(p) in taken for p in el.parents):
            continue
        emb = _embed_from(el) if el.name in ("blockquote", "iframe", "figure") else None
        if emb:
            embed, src = emb
            embed.block_index = len(blocks)
            embeds.append(embed)
            notes.append(src)
            taken.add(id(el))
            continue
        if el.name in ("iframe", "figure") or _is_noise(el, root):
            continue
        if el.name == "li" and el.find(["p", "li"]):
            continue   # os <p>/<li> de dentro entram por si
        text = _block_text(el)
        if not text:
            continue
        if _is_promo_para(el, text):
            notes.append(f"promo removida: {text[:60]}")
            continue
        blocks.append(Block(kind=KIND[el.name], text=text, links=_links(el)))
        taken.add(id(el))
    return blocks, embeds, notes


def _words(blocks: list[Block]) -> int:
    return sum(len(b.text.split()) for b in blocks)


def _body_root(soup: BeautifulSoup) -> tuple[Tag | None, str]:
    for sel in BODY_SELECTORS:
        for el in soup.select(sel):
            if sum(len((_block_text(p) or "").split()) for p in el.find_all("p")) >= BODY_MIN_WORDS:
                return el, f"html:{sel}"
    # Heurística: o contentor com mais texto em <p> filhos directos (fora de header/nav/footer/aside).
    best, best_words = None, 0
    for el in soup.find_all(["div", "section", "article"]):
        if el.find_parent(["header", "nav", "footer", "aside"]):
            continue
        w = sum(len((_block_text(p) or "").split()) for p in el.find_all("p", recursive=False))
        if w > best_words:
            best, best_words = el, w
    if best is not None and best_words >= BODY_MIN_WORDS:
        return best, "html:contentor com mais <p> (heurística)"
    return None, ""


def _ld_names(value) -> list[tuple[str, str | None]]:
    out = []
    for v in value if isinstance(value, list) else [value] if value else []:
        if isinstance(v, dict) and _clean(v.get("name")):
            out.append((_clean(v["name"]), v.get("url")))
        elif isinstance(v, str) and _clean(v):
            out.append((_clean(v), None))
    return out


def parse_credit(raw: str | None) -> tuple[list[str], str | None, str | None]:
    """Legenda -> (fotógrafos, agência, crédito em bruto). Formatos: 'Foto: Nome', 'Foto: Nome/Lusa',
    'Foto: D.R.', 'Imagem: Unsplash'. Sem marca 'Foto:' não se adivinha."""
    if not raw:
        return [], None, None
    m = CREDIT_RE.search(raw)
    if not m:
        return [], None, None
    credit = _clean(m["credit"]).rstrip(".") if _clean(m["credit"]) else None
    if not credit:
        return [], None, None
    photographers, agency = [], None
    for part in [p.strip() for p in re.split(r"\s*/\s*|\s+via\s+|\s*\|\s*", credit) if p.strip()]:
        key = _fold(part)
        if key in PHOTO_AGENCIES:
            agency = agency or PHOTO_AGENCIES[key]
        elif key in NO_PHOTOGRAPHER or ARCHIVE_RE.search(part):
            continue
        else:
            photographers.append(_title_name(part))
    return photographers, agency, credit


def _caption_without_credit(caption: str | None) -> str | None:
    if not caption:
        return None
    m = CREDIT_RE.search(caption)
    return _clean(caption[: m.start()].rstrip(" -—–|(")) if m else caption


def _images(soup: BeautifulSoup, ld: dict, body_root: Tag | None, dbg: dict) -> list[Image]:
    images: list[Image] = []
    seen: set[str] = set()
    scope = soup.find("article") or soup.find("main") or soup
    for fig in scope.find_all("figure"):
        if any(c.startswith("wp-block-embed") for c in _classes(fig)) or fig.find_parent(["aside", "footer", "nav"]):
            continue
        url = _img_src(fig.find("img"))
        if not url or url in seen:
            continue
        seen.add(url)
        cap_el = fig.find("figcaption")
        raw = _clean(cap_el.get_text(" ")) if cap_el else None
        photographers, agency, credit = parse_credit(raw)
        images.append(Image(url=url, caption=_caption_without_credit(raw), photographers=photographers,
                            credit_raw=credit, agency=agency, is_archive=bool(credit and ARCHIVE_RE.search(credit))))
    # Imagem principal: JSON-LD image / og:image (e marca a figura correspondente).
    main_url = None
    ld_img = ld.get("image")
    if isinstance(ld_img, list) and ld_img:
        ld_img = ld_img[0]
    if isinstance(ld_img, dict):
        main_url = ld_img.get("url") or ld_img.get("contentUrl")
    elif isinstance(ld_img, str):
        main_url = ld_img
    main_src = "jsonld:image"
    if not main_url:
        main_url, main_src = _meta(soup, "og:image"), "meta:og:image"
    main_url = unwrap_image_url(main_url) if main_url else None
    if main_url:
        hit = next((i for i in images if i.url == main_url), None)
        if hit:
            hit.is_main = True
        else:
            cap = ld_img.get("caption") if isinstance(ld_img, dict) else None
            photographers, agency, credit = parse_credit(_clean(cap))
            images.insert(0, Image(url=main_url, caption=_caption_without_credit(_clean(cap)),
                                   photographers=photographers, credit_raw=credit, agency=agency, is_main=True))
        dbg["images"] = f"{main_src} (principal) + html:figure/figcaption"
    elif images:
        images[0].is_main = True
        dbg["images"] = "html:figure/figcaption (1.ª = principal, heurística)"
    return images


def _canonical(soup: BeautifulSoup) -> str | None:
    el = soup.find("link", rel="canonical")
    return (el.get("href") if el else None) or _meta(soup, "og:url")


def parse_article(html: str, url: str | None = None) -> Article:
    soup = BeautifulSoup(html, "lxml")
    ld, ld_items = _article_ld(soup)
    dbg: dict[str, str] = {"aviso": "parser de artigo validado só com 1 amostra real (coluna); notícia, editorial e premium por validar"}
    meta: dict = {}
    art = Article(url=url)

    # URL e ID.
    canonical = _canonical(soup)
    art.canonical_url = normalize_url(canonical) or canonical or (normalize_url(url) if url else None)
    if art.canonical_url:
        dbg["canonical_url"] = "html:link[rel=canonical]" if canonical else "url"
    if url and (nu := normalize_url(url)) and nu != art.canonical_url:
        art.aliases.append(nu)
    shortlink = soup.find("link", rel="shortlink")
    wp_id = None
    if shortlink and (m := re.search(r"[?&]p=(\d+)", shortlink.get("href") or "")):
        wp_id, dbg["site_article_id"] = m.group(1), "html:link[rel=shortlink] ?p=<ID>"
    elif (m := re.search(r"\bpostid-(\d+)\b", " ".join(_classes(soup.body)) if soup.body else "")):
        wp_id, dbg["site_article_id"] = m.group(1), "html:body.postid-<ID>"
    elif isinstance(ld.get("identifier"), (str, int)) and re.fullmatch(r"\d+", str(ld["identifier"])):
        wp_id, dbg["site_article_id"] = str(ld["identifier"]), "jsonld:identifier"
    art.site_article_id = wp_id

    # Título e lead.
    if t := _clean(ld.get("headline")):
        art.title, dbg["title"] = t, "jsonld:headline"
    elif t := _meta(soup, "og:title"):
        art.title, dbg["title"] = re.sub(r"\s*[|–-]\s*P[áa]gina UM\s*$", "", t, flags=re.I), "meta:og:title"
    elif (h1 := soup.find("h1")) and _clean(h1.get_text(" ")):
        art.title, dbg["title"] = _clean(h1.get_text(" ")), "html:h1"
    if d := _clean(ld.get("description")):
        art.lead, dbg["lead"] = d, "jsonld:description"
    elif d := _meta(soup, "og:description") or _meta(soup, "description"):
        art.lead, dbg["lead"] = d, "meta:og:description"
    if art.lead and _fold(art.lead).startswith("o jornalismo independente"):
        art.lead = None   # descrição genérica do site (a homepage usa-a), não é lead
        dbg["lead"] = "descartado: descrição genérica do site"
    head = soup.find("article") or soup.find("main") or soup
    kicker_el = head.select_one("div.uppercase")
    if kicker_el and _clean(kicker_el.get_text(" ")):
        meta["kicker"] = _clean(kicker_el.get_text(" "))

    # Datas.
    pub = to_utc_iso(_clean(ld.get("datePublished"))) or to_utc_iso(_meta(soup, "article:published_time"))
    if pub:
        art.published_at, art.published_at_precision = pub, "datetime"
        dbg["published_at"] = "jsonld:datePublished" if ld.get("datePublished") else "meta:article:published_time"
    elif (t := head.find("time", attrs={"datetime": True})) and (pub := to_utc_iso(t["datetime"])):
        art.published_at, art.published_at_precision = pub, "datetime"
        dbg["published_at"] = "html:time[datetime] (sem fuso -> Lisboa)"
    elif d := _url_date(art.canonical_url or url):
        art.published_at, art.published_at_precision = d, "date"
        dbg["published_at"] = "url:/AAAA/MM/DD/"
    mod = to_utc_iso(_clean(ld.get("dateModified"))) or to_utc_iso(_meta(soup, "article:modified_time"))
    if mod and mod != art.published_at:
        if art.published_at_precision == "datetime" and mod < art.published_at:
            meta["modified_before_publish"] = mod
            dbg["updated_at"] = "dateModified anterior a datePublished (peça agendada?) -> None"
        else:
            art.updated_at = mod
            dbg["updated_at"] = "jsonld:dateModified" if ld.get("dateModified") else "meta:article:modified_time"

    # Autores: JSON-LD > links /author/ no cabeçalho > meta author.
    names = _ld_names(ld.get("author"))
    src = "jsonld:author"
    if not names:
        body_tmp, _ = _body_root(soup)
        for a in head.find_all("a", href=True):
            if body_tmp is not None and body_tmp in a.parents:
                continue
            if AUTHOR_PATH_RE.match(urlsplit(a["href"]).path) and (n := _clean(a.get_text(" "))):
                if n not in [x for x, _ in names]:
                    names.append((n, normalize_url(a["href"])))
        src = "html:a[href^=/author/]"
    if not names and (m := _meta(soup, "author")):
        names, src = [(n, None) for n in _split_names(m)], "meta:author"
    for name, aurl in names:
        author, agency = _author_from_name(name, url=normalize_url(aurl) if aurl else None)
        if COLLECTIVE_RE.match(name):
            meta["collective_byline"] = True
        art.authors.append(author)
        if agency and agency not in art.agencies:
            art.agencies.append(agency)
    if names:
        art.byline_raw = ", ".join(n for n, _ in names)
        dbg["authors"] = src

    # Secção e tags.
    section = ld.get("articleSection")
    section = section[0] if isinstance(section, list) and section else section
    cat_link = next((a for a in head.find_all("a", href=True) if CATEGORY_PATH_RE.match(urlsplit(a["href"]).path)),
                    None)
    cat_slug = CATEGORY_PATH_RE.match(urlsplit(cat_link["href"]).path)["slug"] if cat_link else None
    if _clean(section):
        art.section, dbg["section"] = _clean(section), "jsonld:articleSection"
    elif s := _meta(soup, "article:section"):
        art.section, dbg["section"] = s, "meta:article:section"
    elif cat_link is not None and _clean(cat_link.get_text(" ")):
        art.section, dbg["section"] = _clean(cat_link.get_text(" ")), "html:a[href^=/cat/]"
    if cat_slug:
        meta["category_slug"] = cat_slug
    kw = ld.get("keywords")
    tags = kw.split(",") if isinstance(kw, str) else list(kw or [])
    tags += _metas(soup, "article:tag")
    tags += [a.get_text(" ") for a in head.select("a[href*='/tag/']")]
    art.tags = _dedupe(tags)
    if art.tags:
        dbg["tags"] = "jsonld:keywords + meta:article:tag + html:a[href*=/tag/]"

    # Corpo: HTML > JSON-LD articleBody > RSC (__html).
    root, root_src = _body_root(soup)
    blocks, embeds, notes = _blocks(root) if root is not None else ([], [], [])
    body_source = "html" if blocks else None
    article_body = _clean(ld.get("articleBody"))
    if article_body and _words(blocks) * BODY_TRUNCATED_RATIO < len(article_body.split()):
        paras = [p for p in re.split(r"\n{2,}|\r\n\r\n", ld["articleBody"]) if _clean(p)]
        blocks = [Block(kind="p", text=_clean(p)) for p in paras]
        body_source = "jsonld"
        notes.append("HTML truncado ou ausente: corpo do JSON-LD articleBody (sem links inline)")
    if not blocks:
        for frag in _rsc_html_fragments(_rsc_text(html)):
            frag_root = BeautifulSoup(frag, "lxml").body
            b, e, n = _blocks(frag_root) if frag_root else ([], [], [])
            if _words(b) >= BODY_MIN_WORDS:
                blocks, embeds, body_source = b, e, "rsc"
                notes += ["corpo do RSC payload (__html / chunk T)"] + n
                break
    art.body, art.embeds, art.body_source = blocks, embeds, body_source
    art.word_count = _words(blocks) if blocks else 0
    if body_source:
        dbg["body"] = (root_src if body_source == "html" else body_source) + (f" · {'; '.join(notes)}" if notes else "")

    # Agência no fim do texto ("(Lusa)").
    if blocks and (m := AGENCY_TAIL_RE.search(blocks[-1].text)) and AGENCIES.get(m.group(1).lower()) not in art.agencies:
        art.agencies.append(AGENCIES[m.group(1).lower()])
        dbg["agencies"] = "html:fim do último parágrafo"

    # Imagens.
    art.images = _images(soup, ld, root, dbg)

    # Tipo de peça: JSON-LD @type específico > categoria > antetítulo > secção.
    types = _ld_types(ld)
    ld_piece = next((LD_TYPE_PIECE[t] for t in types if t in LD_TYPE_PIECE), None)
    sec_slug = (_slugify(art.section) or "").replace("-", "")
    if ld_piece:
        art.piece_type, art.piece_type_raw, dbg["piece_type"] = ld_piece, f"jsonld:{'/'.join(sorted(types))}", "jsonld:@type"
    elif cat_slug in CATEGORY_PIECE or sec_slug in CATEGORY_PIECE:
        key = cat_slug if cat_slug in CATEGORY_PIECE else sec_slug
        art.piece_type, art.piece_type_raw, dbg["piece_type"] = CATEGORY_PIECE[key], f"cat:{key}", "categoria/secção"
    elif pt := _piece_from_text(meta.get("kicker")):
        art.piece_type, art.piece_type_raw = pt, f"kicker:{meta['kicker']}"
        dbg["piece_type"] = "palavra no antetítulo (heurística)"
    elif blocks and _columnist_bio(blocks[-1].text, art.authors):
        # Colunas: a página do artigo não tem categoria nem cor de antetítulo fiável (a homepage usa bg-blue-900,
        # o artigo bg-primary-dark), mas acaba com a nota biográfica do colunista ("Luís Gomes é gestor (…)").
        art.piece_type, art.piece_type_raw = "opiniao", "bio-final"
        dbg["piece_type"] = "html:último parágrafo = nota biográfica do autor ('<autor> é …') → coluna (heurística)"
    elif blocks:
        art.piece_type, art.piece_type_raw = "noticia", f"section:{art.section}" if art.section else None
        dbg["piece_type"] = "por omissão: notícia (sem marca de tipo)"

    # Acesso e completude.
    paywall_marker = bool(
        ld.get("isAccessibleForFree") in (False, "False", "false")
        or soup.find(class_=PAYWALL_CLASS_RE) or (root is not None and PAYWALL_TEXT_RE.search(root.get_text(" ")))
        or PAYWALL_TEXT_RE.search(head.get_text(" ")[:5000]))
    art.access = ACCESS_PREMIUM if paywall_marker else ACCESS_FREE
    dbg["access"] = "premium: isAccessibleForFree=false / classe paywall / texto 'exclusivo assinantes'" \
        if paywall_marker else "free: sem marca de paywall (o Página UM parece ser de acesso livre; por validar)"
    if article_body and body_source == "html":
        cover = _words(blocks) / max(1, len(article_body.split()))
        art.body_complete = cover >= BODY_COMPLETE_MIN_COVER
        meta["jsonld_cover"] = round(cover, 3)
    elif art.access == ACCESS_PREMIUM:
        art.body_complete = body_source == "jsonld"   # sem articleBody não se prova o texto integral
    else:
        art.body_complete = bool(blocks)

    # Âmbito.
    sponsored_txt = " ".join(filter(None, [meta.get("kicker"), art.section, *art.tags]))
    if art.access == ACCESS_PREMIUM and not art.body_complete:
        art.out_of_scope = "premium_sem_texto_integral"
        art.body, art.embeds, art.word_count = [], [], 0
        dbg["out_of_scope"] = "premium sem texto integral no source: corpo parcial descartado"
    elif types & LIVEBLOG_TYPES:
        art.out_of_scope = "live_blog"
    elif (cat_slug in CATEGORY_EXCLUDED) or (sec_slug in CATEGORY_EXCLUDED) or "podcast" in sec_slug:
        art.out_of_scope = CATEGORY_EXCLUDED.get(cat_slug) or CATEGORY_EXCLUDED.get(sec_slug) or "podcast"
    elif SPONSORED_RE.search(sponsored_txt):
        art.out_of_scope = "patrocinado"
    elif art.word_count < VIDEO_MAX_WORDS and any(e.platform in VIDEO_PLATFORMS for e in art.embeds):
        art.out_of_scope = "video"
        dbg["out_of_scope"] = f"vídeo puro: < {VIDEO_MAX_WORDS} palavras e embed de vídeo"
    if not art.out_of_scope and art.access == ACCESS_PREMIUM:
        dbg["out_of_scope"] = "premium mas com texto integral no source"

    if ld.get("wordCount"):
        meta["jsonld_word_count"] = ld.get("wordCount")
    art.site_meta, art.extraction_debug = meta, dbg
    return art


# --------------------------------------------------------------------------------------------- runner

def _main(argv: list[str]) -> int:
    if len(argv) < 2:
        print(__doc__.split("Uso:")[1], file=sys.stderr)
        return 2
    home_path, art_path = Path(argv[0]), Path(argv[1])
    out_dir = Path(__file__).resolve().parents[2] / "sites" / "out"
    out_dir.mkdir(parents=True, exist_ok=True)

    def dump(name: str, data) -> None:
        (out_dir / f"{SITE}_{name}.json").write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    home = home_path.read_text(encoding="utf-8")
    all_items = parse_homepage(home, include_excluded=True)
    items = [i for i in all_items if not i.excluded_reason]
    excluded = [i for i in all_items if i.excluded_reason]
    dump("homepage", [i.to_dict() for i in items])
    dump("homepage_excluded", [i.to_dict() for i in excluded])
    print(f"Homepage: {len(items)} no âmbito ({len(excluded)} excluídos: "
          f"{dict(Counter(i.excluded_reason for i in excluded))})")
    print(f"  zonas: {dict(Counter(i.zone for i in items))}")
    print(f"  tipos: {dict(Counter(i.piece_type for i in items))}")
    print(f"  com autor: {sum(1 for i in items if i.authors)} · com secção: {sum(1 for i in items if i.section)} · "
          f"com lead: {sum(1 for i in items if i.lead)}")
    for i in items[:8]:
        print(f"  #{i.rank:<3} {i.zone[:14]:<14} {i.piece_type or '-':<10} {i.published_at:<25} {i.title[:70]}")

    article = parse_article(art_path.read_text(encoding="utf-8"))
    dump("article", article.to_dict())
    print("\nArtigo (parser validado só com 1 amostra real):")
    print(f"  título:      {article.title}")
    print(f"  id:          {article.site_article_id} · canónico: {article.canonical_url}")
    print(f"  autores:     {', '.join(a.name for a in article.authors) or '-'} · agências: {article.agencies}")
    print(f"  publicado:   {article.published_at} · actualizado: {article.updated_at}")
    print(f"  secção:      {article.section} · tipo: {article.piece_type} ({article.piece_type_raw}) · "
          f"acesso: {article.access}")
    print(f"  corpo:       {len(article.body)} blocos, {article.word_count} palavras, "
          f"completo={article.body_complete}, fonte={article.body_source}, embeds={len(article.embeds)}")
    print(f"  imagens:     {[(i.photographers, i.agency, i.is_main) for i in article.images]}")
    print(f"  fora de âmbito: {article.out_of_scope}")

    for p in map(Path, argv[2:]):
        raw = p.read_bytes()
        head = raw[:3000]
        if b"<sitemapindex" in head:
            print(f"\nÍndice {p.name}: {len(parse_sitemap_index(raw))} sitemaps")
            continue
        fn = parse_feed if (b"<rss" in head or b"<feed" in head) else parse_sitemap
        got = fn(raw, include_excluded=True)
        kept = [i for i in got if not i.excluded_reason]
        dump(p.stem.removeprefix(SITE + "_"), [i.to_dict() for i in got])
        print(f"\n{fn.__name__} {p.name}: {len(kept)} no âmbito, {len(got) - len(kept)} excluídos")
    print(f"\nEscrito em {out_dir}/{SITE}_*.json")
    return 0


if __name__ == "__main__":
    sys.exit(_main(sys.argv[1:]))
