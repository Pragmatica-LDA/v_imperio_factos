"""Leituras pelo proxy (Site.fetch_via = "proxy"): tradução da resposta da API lab/fetch para HttpResult."""

import httpx
import pytest

from crawl import http


def client_for(status: int, body) -> httpx.Client:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["Authorization"] == "Token t0k"
        return httpx.Response(status, json=body) if not isinstance(body, str) else httpx.Response(status, text=body)
    return httpx.Client(transport=httpx.MockTransport(handler))


@pytest.fixture(autouse=True)
def proxy_settings(settings):
    settings.FETCH_PROXY_URL = "https://proxy.test/api/v1/lab/fetch"
    settings.FETCH_PROXY_TOKEN = "t0k"


def session(status_code, html="", **meta):
    return {"session": {"status_code": status_code, "html_content": html, "success": status_code == 200,
                        "fetch_metadata": {"proxy_provider": "Decodo", "cost_eur": "0.0002", **meta}}}


@pytest.mark.django_db
def test_200_devolve_html_e_meta():
    res = http.get_via_proxy("https://site.pt/a", client=client_for(200, session(200, "<html>ok</html>")))
    assert (res.status, res.text, res.via, res.final_url) == (200, "<html>ok</html>", "proxy", "https://site.pt/a")
    assert res.meta["cost_eur"] == "0.0002"
    assert http.failure_kind(res) is None


@pytest.mark.django_db
def test_404_do_site_vem_no_envelope_502():
    body = {**session(404), "error": "Fetch falhou: HTTP 404"}
    res = http.get_via_proxy("https://site.pt/x", client=client_for(502, body))
    assert res.status == 404 and res.error_kind is None
    assert http.failure_kind(res) is None   # 404 é dado editorial (apagada), não falha técnica


@pytest.mark.django_db
def test_403_do_site_e_falha_tecnica():
    res = http.get_via_proxy("https://site.pt/x", client=client_for(502, session(403)))
    assert http.failure_kind(res) == "http_403"


@pytest.mark.django_db
@pytest.mark.parametrize("status,body", [(403, {"detail": "Invalid token."}), (429, {"detail": "Throttled"}),
                                         (500, "<html>erro</html>")])
def test_erros_do_proprio_proxy_sao_falhas_de_rede(status, body):
    """Um 403/429 do proxy (token, limites) não pode passar por 403 do site."""
    res = http.get_via_proxy("https://site.pt/x", client=client_for(status, body))
    assert res.status is None and res.error_kind == "network" and res.error.startswith("proxy:")
    assert http.failure_kind(res) == "network"


@pytest.mark.django_db
def test_sem_token_nao_faz_pedido(settings):
    settings.FETCH_PROXY_TOKEN = ""
    res = http.get_via_proxy("https://site.pt/x", client=client_for(200, session(200, "x")))
    assert res.error_kind == "network" and "FETCH_PROXY_TOKEN" in res.error


@pytest.mark.django_db
def test_get_escolhe_o_caminho_pelo_site(monkeypatch):
    called = []
    monkeypatch.setattr(http, "get_via_proxy", lambda url: called.append(url) or http.HttpResult(url=url, via="proxy"))

    class S:
        fetch_via = "proxy"

    assert http.get("https://site.pt/a", site=S()).via == "proxy" and called == ["https://site.pt/a"]
