"""Cliente HTTP do crawl. Segue redirects à mão para guardar a cadeia (301 vs 302 importa nas versões).

Sites com `fetch_via = "proxy"` passam pela API lab/fetch (FETCH_PROXY_URL). O proxy segue os redirects sozinho e não
devolve a cadeia nem o URL final: nesses sites perde-se a detecção de apagamento por redirect e o registo de URLs novos
por 301 (404/410 continuam a contar)."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from urllib.parse import urljoin

import httpx

from django.conf import settings

from core import parameters

MAX_REDIRECTS = 5


@dataclass
class HttpResult:
    url: str
    status: int | None = None
    final_url: str = ""
    text: str = ""
    chain: list[dict] = field(default_factory=list)   # [{"status": 301, "url": "...", "location": "..."}]
    duration_ms: int = 0
    error_kind: str | None = None   # timeout | network | too_large
    error: str = ""
    via: str = "direct"             # direct | proxy
    meta: dict = field(default_factory=dict)   # proxy: custo, bytes, user agent… (não vai para a BD)

    @property
    def permanent_redirect(self) -> bool:
        return any(h["status"] in (301, 308) for h in self.chain)


def _headers() -> dict:
    return {
        "User-Agent": parameters.get("crawl.user_agent"),
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "pt-PT,pt;q=0.9",
    }


def get(url: str, client: httpx.Client | None = None, site=None) -> HttpResult:
    if site is not None and getattr(site, "fetch_via", "direct") == "proxy":
        return get_via_proxy(url)
    timeout = float(parameters.get("crawl.timeout_s"))
    max_bytes = int(parameters.get("crawl.max_bytes"))
    own = client is None
    client = client or httpx.Client(headers=_headers(), timeout=timeout, follow_redirects=False)
    res = HttpResult(url=url)
    started = time.monotonic()
    current = url
    try:
        for _ in range(MAX_REDIRECTS + 1):
            resp = client.get(current)
            if resp.status_code in (301, 302, 303, 307, 308) and resp.headers.get("location"):
                nxt = urljoin(current, resp.headers["location"])
                res.chain.append({"status": resp.status_code, "url": current, "location": nxt})
                current = nxt
                continue
            res.status = resp.status_code
            res.final_url = str(resp.url)
            if len(resp.content) > max_bytes:
                res.error_kind, res.error = "too_large", f"{len(resp.content)} bytes"
            else:
                res.text = resp.text
            break
        else:
            res.error_kind, res.error = "network", "demasiados redirects"
    except httpx.TimeoutException as exc:
        res.error_kind, res.error = "timeout", str(exc) or "timeout"
    except httpx.HTTPError as exc:
        res.error_kind, res.error = "network", f"{type(exc).__name__}: {exc}"
    finally:
        res.duration_ms = int((time.monotonic() - started) * 1000)
        if own:
            client.close()
    return res


def get_via_proxy(url: str, client: httpx.Client | None = None) -> HttpResult:
    """Leitura pela API lab/fetch. O status do site vem em `session.status_code`; o envelope responde 502 quando o
    site falha (404 incluído). Erros do próprio proxy (auth, limites, indisponível) são falhas de rede, nunca 403."""
    res = HttpResult(url=url, via="proxy", final_url=url)
    if not settings.FETCH_PROXY_TOKEN:
        res.error_kind, res.error = "network", "proxy: FETCH_PROXY_TOKEN vazio"
        return res
    own = client is None
    client = client or httpx.Client(timeout=float(parameters.get("crawl.proxy_timeout_s")))
    started = time.monotonic()
    try:
        resp = client.post(settings.FETCH_PROXY_URL, json={"url": url},
                           headers={"Authorization": f"Token {settings.FETCH_PROXY_TOKEN}"})
        try:
            body = resp.json()
        except ValueError:
            body = {}
        session = body.get("session") if isinstance(body, dict) else None
        if not isinstance(session, dict) or session.get("status_code") is None:
            detail = (body.get("error") or body.get("detail")) if isinstance(body, dict) else None
            res.error_kind, res.error = "network", f"proxy: HTTP {resp.status_code} {detail or resp.text[:200]}"
            return res
        res.status = int(session["status_code"])
        meta = session.get("fetch_metadata") or {}
        res.meta = {k: meta.get(k) for k in ("proxy_provider", "user_agent", "wire_bytes", "cost_eur")
                    if meta.get(k) is not None}
        html = session.get("html_content") or ""
        if len(html.encode()) > int(parameters.get("crawl.max_bytes")):
            res.error_kind, res.error = "too_large", f"{len(html.encode())} bytes"
        else:
            res.text = html
        if res.status != 200 and body.get("error"):
            res.error = body["error"]
    except httpx.TimeoutException as exc:
        res.error_kind, res.error = "timeout", f"proxy: {exc or 'timeout'}"
    except httpx.HTTPError as exc:
        res.error_kind, res.error = "network", f"proxy: {type(exc).__name__}: {exc}"
    finally:
        res.duration_ms = int((time.monotonic() - started) * 1000)
        if own:
            client.close()
    return res


def failure_kind(res: HttpResult) -> str | None:
    """Tipo de falha técnica, ou None se a resposta tem significado editorial (200, 404, 410)."""
    if res.error_kind:
        return "timeout" if res.error_kind == "timeout" else "network"
    if res.status is None:
        return "network"
    if res.status >= 500:
        return "http_5xx"
    if res.status == 403:
        return "http_403"
    if res.status == 429:
        return "http_429"
    if res.status in (200, 404, 410):
        return None
    return "http_other"
