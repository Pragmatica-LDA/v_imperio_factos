"""Parser do Expresso (expresso.pt) — contrato v2.2 (parsers/base.py).

O site corre na plataforma "GS" da Impresa (SSR em React). Cada página traz, num
`<script id="gs-init-info">`, o objecto `window.__INITIAL_DATA__` (árvore de componentes) com os
conteúdos em JSON:
- homepage: listas `FeaturedList` (`data[].code` = "expresso/ece_frontpage/<zona>") com os teasers
  (`code`, `uuid`, `link`, `title`/`headlineTitle`, `lead`, `authors[]`, `mainCategory`, `publishedDate`,
  `articleType`, `exclusive`, `sponsored`…);
- artigo: componente `Article` com `data.content`, que traz o **corpo completo** em `contents[]`
  (elementos `HTML`, `PICTURE`, `LINK`…), mesmo nos artigos exclusivos em que o HTML só desenha o 1.º
  elemento e depois o bloqueio (`.g-premium-blocker`).

O JS não é JSON estrito (tem `undefined`); `_initial_data()` converte-o antes do `json.loads`.
Ordem de preferência: JSON-LD/meta > `__INITIAL_DATA__` > HTML. Ver docs/sites/expresso.md.

Os agentes Claude não fazem pedidos ao expresso.pt (o robots.txt bloqueia-os): as amostras são do utilizador.

Runner: python3 -m parsers.expresso <homepage.html> <artigo.html> [sitemap_ou_feed.xml ...] [--out out_dir]
"""

from __future__ import annotations

import json
import re
import sys
import unicodedata
from collections import Counter
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urljoin, urlsplit, urlunsplit

from bs4 import BeautifulSoup, Tag
from lxml import etree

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

SITE = "expresso"
BASE_URL = "https://expresso.pt"

# --- Configuração (nada hardcoded na lógica) -------------------------------------------

HOSTS = {"expresso.pt", "www.expresso.pt"}
CANONICAL_HOST = "expresso.pt"

# /<categoria>[/<sub>…]/<AAAA-MM-DD>-<slug>-<hash 8 hex>  (ex.: /espanha/2026-12-03-…-1d0047ff)
# O hash identifica o friendlyURI; a mesma peça aparece com prefixos de categoria diferentes
# (ex.: /sociedade/… e /espanha/…), por isso o ID é só o hash.
ARTICLE_PATH_RE = re.compile(
    r"^/(?P<category>(?:[^/?#]+/)*?[^/?#]+)/(?P<date>\d{4}-\d{2}-\d{2})-(?P<slug>[^/?#]+)-(?P<id>[0-9a-f]{8})/?$"
)
# Prefixos de path que não são peças (mesmo que o path tenha data + hash, ex.: páginas de autor)
NON_ARTICLE_PREFIXES = {"autores", "subscrever", "codigo", "sobre", "informacao", "procura", "pesquisa",
                        "api", "sites", "sandbox", "recursos", "resources", "promo"}

# Âmbito. Cada regra tem um motivo (vai para excluded_reason / out_of_scope).
# 1.º segmento (ou qualquer segmento, em OUT_OF_SCOPE_ANY_SEGMENT) do path:
OUT_OF_SCOPE_PATH_PREFIXES = {
    "publicidade": "patrocinado",            # articleType "publicidade", classe "sponsored"
    "conteudo-patrocinado": "patrocinado",
    "iniciativaseprodutos": "parceria",      # projectos Expresso com patrocinador (sem anúncios: adsConfig.disableAds)
    "podcasts": "podcast",
    "podcast": "podcast",
    "curtas": "video",                       # vídeos curtos (todos AT-video na amostra)
    "video": "video",
    "videos": "video",
    "newsletters": "newsletter",
    "blitz": "revista-do-grupo",             # Blitz (marca própria do grupo, blitz.pt)
    "boa-cama-boa-mesa": "revista-do-grupo",  # Boa Cama Boa Mesa
    "expressinho": "revista-do-grupo",
    "inimigo-publico": "satira",             # suplemento humorístico (peças inventadas: "Se não aconteceu, podia ter acontecido")
}
OUT_OF_SCOPE_ANY_SEGMENT = {"podcast": "podcast", "podcasts": "podcast"}   # ex.: /blitz/podcast/…
# Slug que começa por "video-" (ex.: 2026-11-28-video-podem-desmontar-…): peça de vídeo (heurística)
VIDEO_SLUG_RE = re.compile(r"^video-")
# Outros sites do grupo que aparecem na homepage: ficam fora (cada um, se entrar, é uma fonte própria)
GROUP_HOSTS = {
    "tribuna.expresso.pt": "revista-do-grupo",
    "blitz.pt": "revista-do-grupo",
    "boacamaboamesa.expresso.pt": "revista-do-grupo",
    "sicnoticias.pt": "outro-meio-do-grupo",
    "atelierimpresa.expresso.pt": "patrocinado",   # estúdio de conteúdos de marca da Impresa
    "expressoemprego.pt": "promocional",
}
# articleType do payload (e classe AT-<tipo> do HTML)
OUT_OF_SCOPE_ARTICLE_TYPES = {
    "podcast": "podcast",
    "video": "video",
    "publicidade": "patrocinado",
    "institucional": "promocional",
    "newsletter": "newsletter",
    "link": "promocional",          # teaser de ligação (ex.: "Subscrever")
    "liveblog": "live",             # por validar: não há live blog na amostra
    "live": "live",
    "direto": "live",
}
# type do conteúdo no payload
OUT_OF_SCOPE_CONTENT_TYPES = {"VIDEO": "video", "STREAM": "live", "PLAYLIST": "video", "GALLERY": "galeria",
                              "NEWSLETTER": "newsletter", "EVENT": "evento"}
# classes do <article class="teaser-article …"> (fallback HTML)
OUT_OF_SCOPE_CARD_CLASSES = {"sponsored": "patrocinado"}
# zonas da homepage (último segmento de data-out-list-code) — prefixo
OUT_OF_SCOPE_ZONE_PREFIXES = {"conteudo-patrocinado": "patrocinado", "podcasts": "podcast", "promo-": "promocional"}
# Assinaturas que denunciam conteúdo de outra marca/promocional (sem acentos, minúsculas)
OUT_OF_SCOPE_SIGNATURES = {"inimigo publico": "satira", "boa cama boa mesa": "revista-do-grupo"}

# Marcas da redacção dentro de expresso.pt que entram (marcadas em site_meta.brand)
BRAND_PREFIXES = {"revista": "Revista E", "semanario/revista-e": "Revista E"}
EXCLUDE_GROUP_BRANDS = False

# Tipo de peça
ARTICLE_TYPE_PIECE = {
    "noticia": "noticia", "article": "noticia", "semanario": "noticia",
    "opinion": "opiniao", "semanario-opinion": "opiniao", "opiniao": "opiniao",
    "editorial": "editorial", "entrevista": "entrevista", "reportagem": "reportagem", "analise": "analise",
    "cronica": "cronica", "critica": "critica", "investigacao": "investigacao", "factcheck": "factcheck",
}
# Categoria (último segmento do path da mainCategory ou do URL) que força o tipo — mais forte que articleType
CATEGORY_PIECE_TYPE = {"analise": "analise", "opiniao": "opiniao", "editorial": "editorial",
                       "entrevistas": "entrevista", "entrevista": "entrevista"}
# Rótulo/antetítulo (preTitle, status) que indica o tipo — prefixo, sem acentos, minúsculas
LABEL_PIECE_TYPE = {"opiniao": "opiniao", "entrevista": "entrevista", "reportagem": "reportagem",
                    "analise": "analise", "editorial": "editorial", "cronica": "cronica", "critica": "critica",
                    "fact check": "factcheck", "factcheck": "factcheck", "investigacao": "investigacao"}

# Assinaturas
AGENCIES = ["Lusa", "AFP", "Reuters", "EFE", "AP", "Associated Press", "Bloomberg", "ANSA", "DPA", "Europa Press"]
AGENCY_ALIASES = {"agencia lusa": "Lusa", "agencia efe": "EFE", "agencia france-presse": "AFP"}
GENERIC_AGENCY_RE = re.compile(r"^ag[êe]ncias?$", re.I)
# role/profession do payload -> Author.role
AUTHOR_ROLE_PATTERNS = [
    (re.compile(r"fotojornalista|fotografia|fot[óo]grafo", re.I), "fotografia"),
    (re.compile(r"sonoplast|edi[çc][ãa]o de som|som\b", re.I), "som"),
    (re.compile(r"v[íi]deo|videojornalista|imagem", re.I), "video"),
    (re.compile(r"infografia|grafismo|ilustra", re.I), "infografia"),
]

# Créditos de fotografia
PHOTO_CREDIT_PREFIX_RE = re.compile(r"^\s*(fotos?|fotografias?|imagem|imagens|créditos?|ilustração)\s*:\s*", re.I)
IMAGE_AGENCIES = ["Global Imagens", "Lusa", "EPA", "AFP", "Reuters", "AP", "Associated Press", "Getty Images",
                  "Getty", "Bloomberg", "EFE", "Europa Press", "Anadolu", "NurPhoto", "SOPA Images", "Imago",
                  "Shutterstock", "Unsplash", "Pexels", "Expresso", "SIC"]
# "D.R." (direitos reservados) não é fotógrafo nem agência: fica só em credit_raw
NO_AUTHOR_CREDIT_RE = re.compile(r"^(d\.?\s?r\.?|direitos reservados)$", re.I)
ARCHIVE_CREDIT_RE = re.compile(r"\b(arquivo|arq\.)\b", re.I)

OUT_OF_SCOPE_PREMIUM = "premium_sem_texto_integral"
# Premium: o payload traz o corpo integral (validado na amostra 1d0047ff: 14 elementos no payload, 1 no HTML).
# Com False, os artigos premium ficam sempre fora (como se o payload viesse cortado).
PREMIUM_FULLTEXT_FROM_PAYLOAD = True
# Sem o total de elementos no HTML (classe item-1-<N>), o corpo do payload só conta como integral num
# artigo premium se tiver pelo menos este rácio de palavras face ao que o HTML desenha antes do bloqueio.
PREMIUM_PAYLOAD_MIN_RATIO = 1.5

# Corpo
BODY_KINDS = {"p": "p", "h2": "h2", "h3": "h3", "h4": "h3", "li": "li", "blockquote": "quote"}
NOISE_TEXT_RE = re.compile(
    r"^\s*(leia (também|mais)|ler (também|mais)|veja (também|mais)|saiba mais|relacionad[oa]s?\b|"
    r"subscreva|assine (já|o expresso)|newsletter|siga o expresso|clique aqui)",
    re.I,
)
NOISE_CLASS_RE = re.compile(r"(\bad-|\bads?\b|newsletter|related|relacionad|premium-blocker|share)", re.I)
# Elementos de contents[] que entram / ficam de fora do corpo
BODY_CONTENT_TYPES = {"HTML", "TEXT"}
IMAGE_CONTENT_TYPES = {"PICTURE", "IMAGE"}
RELATED_CONTENT_TYPES = {"LINK"}     # "leia também" (hyperlinkType content) e ligações externas
EMBED_PLATFORMS = {
    "instagram.com": "instagram", "x.com": "x", "twitter.com": "x", "facebook.com": "facebook",
    "fb.watch": "facebook", "youtube.com": "youtube", "youtu.be": "youtube", "youtube-nocookie.com": "youtube",
    "tiktok.com": "tiktok", "vimeo.com": "vimeo", "spotify.com": "spotify", "soundcloud.com": "soundcloud",
    "threads.net": "threads", "bsky.app": "bluesky", "dailymotion.com": "dailymotion",
    "flourish.studio": "flourish", "datawrapper.de": "datawrapper", "jwplayer.com": "jwplayer",
    "jwplatform.com": "jwplayer",
}
EMBED_DROP_PARAMS_RE = re.compile(r"^(utm_.*|ref_src|ref_url|si|igsh|igshid|feature|t)$")
EMBED_BOILERPLATE_RE = re.compile(
    r"^(ver esta publicação no instagram|view this post on instagram|uma publicação partilhada por .*|"
    r"a post shared by .*)$",
    re.I,
)
BODY_LINK_NOISE_HOSTS = {"play.google.com", "apps.apple.com"}
TRACKING_PARAM_RE = re.compile(r"^(utm_.*|fbclid|gclid|ref)$")

INITIAL_DATA_RE = re.compile(r"window\.__INITIAL_DATA__\s*=\s*")
_JS_TOKEN_RE = re.compile(r'"(?:\\.|[^"\\])*"|\bundefined\b|\bNaN\b|-?\bInfinity\b')
CONTENT_TYPES = {"ARTICLE", "VIDEO", "NEWSLETTER", "STREAM", "GALLERY", "PLAYLIST", "EVENT", "LINK"}


# --- Utilitários --------------------------------------------------------------------------

def _fold(text: str | None) -> str:
    t = unicodedata.normalize("NFKD", text or "")
    t = "".join(c for c in t if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", t).strip().lower()


def _slug(text: str | None) -> str | None:
    s = re.sub(r"[^a-z0-9]+", "-", _fold(text)).strip("-")
    return s or None


def _clean(text) -> str | None:
    if text is None:
        return None
    text = re.sub(r"\s+", " ", str(text).replace("\xa0", " ")).strip()
    return text or None


def _html_text(fragment: str | None) -> str | None:
    if not fragment:
        return None
    return _clean(BeautifulSoup(fragment, "lxml").get_text(" "))


def normalize_url(href: str | None, base_url: str = BASE_URL) -> str | None:
    """URL absoluto, host canónico, sem query/fragmento nem barras duplicadas."""
    if not href or href.strip().startswith(("#", "javascript:", "mailto:", "tel:")):
        return None
    parts = urlsplit(urljoin(base_url, href.strip()))
    if parts.scheme not in ("http", "https"):
        return None
    host = (parts.hostname or "").lower()
    if host in HOSTS:
        host = CANONICAL_HOST
    path = re.sub(r"/{2,}", "/", parts.path)
    return urlunsplit(("https", host, path, "", ""))


def _url_match(url: str | None) -> re.Match | None:
    """Match do path de uma peça (em qualquer host: o âmbito por host decide-se à parte)."""
    if not url:
        return None
    m = ARTICLE_PATH_RE.match(urlsplit(url).path)
    if not m or m.group("category").split("/")[0] in NON_ARTICLE_PREFIXES:
        return None
    return m


def match_article_url(url: str | None) -> re.Match | None:
    """Peça do expresso.pt (host canónico)."""
    if not url or urlsplit(url).hostname != CANONICAL_HOST:
        return None
    return _url_match(url)


def extract_id(url: str | None) -> str | None:
    m = _url_match(url)
    return m.group("id") if m else None


def _item_key(url: str) -> str:
    """Chave de deduplicação: o hash nas peças do Expresso; host+hash noutros sites do grupo."""
    aid = extract_id(url)
    host = urlsplit(url).hostname
    return aid if host == CANONICAL_HOST else f"{host}:{aid}"


def _url_category(url: str | None) -> str | None:
    m = _url_match(url)
    return m.group("category") if m else None


def _url_date(url: str | None) -> str | None:
    m = _url_match(url)
    return m.group("date") if m else None


def _brand(category_path: str | None) -> str | None:
    cat = (category_path or "").strip("/")
    for prefix, brand in sorted(BRAND_PREFIXES.items(), key=lambda kv: -len(kv[0])):
        if cat == prefix or cat.startswith(prefix + "/"):
            return brand
    return None


def _js_to_json(text: str) -> str:
    """Troca `undefined`/`NaN`/`Infinity` (fora de strings) por `null`."""
    return _JS_TOKEN_RE.sub(lambda m: m.group(0) if m.group(0).startswith('"') else "null", text)


def _initial_data(html: str) -> dict:
    """`window.__INITIAL_DATA__` da página (ou {} se não existir / não se conseguir ler)."""
    m = INITIAL_DATA_RE.search(html)
    if not m:
        return {}
    end = html.find("</script>", m.end())
    chunk = html[m.end(): end if end != -1 else None]
    try:
        obj, _ = json.JSONDecoder().raw_decode(_js_to_json(chunk))
    except (json.JSONDecodeError, ValueError):
        return {}
    return obj if isinstance(obj, dict) else {}


def _walk(obj, pred):
    """Percorre dicts aninhados (pré-ordem) e devolve os que satisfazem `pred`."""
    stack = [obj]
    while stack:
        o = stack.pop()
        if isinstance(o, dict):
            if pred(o):
                yield o
            stack.extend(reversed(list(o.values())))
        elif isinstance(o, list):
            stack.extend(reversed(o))


def _is_content(o: dict) -> bool:
    return isinstance(o.get("link"), str) and o.get("type") in CONTENT_TYPES and "code" in o


def _jsonld(soup: BeautifulSoup) -> list[dict]:
    items = []
    for s in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(s.string or "")
        except json.JSONDecodeError:
            continue
        for d in data if isinstance(data, list) else [data]:
            if isinstance(d, dict):
                items.extend(d["@graph"] if isinstance(d.get("@graph"), list) else [d])
    return items


def _meta(soup: BeautifulSoup, key: str) -> str | None:
    tag = soup.find("meta", attrs={"property": key}) or soup.find("meta", attrs={"name": key})
    return _clean(tag.get("content")) if tag else None


# --- Regras partilhadas (homepage, sitemap, feed e artigo) --------------------------------

def out_of_scope_reason(
    url: str | None,
    article_type: str | None = None,
    content_type: str | None = None,
    sponsored: bool | None = None,
    signatures: list[str] | None = None,
) -> str | None:
    """Motivo de exclusão ("<motivo>:<detalhe>") ou None. Regras por ordem: host, path, payload, assinatura."""
    if url:
        host = urlsplit(url).hostname or ""
        if host != CANONICAL_HOST:
            why = GROUP_HOSTS.get(host) or next((w for h, w in GROUP_HOSTS.items() if host.endswith("." + h)), None)
            return f"{why or 'externo'}:host {host}"
        m = _url_match(url)
        if m:
            segs = m.group("category").split("/")
            if segs[0] in OUT_OF_SCOPE_PATH_PREFIXES:
                return f"{OUT_OF_SCOPE_PATH_PREFIXES[segs[0]]}:secção {segs[0]}"
            for s in segs[1:]:
                if s in OUT_OF_SCOPE_ANY_SEGMENT:
                    return f"{OUT_OF_SCOPE_ANY_SEGMENT[s]}:path /{s}/"
            if EXCLUDE_GROUP_BRANDS and _brand(m.group("category")):
                return f"revista-do-grupo:marca {_brand(m.group('category'))}"
            if VIDEO_SLUG_RE.match(m.group("slug")):
                return "video:slug video-"
    if sponsored:
        return "patrocinado:sponsored=true"
    at = _fold(article_type)
    if at in OUT_OF_SCOPE_ARTICLE_TYPES:
        return f"{OUT_OF_SCOPE_ARTICLE_TYPES[at]}:articleType {at}"
    if content_type in OUT_OF_SCOPE_CONTENT_TYPES:
        return f"{OUT_OF_SCOPE_CONTENT_TYPES[content_type]}:type {content_type}"
    for sig in signatures or []:
        if _fold(sig) in OUT_OF_SCOPE_SIGNATURES:
            return f"{OUT_OF_SCOPE_SIGNATURES[_fold(sig)]}:assinatura {sig}"
    return None


def _piece_type(article_type: str | None, category_path: str | None,
                labels: list[str | None] = ()) -> tuple[str | None, str | None, str | None]:
    """(piece_type, piece_type_raw, fonte). Categoria específica > rótulo > articleType."""
    raw = _clean(article_type)
    segs = [s for s in (category_path or "").strip("/").split("/") if s]
    for seg in reversed(segs):
        if seg in CATEGORY_PIECE_TYPE:
            return CATEGORY_PIECE_TYPE[seg], raw or seg, f"categoria /{seg}"
    for label in labels:
        f = _fold(label)
        for prefix, pt in LABEL_PIECE_TYPE.items():
            if f and f.startswith(prefix):
                return pt, raw or _clean(label), f"rótulo '{_clean(label)}'"
    if raw and _fold(raw) in ARTICLE_TYPE_PIECE:
        return ARTICLE_TYPE_PIECE[_fold(raw)], raw, "articleType"
    return None, raw, None


def _split_names(name: str) -> list[str]:
    """'Adérito Vicente e Manuel Galileo' -> 2 nomes; não parte 'Menezes e Sousa' (lado com 1 palavra)."""
    parts = [p.strip() for p in re.split(r"\s*,\s*|\s+e\s+", name) if p.strip()]
    if len(parts) > 1 and all(len(p.split()) >= 2 for p in parts):
        return parts
    return [name.strip()]


def _role(*texts: str | None) -> str | None:
    for t in texts:
        for rx, role in AUTHOR_ROLE_PATTERNS:
            if t and rx.search(t):
                return role
    return None


def _agency_of(name: str | None) -> str | None:
    f = _fold(name)
    if not f:
        return None
    if f in AGENCY_ALIASES:
        return AGENCY_ALIASES[f]
    if GENERIC_AGENCY_RE.match(f):
        return AGENCY_GENERIC
    return next((a for a in AGENCIES if f == _fold(a)), None)


def _authors_from_payload(entries: list[dict]) -> tuple[list[Author], list[str], list[str], str | None]:
    """authors[] do payload -> (autores, agências, notas, byline_raw)."""
    authors: list[Author] = []
    agencies: list[str] = []
    notes: list[str] = []
    names_raw: list[str] = []
    for e in entries or []:
        if not isinstance(e, dict):
            continue
        name = _clean(e.get("name") or e.get("title"))
        if e.get("type") not in (None, "PERSON") or not name:
            notes.append(f"autor ignorado (type={e.get('type')}, name={name!r})")
            continue
        names_raw.append(name)
        ag = _agency_of(name)
        if ag:
            agencies.append(ag)
        role = _role(e.get("role"), _html_text(e.get("profession")))
        url = normalize_url(e.get("link")) if e.get("link") else None
        parts = _split_names(name) if not ag else [name]
        if len(parts) > 1:
            notes.append(f"assinatura '{name}' partida em {len(parts)} nomes")
            url = None   # a página de autor é da assinatura inteira
        for p in parts:
            authors.append(Author(name=p, role=role, url=url))
    seen: set[str] = set()
    authors = [a for a in authors if not (a.name in seen or seen.add(a.name))]
    return authors, list(dict.fromkeys(agencies)), notes, (", ".join(names_raw) or None)


def _authors_from_names(entries: list[tuple[str, str | None]]) -> tuple[list[Author], list[str], str | None]:
    authors, agencies = [], []
    for name, href in entries:
        name = _clean(name)
        if not name:
            continue
        ag = _agency_of(name)
        if ag:
            agencies.append(ag)
        parts = _split_names(name) if not ag else [name]
        for p in parts:
            authors.append(Author(name=p, url=normalize_url(href) if href and len(parts) == 1 else None))
    byline = ", ".join(n for n, _ in entries if _clean(n)) or None
    return authors, list(dict.fromkeys(agencies)), byline


# --- Homepage -----------------------------------------------------------------------------

def _payload_index(data: dict, base_url: str) -> tuple[dict[str, dict], list[tuple[str | None, dict]]]:
    """(índice chave->conteúdo, [(zona, conteúdo)] das FeaturedList por ordem)."""
    index: dict[str, dict] = {}
    for o in _walk(data, _is_content):
        url = normalize_url(o["link"], base_url)
        if not _url_match(url):
            continue
        key = _item_key(url)
        prev = index.get(key)
        # preferir o objecto mais rico (com articleType/exclusive) e que não seja um LINK
        score = (o.get("type") != "LINK", "articleType" in o or "exclusive" in o, len(o))
        if prev is None or score > (prev.get("type") != "LINK", "articleType" in prev or "exclusive" in prev, len(prev)):
            index[key] = o
    lists: list[tuple[str | None, dict]] = []
    for node in _walk(data, lambda o: isinstance(o.get("data"), list) and o.get("type") in ("FeaturedList", "List")):
        for block in node["data"]:
            if not isinstance(block, dict):
                continue
            zone = _slug((block.get("code") or "").rsplit("/", 1)[-1]) if block.get("code") else None
            for c in block.get("contents") or []:
                if isinstance(c, dict) and _is_content(c):
                    lists.append((zone, c))
    return index, lists


def _card_zone(card: Tag) -> str | None:
    holder = card.find_parent(attrs={"data-out-list-code": True})
    if holder is not None:
        return _slug(holder["data-out-list-code"].rsplit("/", 1)[-1])
    sec = card.find_parent("section", class_="main-section")
    if sec is not None:
        for cl in sec.get("class", []):
            if cl.startswith("bloco-") and not cl.startswith("bloco-publicidade"):
                return _slug(cl.removeprefix("bloco-"))
    return None


def _zone_reason(zone: str | None) -> str | None:
    for prefix, why in OUT_OF_SCOPE_ZONE_PREFIXES.items():
        if zone and zone.startswith(prefix):
            return f"{why}:zona {zone}"
    return None


def _card_reason(classes: list[str]) -> str | None:
    for cl in classes:
        if cl in OUT_OF_SCOPE_CARD_CLASSES:
            return f"{OUT_OF_SCOPE_CARD_CLASSES[cl]}:classe {cl}"
        if cl.startswith("AT-") and _fold(cl[3:]) in OUT_OF_SCOPE_ARTICLE_TYPES:
            return f"{OUT_OF_SCOPE_ARTICLE_TYPES[_fold(cl[3:])]}:classe {cl}"
    return None


def _payload_reason(url: str, c: dict | None) -> str | None:
    if not c:
        return out_of_scope_reason(url)
    sigs = [a.get("name") for a in c.get("authors") or [] if isinstance(a, dict) and a.get("name")]
    return out_of_scope_reason(url, c.get("articleType"), c.get("type"), c.get("sponsored"), sigs)


def _homepage_item(url: str, card: Tag | None, c: dict | None, zone: str | None, rank: int,
                   base_url: str) -> HomepageItem:
    dbg: dict[str, str] = {"url": "html:article.teaser-article .title a[href]" if card is not None
                           else "payload:FeaturedList.contents[].link", "site_article_id": "url (hash 8 hex)",
                           "rank": "ordem do HTML" if card is not None else "ordem do payload"}
    item = HomepageItem(url=url, site_article_id=extract_id(url), zone=zone, zones=[zone] if zone else [], rank=rank)
    if zone:
        dbg["zone"] = dbg["zones"] = ("html:[data-out-list-code] (último segmento) / section.bloco-*"
                                      if card is not None else "payload:FeaturedList.data[].code")
    c = c or {}
    meta: dict = {}

    # título: o do teaser (headlineTitle) é o que a homepage mostra
    t_el = card.select_one(".title a, .title") if card is not None else None
    for src, val in (("payload:headlineTitle", c.get("headlineTitle")), ("payload:title", c.get("title")),
                     ("html:.title a", t_el.get_text(" ") if t_el else None)):
        if _clean(val):
            item.title, dbg["title"] = _clean(val), src
            break
    if _clean(c.get("headlineTitle")) and _clean(c.get("title")) != item.title:
        meta["article_title"] = _clean(c.get("title"))
    lead_el = card.select_one(".lead") if card is not None else None
    for src, val in (("payload:lead (sem HTML)", _html_text(c.get("lead"))),
                     ("html:.lead", lead_el.get_text(" ") if lead_el else None)):
        if _clean(val):
            item.lead, dbg["lead"] = _clean(val), src
            break

    # autores
    if c.get("authors"):
        item.authors, item.agencies, notes, item.byline_raw = _authors_from_payload(c["authors"])
        dbg["authors"] = "payload:authors[] (name, role/profession, link)"
        if notes:
            dbg["authors"] += " | " + "; ".join(notes)
    elif card is not None:
        els = card.select(".author-name a, .author-name")
        entries = [(e.get_text(" "), e.get("href")) for e in els if e.name == "a"] or \
                  [(e.get_text(" "), None) for e in els]
        item.authors, item.agencies, item.byline_raw = _authors_from_names(entries)
        if item.authors:
            dbg["authors"] = "html:.author-name a"
    if item.agencies:
        dbg["agencies"] = "assinatura = agência"
    if item.byline_raw:
        dbg["byline_raw"] = dbg.get("authors", "").split(" |")[0]

    # secção
    mc = c.get("mainCategory") if isinstance(c.get("mainCategory"), dict) else {}
    cat_el = card.select_one(".category a, .category") if card is not None else None
    for src, val in (("payload:mainCategory.name", mc.get("name")),
                     ("html:.category", cat_el.get_text(" ") if cat_el else None)):
        if _clean(val):
            item.section, dbg["section"] = _clean(val), src
            break
    if mc.get("code"):
        meta["category_code"] = mc["code"]
    category_path = (mc.get("path") or mc.get("link") or "").strip("/") or _url_category(url)
    if category_path:
        meta["category_path"] = category_path

    # data: payload (data e hora) > URL (só data)
    pub = to_utc_iso(c.get("publishedDate")) if c.get("publishedDate") else None
    if pub:
        item.published_at, item.published_at_precision = pub, "datetime"
        dbg["published_at"] = "payload:publishedDate -> UTC"
    elif _url_date(url):
        item.published_at, item.published_at_precision = _url_date(url), "date"
        dbg["published_at"] = "url (AAAA-MM-DD, sem conversão)"
    dbg["published_at_precision"] = dbg.get("published_at", "")

    # acesso
    classes = card.get("class", []) if card is not None else []
    if isinstance(c.get("exclusive"), bool):
        item.access = ACCESS_PREMIUM if c["exclusive"] else ACCESS_FREE
        dbg["access"] = "payload:exclusive"
    elif card is not None:
        item.access = ACCESS_PREMIUM if "exclusive" in classes else ACCESS_FREE
        dbg["access"] = "html:classe exclusive no teaser" + ("" if "exclusive" in classes else " (ausente)")

    # tipo de peça
    at = c.get("articleType") or next((cl[3:] for cl in classes if cl.startswith("AT-") and cl != "AT-person"), None)
    status_el = card.select_one(".status") if card is not None else None
    labels = [c.get("preTitle"), c.get("status"), status_el.get_text(" ") if status_el else None]
    item.piece_type, item.piece_type_raw, psrc = _piece_type(at, category_path, labels)
    if item.piece_type:
        dbg["piece_type"] = psrc + (" (payload)" if c.get("articleType") else " (html: classe AT-*)")
    if item.piece_type_raw:
        dbg["piece_type_raw"] = "payload:articleType" if c.get("articleType") else "html:classe AT-*"

    for k in ("code", "uuid"):
        if c.get(k):
            meta[k] = c[k]
    if c.get("articleType"):
        meta["article_type"] = c["articleType"]
    if _fold(c.get("articleType") or at).startswith("semanario"):
        meta["edition"] = "semanario"
    brand = _brand(category_path)
    if brand:
        meta["brand"] = brand
    if _clean(c.get("status")):
        meta["status_label"] = _clean(c.get("status"))
    if _clean(c.get("tickerDescription")):
        meta["ticker"] = _clean(c.get("tickerDescription"))
    if "sponsored" in c:
        meta["sponsored"] = bool(c["sponsored"])
    item.site_meta = meta
    item.extraction_debug = {k: v for k, v in dbg.items() if v}
    return item


def parse_homepage(html: str, base_url: str = BASE_URL, include_excluded: bool = False) -> list[HomepageItem]:
    """Teasers da homepage, pela ordem do HTML; dados do `__INITIAL_DATA__` quando existem."""
    soup = BeautifulSoup(html, "lxml")
    index, lists = _payload_index(_initial_data(html), base_url)

    entries: list[tuple[str, Tag | None, str | None, list[str]]] = []   # (url, card, zona, todos os hrefs)
    for card in soup.select("article.teaser-article"):
        a = card.select_one(".title a[href]") or next(
            (x for x in card.select("a[href]") if "#" not in x["href"] and _url_match(normalize_url(x["href"], base_url))),
            None)
        url = normalize_url(a["href"], base_url) if a else None
        if not _url_match(url):
            continue
        hrefs = [normalize_url(x["href"], base_url) for x in card.select("a[href]")]
        entries.append((url, card, _card_zone(card), [h for h in hrefs if h and extract_id(h) == extract_id(url)]))
    dom_keys = {_item_key(u) for u, *_ in entries}
    payload_only = [(z, c) for z, c in lists if _item_key(normalize_url(c["link"], base_url)) not in dom_keys
                    and _url_match(normalize_url(c["link"], base_url))]
    for zone, c in payload_only:
        url = normalize_url(c["link"], base_url)
        entries.append((url, None, zone, [url]))

    # 1.ª passagem: fora de âmbito em qualquer aparição -> fora em todas
    rejected: dict[str, str] = {}
    for url, card, zone, _ in entries:
        key = _item_key(url)
        reason = (_payload_reason(url, index.get(key)) or _zone_reason(zone)
                  or (_card_reason(card.get("class", [])) if card is not None else None))
        if reason:
            rejected.setdefault(key, reason)

    items: dict[str, HomepageItem] = {}
    for url, card, zone, hrefs in entries:
        key = _item_key(url)
        c = index.get(key)
        if key in items:
            it = items[key]
            if zone and zone not in it.zones:
                it.zones.append(zone)
            it.aliases.extend(h for h in hrefs if h != it.url and h not in it.aliases)
            continue
        canon = normalize_url(c["link"], base_url) if c and c.get("link") else url
        it = _homepage_item(canon, card, c, zone, len(items), base_url)
        it.aliases = [h for h in dict.fromkeys([url, *hrefs]) if h != canon]
        if it.aliases:
            it.extraction_debug["aliases"] = "outros hrefs do mesmo hash (prefixo de categoria diferente)"
        if c and canon != url:
            it.extraction_debug["url"] = "payload:link (canónico)"
        if card is None:
            it.extraction_debug["notas"] = "teaser só no payload (não desenhado no HTML)"
        if key in rejected:
            it.excluded_reason = rejected[key]
        items[key] = it

    out = list(items.values())
    return out if include_excluded else [i for i in out if not i.excluded_reason]


# --- Sitemaps e RSS -----------------------------------------------------------------------
# Declarados no robots.txt: /sitemap/news.xml (Google News), /sitemap/index.xml, /sitemap/videos.xml.
# RSS no <head>: https://rss.impresa.pt/feed/latest/expresso.rss?type=ARTICLE,…
# SEM AMOSTRA REAL: escritos para os formatos padrão e testados com XML sintético.
# XPath por local-name(): tolera variações de namespace (ex.: sitemap 0.84, news sem prefixo).

NEWS_GENRE_PIECE_TYPE = {"opinion": "opiniao", "oped": "opiniao", "op-ed": "opiniao", "editorial": "editorial"}
NEWS_ACCESS_PREMIUM = {"subscription", "registration"}


def _xml_root(xml: str | bytes):
    parser = etree.XMLParser(resolve_entities=False, no_network=True, recover=True, huge_tree=True)
    data = xml.encode("utf-8") if isinstance(xml, str) else xml
    root = etree.fromstring(data.strip(), parser)
    if root is None:
        raise ValueError("XML vazio ou ilegível")
    return root


def _x(node, path: str) -> str | None:
    """Primeiro texto do path (local-names separados por /)."""
    xp = "./" + "/".join(f"*[local-name()='{p}']" for p in path.split("/")) + "/text()"
    vals = node.xpath(xp)
    return _clean(vals[0]) if vals else None


def parse_sitemap_index(xml: str | bytes) -> list[str]:
    """URLs dos sitemaps filhos, pela ordem do índice."""
    root = _xml_root(xml)
    return [_clean(t) for t in root.xpath("//*[local-name()='sitemap']/*[local-name()='loc']/text()") if _clean(t)]


def parse_sitemap(xml: str | bytes, base_url: str = BASE_URL, include_excluded: bool = False) -> list[HomepageItem]:
    """News sitemap (ou sitemap normal) -> HomepageItem, com as mesmas regras de URL, ID e âmbito."""
    root = _xml_root(xml)
    items: dict[str, HomepageItem] = {}
    for u in root.xpath("//*[local-name()='url']"):
        url = normalize_url(_x(u, "loc"), base_url)
        if not _url_match(url):
            continue
        key = _item_key(url)
        if key in items:
            continue
        news_pub = _x(u, "news/publication_date")
        title = _x(u, "news/title")
        keywords = _x(u, "news/keywords")
        genres = _x(u, "news/genres")
        access_raw = _x(u, "news/access")
        lastmod = _x(u, "lastmod")
        category = _url_category(url)
        dbg = {"url": "sitemap:loc", "site_article_id": "url (hash 8 hex)"}
        published = to_utc_iso(news_pub) if news_pub else None
        precision = "datetime" if published else None
        if published:
            dbg["published_at"] = dbg["published_at_precision"] = "news:publication_date -> UTC"
        elif _url_date(url):
            published, precision = _url_date(url), "date"
            dbg["published_at"] = dbg["published_at_precision"] = "url (AAAA-MM-DD)"
        piece = next((NEWS_GENRE_PIECE_TYPE[g] for g in (_fold(x) for x in (genres or "").split(","))
                      if g in NEWS_GENRE_PIECE_TYPE), None)
        if piece:
            dbg["piece_type"] = "news:genres"
        else:
            piece, _, psrc = _piece_type(None, category)
            if piece:
                dbg["piece_type"] = f"url ({psrc})"
        access = None
        if access_raw:
            access = ACCESS_PREMIUM if _fold(access_raw) in NEWS_ACCESS_PREMIUM else None
            dbg["access"] = "news:access" + ("" if access else f" ({access_raw}: não conclusivo)")
        if title:
            dbg["title"] = "news:title"
        item = HomepageItem(
            url=url,
            site_article_id=extract_id(url),
            title=_clean(title),
            published_at=published,
            published_at_precision=precision,
            access=access,
            piece_type=piece,
            piece_type_raw=_clean(genres),
            excluded_reason=out_of_scope_reason(url),
            site_meta={k: v for k, v in {
                "keywords": [k.strip() for k in (keywords or "").split(",") if k.strip()],
                "lastmod": to_utc_iso(lastmod) if lastmod else None,
                "category_path": category,
                "brand": _brand(category),
                "news_access": access_raw,
                "image": _x(u, "image/loc"),
            }.items() if v},
        )
        if genres:
            dbg["piece_type_raw"] = "news:genres"
        item.extraction_debug = dbg
        items[key] = item
    out = list(items.values())
    return out if include_excluded else [i for i in out if not i.excluded_reason]


def parse_feed(xml: str | bytes, base_url: str = BASE_URL, include_excluded: bool = False) -> list[HomepageItem]:
    """RSS 2.0 / Atom -> HomepageItem. Sem amostra real (rss.impresa.pt): testado com XML sintético."""
    root = _xml_root(xml)
    items: dict[str, HomepageItem] = {}
    for it in root.xpath("//*[local-name()='item' or local-name()='entry']"):
        link = _x(it, "link")
        if not link:
            hrefs = it.xpath("./*[local-name()='link']/@href")
            link = hrefs[0] if hrefs else _x(it, "guid") or _x(it, "id")
        url = normalize_url(link, base_url)
        if not _url_match(url):
            continue
        key = _item_key(url)
        if key in items:
            continue
        pub = _x(it, "pubDate") or _x(it, "published") or _x(it, "updated") or _x(it, "date")
        creator = _x(it, "creator") or _x(it, "author/name") or _x(it, "author")
        cats = [_clean(c) for c in it.xpath("./*[local-name()='category']/text() | ./*[local-name()='category']/@term")]
        authors, agencies, byline = _authors_from_names([(n, None) for n in re.split(r"\s*;\s*", creator or "") if n])
        published = to_utc_iso(pub) if pub else None
        dbg = {"url": "feed:link", "site_article_id": "url (hash 8 hex)"}
        if published:
            dbg["published_at"] = dbg["published_at_precision"] = "feed:pubDate -> UTC"
        if authors:
            dbg["authors"] = dbg["byline_raw"] = "feed:dc:creator"
        item = HomepageItem(
            url=url,
            site_article_id=extract_id(url),
            title=_html_text(_x(it, "title")),
            lead=_html_text(_x(it, "description") or _x(it, "summary")),
            authors=authors,
            agencies=agencies,
            byline_raw=byline,
            published_at=published,
            published_at_precision="datetime" if published else None,
            excluded_reason=out_of_scope_reason(url, signatures=[a.name for a in authors]),
            site_meta={k: v for k, v in {"categories": [c for c in cats if c],
                                         "category_path": _url_category(url)}.items() if v},
        )
        piece, _, psrc = _piece_type(None, _url_category(url))
        if piece:
            item.piece_type, dbg["piece_type"] = piece, f"url ({psrc})"
        if item.title:
            dbg["title"] = "feed:title"
        if item.lead:
            dbg["lead"] = "feed:description"
        item.extraction_debug = dbg
        items[key] = item
    out = list(items.values())
    return out if include_excluded else [i for i in out if not i.excluded_reason]


# --- Imagens ------------------------------------------------------------------------------

def parse_photo_credit(credit: str | None) -> tuple[list[str], str | None, bool]:
    """Crédito -> (fotógrafos, agência, is_archive).

    'Europa Press News' -> ([], 'Europa Press', False);  'Raquel Perez' -> (['Raquel Perez'], None, False)
    'Tiago Miranda/Arquivo' -> (['Tiago Miranda'], None, True);  'Getty Images/AFP' -> ([], 'Getty Images/AFP', False)
    """
    text = _clean(PHOTO_CREDIT_PREFIX_RE.sub("", credit or ""))
    if not text:
        return [], None, False
    is_archive = bool(ARCHIVE_CREDIT_RE.search(text))
    photographers: list[str] = []
    agencies: list[str] = []
    for part in (p.strip() for p in re.split(r"\s*[/|]\s*|\s+via\s+", text)):
        part = _clean(re.sub(r"\(?\b(?:foto\s+de\s+)?(?:arquivo|arq\.)\)?", "", part, flags=re.I)) or ""
        if not part:
            continue
        if NO_AUTHOR_CREDIT_RE.match(part):
            continue
        f = _fold(part)
        ag = next((a for a in IMAGE_AGENCIES if f == _fold(a) or f.startswith(_fold(a) + " ")), None)
        if ag:
            agencies.append(ag)
        else:
            photographers.extend(_split_names(part))
    return list(dict.fromkeys(photographers)), "/".join(dict.fromkeys(agencies)) or None, is_archive


def _image_from_media(m: dict, is_main: bool) -> Image | None:
    url = m.get("urlOriginal") or (m.get("urlLandscape") or "").split("?")[0] or None
    if not url:
        return None
    credit = _clean(m.get("credits"))
    photographers, agency, is_archive = parse_photo_credit(credit)
    return Image(url=url, caption=_clean(m.get("caption")) or _clean(m.get("title")), photographers=photographers,
                 credit_raw=credit, agency=agency, is_main=is_main, is_archive=is_archive)


def _image_from_figure(fig: Tag, is_main: bool) -> Image | None:
    img = fig.find("img")
    src = img.get("src") if img else None
    if not src or not src.startswith("http"):
        return None
    url = re.sub(r"/(original|\d+x\d+/mw-\d+.*)$", "", src.split("?")[0])
    cap = fig.select_one(".caption")
    cred = fig.select_one(".credits")
    credit = _clean(cred.get_text(" ")) if cred else None
    photographers, agency, is_archive = parse_photo_credit(credit)
    return Image(url=url, caption=_clean(cap.get_text(" ")) if cap else _clean(img.get("alt")),
                 photographers=photographers, credit_raw=credit, agency=agency, is_main=is_main,
                 is_archive=is_archive)


# --- Corpo --------------------------------------------------------------------------------

def _platform(url: str) -> str | None:
    host = (urlsplit(url).hostname or "").lower()
    return next((p for h, p in EMBED_PLATFORMS.items() if host == h or host.endswith("." + h)), None)


def _clean_embed_url(url: str) -> str:
    parts = urlsplit(url)
    query = [(k, v) for k, vs in parse_qs(parts.query, keep_blank_values=True).items() for v in vs
             if not EMBED_DROP_PARAMS_RE.match(k)]
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query), ""))


def _embed(el: Tag) -> tuple[Embed | None, str]:
    url, src, text = None, None, None
    if el.has_attr("data-instgrm-permalink") or (el.select_one("[data-instgrm-permalink]") is not None):
        ig = el if el.has_attr("data-instgrm-permalink") else el.select_one("[data-instgrm-permalink]")
        url, src = ig["data-instgrm-permalink"], "instagram:data-instgrm-permalink"
        lines = [_clean(p.get_text(" ")) for p in ig.find_all("p")]
        text = " ".join(t for t in lines if t and not EMBED_BOILERPLATE_RE.match(t)) or None
    elif el.name == "blockquote" and "twitter-tweet" in el.get("class", []):
        status = [a["href"] for a in el.find_all("a", href=True) if "/status/" in a["href"]]
        url, src = (status[-1] if status else None), "x:blockquote.twitter-tweet"
        text = _clean(el.p.get_text(" ")) if el.p else None
    elif el.name == "blockquote" and el.get("cite"):
        url, src = el["cite"], "blockquote[cite]"
    elif el.name == "iframe":
        url, src = el.get("src") or el.get("data-src"), "iframe[src]"
        if url:
            parts = urlsplit(urljoin(BASE_URL, url))
            host = parts.hostname or ""
            if host.endswith("facebook.com") and "/plugins/" in parts.path:
                url, src = (parse_qs(parts.query).get("href") or [url])[0], "iframe facebook plugins ?href="
            elif _platform(url) == "youtube" and (m := re.match(r"/embed/([\w-]{6,})", parts.path)):
                url, src = f"https://www.youtube.com/watch?v={m.group(1)}", "iframe youtube /embed/<id>"
            elif host == "player.vimeo.com" and (m := re.match(r"/video/(\d+)", parts.path)):
                url, src = f"https://vimeo.com/{m.group(1)}", "iframe player.vimeo.com/video/<id>"
        text = _clean(el.get("title"))
    if not url:
        return None, "embed sem URL"
    url = urljoin(BASE_URL, url.strip())
    if not url.startswith(("http://", "https://")):
        return None, "embed sem URL http"
    url = _clean_embed_url(url)
    return Embed(url=url, platform=_platform(url), text=text), src


def _is_embed_el(el: Tag) -> bool:
    if el.name == "iframe":
        return True
    if el.name == "blockquote":
        cls = set(el.get("class", []))
        return bool(cls & {"twitter-tweet", "instagram-media", "tiktok-embed"}) or el.has_attr("data-instgrm-permalink")
    return False


def _is_noise(el: Tag, root: Tag) -> bool:
    for node in [el, *el.parents]:
        if node is root or not isinstance(node, Tag):
            break
        attrs = " ".join(node.get("class", [])) + " " + (node.get("id") or "")
        if NOISE_CLASS_RE.search(attrs):
            return True
        if node.name in ("aside", "nav", "figure", "figcaption", "form", "script", "style"):
            return True
    return False


def _body_link(a: Tag) -> Link | None:
    href = (a.get("href") or "").strip()
    if not href or href.startswith(("#", "mailto:", "tel:", "javascript:")):
        return None
    url = urljoin(BASE_URL + "/", href)
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or (parts.hostname or "") in BODY_LINK_NOISE_HOSTS:
        return None
    if (parts.hostname or "") in HOSTS:   # links internos: host canónico, sem tracking
        q = [(k, v) for k, vs in parse_qs(parts.query, keep_blank_values=True).items() for v in vs
             if not TRACKING_PARAM_RE.match(k)]
        url = urlunsplit(("https", CANONICAL_HOST, parts.path, urlencode(q), ""))
    text = _clean(a.get_text(" "))
    return Link(text=text, url=url) if text else None


def _blocks(root: Tag, embeds: list[Embed], embed_srcs: list[str], offset: int = 0) -> list[Block]:
    """Blocos por ordem (p/h2/h3/li/quote) com links inline; embeds -> `embeds` (block_index absoluto)."""
    out: list[Block] = []
    for el in root.find_all(lambda t: t.name in BODY_KINDS or _is_embed_el(t)):
        if _is_embed_el(el):
            if not any(_is_embed_el(p) for p in el.parents if isinstance(p, Tag)):
                emb, src = _embed(el)
                if emb:
                    emb.block_index = offset + len(out)
                    embeds.append(emb)
                embed_srcs.append(src)
            continue
        if any(_is_embed_el(p) for p in el.parents if isinstance(p, Tag)):
            continue
        outer = el.find_parent(list(BODY_KINDS))
        if outer is not None and root in outer.parents:
            continue
        if _is_noise(el, root):
            continue
        text = _clean(el.get_text(" "))
        if not text or NOISE_TEXT_RE.match(text):
            continue
        text = re.sub(r"\s+([,.;:!?»”)])", r"\1", text)
        text = re.sub(r"([«“(])\s+", r"\1", text)
        links = [lk for lk in (_body_link(a) for a in el.find_all("a", href=True)) if lk]
        out.append(Block(kind=BODY_KINDS[el.name], text=text, links=links))
    # texto solto fora de blocos (fragmento só com texto)
    if not out and _clean(root.get_text(" ")) and not root.find(list(BODY_KINDS)):
        out.append(Block(kind="p", text=_clean(root.get_text(" "))))
    return out


def _body_from_payload(contents: list) -> tuple[list[Block], list[Image], list[Embed], dict]:
    """contents[] do payload -> (blocos, imagens do corpo, embeds, estatísticas para o debug)."""
    blocks: list[Block] = []
    images: list[Image] = []
    embeds: list[Embed] = []
    stats: Counter = Counter()
    embed_srcs: list[str] = []
    for el in contents or []:
        if not isinstance(el, dict):
            continue
        t = el.get("type")
        stats[t] += 1
        if t in BODY_CONTENT_TYPES:
            root = BeautifulSoup("<div>" + (el.get("html") or el.get("text") or "") + "</div>", "lxml").div
            blocks.extend(_blocks(root, embeds, embed_srcs, offset=len(blocks)))
        elif t in IMAGE_CONTENT_TYPES:
            img = _image_from_media(el, is_main=False)
            if img:
                images.append(img)
        elif t in RELATED_CONTENT_TYPES:
            continue
        else:
            url = el.get("link") or el.get("url") if isinstance(el.get("link") or el.get("url"), str) else None
            if url and url.startswith("http"):
                embeds.append(Embed(url=_clean_embed_url(url), platform=_platform(url),
                                    text=_clean(el.get("title")), block_index=len(blocks)))
                embed_srcs.append(f"contents[].{t}.link")
            else:
                stats[f"ignorado:{t}"] += 1
    return blocks, images, embeds, {"tipos": dict(stats), "embeds": embed_srcs}


def _trailing_agency(blocks: list[Block]) -> str | None:
    if not blocks:
        return None
    tail = blocks[-1].text[-60:]
    for ag in AGENCIES:
        if re.search(rf"(\(|\bcom |— |- )\s*{re.escape(ag)}\)?\.?\s*$", tail, re.I):
            return ag
    return None


# --- Artigo -------------------------------------------------------------------------------

def _article_content(data: dict, canonical: str | None) -> dict:
    """data.content do componente Article (ou, em fallback, o conteúdo cujo link é o canónico)."""
    for node in _walk(data, lambda o: o.get("type") == "Article" and isinstance(o.get("data"), dict)):
        c = node["data"].get("content")
        if isinstance(c, dict) and c.get("link"):
            return c
    if canonical:
        path = urlsplit(canonical).path
        for o in _walk(data, _is_content):
            if urlsplit(normalize_url(o["link"]) or "").path == path and o.get("contents"):
                return o
    return {}


def parse_article(html: str, url: str | None = None) -> Article:
    soup = BeautifulSoup(html, "lxml")
    art = Article(url=normalize_url(url) if url else None)
    dbg: dict[str, str] = {}
    notes: list[str] = []
    ld = next((d for d in _jsonld(soup) if d.get("@type") in (
        "NewsArticle", "Article", "ReportageNewsArticle", "OpinionNewsArticle", "AnalysisNewsArticle",
        "LiveBlogPosting", "VideoObject")), {})
    data = _initial_data(html)

    # URL / ID / aliases
    canon = soup.find("link", rel="canonical")
    moe = ld.get("mainEntityOfPage")
    moe = moe.get("@id") or moe.get("url") if isinstance(moe, dict) else moe
    for src, val in (("html:link[rel=canonical]", canon.get("href") if canon else None),
                     ("jsonld:mainEntityOfPage", moe), ("meta:og:url", _meta(soup, "og:url"))):
        if val and normalize_url(val):
            art.canonical_url, dbg["canonical_url"] = normalize_url(val), src
            break
    c = _article_content(data, art.canonical_url or art.url)
    if not art.canonical_url and c.get("link"):
        art.canonical_url, dbg["canonical_url"] = normalize_url(c["link"]), "payload:content.link"
    for src, val in (("url canónico", art.canonical_url), ("url pedido", art.url)):
        if extract_id(val):
            art.site_article_id, dbg["site_article_id"] = extract_id(val), f"{src} (hash 8 hex)"
            break
    aliases = [art.url] if art.url and art.url != art.canonical_url else []
    if c.get("link") and normalize_url(c["link"]) != art.canonical_url:
        aliases.append(normalize_url(c["link"]))
    art.aliases = [a for a in dict.fromkeys(aliases) if a]
    if art.aliases:
        dbg["aliases"] = "url pedido / payload:content.link diferentes do canónico"

    # Título e lead
    h1 = soup.select_one(".full-article-header h1, main h1")
    for src, val in (("jsonld:headline", ld.get("headline")), ("payload:content.title", c.get("title")),
                     ("html:h1.title", h1.get_text(" ") if h1 else None), ("meta:og:title", _meta(soup, "og:title"))):
        if _clean(val):
            art.title, dbg["title"] = _clean(val), src
            break
    lead_el = soup.select_one(".g-article-lead")
    for src, val in (("jsonld:description", ld.get("description")), ("payload:content.lead", _html_text(c.get("lead"))),
                     ("html:.g-article-lead", lead_el.get_text(" ") if lead_el else None),
                     ("meta:description", _meta(soup, "description"))):
        if _clean(val):
            art.lead, dbg["lead"] = _clean(val), src
            break

    # Acesso: JSON-LD isAccessibleForFree / meta impresa:locked|acesso / payload exclusive / HTML
    signals = []
    if ld.get("isAccessibleForFree") is not None:
        signals.append(("jsonld:isAccessibleForFree", str(ld["isAccessibleForFree"]).lower() in ("false", "0")))
    if _meta(soup, "impresa:locked"):
        signals.append(("meta:impresa:locked", _meta(soup, "impresa:locked") == "true"))
    if _meta(soup, "impresa:acesso"):
        signals.append(("meta:impresa:acesso", _fold(_meta(soup, "impresa:acesso")) == "fechado"))
    if isinstance(c.get("exclusive"), bool):
        signals.append(("payload:content.exclusive", c["exclusive"]))
    full = soup.select_one("article.full-article")
    if full is not None:
        signals.append(("html:article.full-article.exclusive", "exclusive" in full.get("class", [])))
    blocker = soup.select_one(".article-body-wrapper .g-premium-blocker, .g-premium-blocker")
    if signals:
        premium = any(v for _, v in signals)
        art.access = ACCESS_PREMIUM if premium else ACCESS_FREE
        dbg["access"] = ", ".join(s for s, v in signals if v == premium)
        if _meta(soup, "article:content_tier") == "free" and premium:
            notes.append("meta article:content_tier=free contradiz os outros sinais (ignorada)")

    # Corpo: JSON-LD articleBody (não visto) > payload contents[] > HTML desenhado
    embeds: list[Embed] = []
    body_images: list[Image] = []
    pstats: dict = {}
    if _clean(ld.get("articleBody")):
        art.body = [Block(kind="p", text=t) for t in (_clean(x) for x in ld["articleBody"].split("\n")) if t]
        art.body_source, dbg["body"] = "jsonld", "jsonld:articleBody"
    if not art.body and c.get("contents"):
        art.body, body_images, embeds, pstats = _body_from_payload(c["contents"])
        if art.body:
            art.body_source = "payload"
            dbg["body"] = (f"payload:__INITIAL_DATA__ Article.content.contents[] {pstats['tipos']} "
                           "(HTML -> blocos; PICTURE -> imagens; LINK = 'leia também', fora)")
            if pstats.get("embeds"):
                dbg["embeds"] = "payload contents[].html -> " + "; ".join(pstats["embeds"])
    body_root = soup.select_one(".article-body-wrapper")
    html_blocks: list[Block] = []
    if body_root is not None:
        tmp_embeds: list[Embed] = []
        roots = body_root.select(".full-article-body .CT-html") or [body_root]
        for r in roots:
            html_blocks.extend(_blocks(r, tmp_embeds, [], offset=len(html_blocks)))
        if not art.body and html_blocks:
            art.body, embeds = html_blocks, tmp_embeds
            art.body_source, dbg["body"] = "html", "html:.article-body-wrapper .CT-html"
    n_links = sum(len(b.links) for b in art.body)
    if n_links:
        dbg["links"] = f"{n_links} links inline (a[href] nos blocos; fora: 'leia também', publicidade, lojas de apps)"
    art.embeds = embeds
    if art.body:
        art.word_count = sum(len(b.text.split()) for b in art.body)
        dbg["word_count"] = "contagem do corpo extraído"

    # body_complete / premium
    declared_total = None
    first_item = body_root.select_one(".full-article-body [class*='item-1-']") if body_root is not None else None
    if first_item is not None:
        m = next((re.match(r"item-1-(\d+)$", cl) for cl in first_item.get("class", []) if re.match(r"item-1-\d+$", cl)), None)
        declared_total = int(m.group(1)) if m else None
    html_words = sum(len(b.text.split()) for b in html_blocks)
    n_payload = len([x for x in c.get("contents") or [] if isinstance(x, dict)])
    cdbg = [f"html: {html_words} palavras desenhadas" + (" + bloqueio .g-premium-blocker" if blocker else "")]
    if declared_total is not None:
        cdbg.append(f"html declara {declared_total} elementos (item-1-{declared_total}), payload tem {n_payload}")
    if art.body_source == "jsonld":
        art.body_complete = True
    elif art.body_source == "payload":
        if art.access != ACCESS_PREMIUM and blocker is None:
            art.body_complete = True
        elif not PREMIUM_FULLTEXT_FROM_PAYLOAD:
            art.body_complete = False
            cdbg.append("PREMIUM_FULLTEXT_FROM_PAYLOAD=False")
        elif declared_total is not None:
            art.body_complete = n_payload >= declared_total
        else:
            art.body_complete = (art.word_count or 0) >= PREMIUM_PAYLOAD_MIN_RATIO * max(html_words, 1)
            cdbg.append(f"sem total declarado: rácio de palavras payload/html >= {PREMIUM_PAYLOAD_MIN_RATIO}")
    elif art.body_source == "html":
        art.body_complete = blocker is None and art.access != ACCESS_PREMIUM
    dbg["body_complete"] = "; ".join(cdbg)

    # Imagens: payload mainMedia (+ PICTURE do corpo) > HTML figure > JSON-LD image
    mm = c.get("mainMedia") if isinstance(c.get("mainMedia"), dict) else None
    main_img = _image_from_media(mm, True) if mm and mm.get("type") in IMAGE_CONTENT_TYPES else None
    isrc = "payload:content.mainMedia (caption, credits)" if main_img else None
    if main_img is None:
        fig = soup.select_one(".full-article-header .main-media figure")
        main_img = _image_from_figure(fig, True) if fig else None
        isrc = "html:.main-media figure (.caption, .credits)" if main_img else None
    if main_img is None and ld.get("image"):
        li = ld["image"][0] if isinstance(ld["image"], list) else ld["image"]
        li = li.get("url") if isinstance(li, dict) else li
        if isinstance(li, str):
            main_img, isrc = Image(url=li, is_main=True), "jsonld:image (sem legenda/crédito)"
    if mm and mm.get("type") not in IMAGE_CONTENT_TYPES:
        notes.append(f"mainMedia do tipo {mm.get('type')} (não é imagem)")
    art.images = ([main_img] if main_img else []) + [i for i in body_images if not main_img or i.url != main_img.url]
    if body_images:
        isrc = (isrc + " + " if isrc else "") + "payload:contents[].PICTURE (caption, credits)"
    missing = [i.url for i in art.images if not i.credit_raw]
    if missing:
        isrc = (isrc or "") + " | FALHA: imagem sem crédito na página: " + ", ".join(missing)
    if isrc:
        dbg["images"] = isrc

    # Autores e agências: payload authors[] > JSON-LD author > HTML > meta impresa:author
    if c.get("authors"):
        art.authors, art.agencies, anotes, art.byline_raw = _authors_from_payload(c["authors"])
        dbg["authors"] = "payload:content.authors[] (name, role/profession, link)"
        notes.extend(anotes)
    elif ld.get("author"):
        la = ld["author"] if isinstance(ld["author"], list) else [ld["author"]]
        art.authors, art.agencies, art.byline_raw = _authors_from_names(
            [(a.get("name"), a.get("url")) if isinstance(a, dict) else (str(a), None) for a in la])
        dbg["authors"] = "jsonld:author[]"
    else:
        els = soup.select(".article-signature .author-name a")
        art.authors, art.agencies, art.byline_raw = _authors_from_names([(e.get_text(" "), e.get("href")) for e in els])
        dbg["authors"] = "html:.article-signature .author-name a"
        if not art.authors and _meta(soup, "impresa:author"):
            art.authors, art.agencies, art.byline_raw = _authors_from_names([(_meta(soup, "impresa:author"), None)])
            dbg["authors"] = "meta:impresa:author"
    if not art.authors:
        dbg.pop("authors", None)
    tail = _trailing_agency(art.body)
    if tail and tail not in art.agencies:
        art.agencies.append(tail)
        notes.append(f"agência '{tail}' no fecho do corpo")
    if art.agencies:
        dbg["agencies"] = "assinatura = agência" + (" / fecho do corpo" if tail else "")
    if art.byline_raw:
        dbg["byline_raw"] = dbg.get("authors", "")

    # Datas
    for src, val in (("payload:content.publishedDate", c.get("publishedDate")),
                     ("jsonld:datePublished", ld.get("datePublished")),
                     ("html:time.time-stamp[datetime]", (soup.select_one("time.time-stamp") or {}).get("datetime")
                      if soup.select_one("time.time-stamp") else None)):
        if val and to_utc_iso(val):
            art.published_at, dbg["published_at"] = to_utc_iso(val), f"{src} -> UTC"
            art.published_at_precision, dbg["published_at_precision"] = "datetime", src
            break
    if not art.published_at and _url_date(art.canonical_url):
        art.published_at, art.published_at_precision = _url_date(art.canonical_url), "date"
        dbg["published_at"] = dbg["published_at_precision"] = "url (AAAA-MM-DD)"
    for src, val in (("payload:content.lastModifiedDate", c.get("lastModifiedDate")),
                     ("jsonld:dateModified", ld.get("dateModified"))):
        upd = to_utc_iso(val) if val else None
        if upd:
            if art.published_at_precision == "datetime" and upd <= (art.published_at or ""):
                if upd < (art.published_at or ""):
                    notes.append(f"{src} anterior à publicação: ignorada")
                break
            art.updated_at, dbg["updated_at"] = upd, f"{src} -> UTC"
            break

    # Secção, tags, tipo
    mc = c.get("mainCategory") if isinstance(c.get("mainCategory"), dict) else {}
    cat_el = soup.select_one(".full-article-header .category a")
    for src, val in (("payload:content.mainCategory.name", mc.get("name")), ("meta:impresa:category", _meta(soup, "impresa:category")),
                     ("html:.category a", cat_el.get_text(" ") if cat_el else None)):
        if _clean(val):
            art.section, dbg["section"] = _clean(val), src
            break
    category_path = (mc.get("path") or "").strip("/") or _url_category(art.canonical_url)
    kw = ld.get("keywords")
    kws = kw if isinstance(kw, list) else re.split(r"\s*,\s*", kw or "")
    seen: set[str] = set()
    art.tags = [t for t in (_clean(k) for k in kws) if t and not (_fold(t) in seen or seen.add(_fold(t)))]
    if art.tags:
        dbg["tags"] = "jsonld:keywords"
    full_at = next((cl[3:] for cl in (full.get("class", []) if full is not None else []) if cl.startswith("AT-")), None)
    at = c.get("articleType") or _meta(soup, "impresa:articleType") or full_at
    label_el = soup.select_one(".full-article-header .pre-title, .full-article-header .status")
    art.piece_type, art.piece_type_raw, psrc = _piece_type(
        at, category_path, [c.get("preTitle"), label_el.get_text(" ") if label_el else None])
    if art.piece_type:
        dbg["piece_type"] = psrc
    if art.piece_type_raw:
        dbg["piece_type_raw"] = ("payload:content.articleType" if c.get("articleType") else
                                 "meta:impresa:articleType" if _meta(soup, "impresa:articleType") else
                                 "html:article.full-article classe AT-*")

    # Âmbito
    sigs = [a.name for a in art.authors]
    reason = out_of_scope_reason(art.canonical_url or art.url, at, c.get("type") or _meta(soup, "impresa:type"),
                                 c.get("sponsored"), sigs)
    if not reason and full is not None:
        reason = _card_reason([cl for cl in full.get("class", []) if cl.startswith("AT-")])
    if not reason and ld.get("@type") == "LiveBlogPosting":
        reason = "live:jsonld LiveBlogPosting"
    if reason:
        art.out_of_scope, dbg["out_of_scope"] = reason.split(":")[0], reason
    elif art.access == ACCESS_PREMIUM and not art.body_complete:
        art.out_of_scope = OUT_OF_SCOPE_PREMIUM
        dbg["out_of_scope"] = f"premium sem texto integral ({art.word_count or 0} palavras extraídas, {art.body_source})"
        art.body, art.embeds, art.word_count = [], [], None
        art.body_complete = False

    # site_meta
    summary = c.get("summary") if isinstance(c.get("summary"), dict) else {}
    meta = {
        "uuid": _meta(soup, "impresa:id") or c.get("uuid"),
        "code": c.get("code"),
        "article_type": at,
        "content_type": c.get("type") or _meta(soup, "impresa:type"),
        "category_code": mc.get("code"),
        "category_path": category_path,
        "all_categories": (_meta(soup, "impresa:allCategories") or "").split(",") if _meta(soup, "impresa:allCategories") else None,
        "brand": _brand(category_path),
        "edition": "semanario" if _fold(at).startswith("semanario") else None,
        "exclusive": c.get("exclusive"),
        "locked": _meta(soup, "impresa:locked"),
        "acesso": _meta(soup, "impresa:acesso"),
        "content_tier": _meta(soup, "article:content_tier"),
        "sponsored": c.get("sponsored"),
        "alternative_headline": _clean(ld.get("alternativeHeadline") or c.get("headlineTitle")),
        "summary": _clean(summary.get("content")),
        "summary_type": summary.get("type"),
        "payload_contents": pstats.get("tipos"),
    }
    art.site_meta = {k: v for k, v in meta.items() if v not in (None, "", [], {})}
    if notes:
        dbg["notas"] = "; ".join(notes)
    art.extraction_debug = dbg
    return art


# --- Runner -------------------------------------------------------------------------------

def _main(argv: list[str]) -> int:
    if len(argv) < 2:
        print("uso: python3 -m parsers.expresso <homepage.html> <artigo.html> [sitemap_ou_feed.xml ...] [--out out_dir]",
              file=sys.stderr)
        return 2
    out_dir = None
    if "--out" in argv:
        i = argv.index("--out")
        out_dir, argv = Path(argv[i + 1]), argv[:i] + argv[i + 2:]
    home_path, art_path = Path(argv[0]), Path(argv[1])
    xml_paths = [Path(a) for a in argv[2:]]
    out_dir = out_dir or Path(__file__).resolve().parents[2] / "sites" / "out"
    out_dir.mkdir(parents=True, exist_ok=True)

    home = home_path.read_text(encoding="utf-8")
    all_items = parse_homepage(home, include_excluded=True)
    items = [i for i in all_items if not i.excluded_reason]
    excluded = [i for i in all_items if i.excluded_reason]
    article = parse_article(art_path.read_text(encoding="utf-8"))

    (out_dir / f"{SITE}_homepage.json").write_text(
        json.dumps([i.to_dict() for i in items], ensure_ascii=False, indent=2), encoding="utf-8")
    (out_dir / f"{SITE}_homepage_excluded.json").write_text(
        json.dumps([i.to_dict() for i in excluded], ensure_ascii=False, indent=2), encoding="utf-8")
    (out_dir / f"{SITE}_article.json").write_text(
        json.dumps(article.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"Homepage: {len(items)} artigos no âmbito ({len(excluded)} excluídos: "
          f"{dict(Counter(i.excluded_reason.split(':')[0] for i in excluded))}); "
          f"premium: {sum(i.access == ACCESS_PREMIUM for i in items)}")
    for i in items[:10]:
        who = ", ".join(a.name for a in i.authors) or "-"
        print(f"  #{i.rank:<3} [{i.site_article_id}] {i.zone or '-':<12} {(i.section or '-')[:12]:<12} "
              f"{i.access or '-':<7} {i.piece_type or '-':<8} {i.published_at or '-':<25} {who[:22]:<22} {i.title}")
    print("\nArtigo:")
    print(f"  título:      {article.title}")
    print(f"  id:          {article.site_article_id}   aliases: {len(article.aliases)}")
    print(f"  autores:     {', '.join(a.name for a in article.authors) or '-'}   agências: {article.agencies}")
    print(f"  publicado:   {article.published_at}   actualizado: {article.updated_at}")
    print(f"  secção:      {article.section}  | tipo: {article.piece_type} ({article.piece_type_raw})"
          f"  | acesso: {article.access}")
    print(f"  corpo:       {len(article.body)} blocos, {article.word_count} palavras, "
          f"completo={article.body_complete}, fonte={article.body_source}")
    print(f"  imagens:     {[(i.photographers, i.agency, i.is_main) for i in article.images]}")
    print(f"  fora de âmbito: {article.out_of_scope}")
    for xp in xml_paths:
        raw = xp.read_bytes()
        head = raw[:3000]
        if b"<sitemapindex" in head:
            children = parse_sitemap_index(raw)
            print(f"\nÍndice {xp.name}: {len(children)} sitemaps")
            continue
        fn = parse_feed if (b"<rss" in head or b"<feed" in head) else parse_sitemap
        all_x = fn(raw, include_excluded=True)
        kept = [i for i in all_x if not i.excluded_reason]
        out = out_dir / f"{SITE}_{xp.stem.removeprefix(SITE + '_')}.json"
        out.write_text(json.dumps([i.to_dict() for i in all_x], ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"\n{fn.__name__} {xp.name}: {len(kept)} no âmbito, {len(all_x) - len(kept)} excluídos -> {out}")
    print(f"\nEscrito em {out_dir}/{SITE}_homepage.json, _homepage_excluded.json e _article.json")
    return 0


if __name__ == "__main__":
    sys.exit(_main(sys.argv[1:]))
