"""Web tools raise transient failures so ToolRetryMiddleware retries them; permanent ones are text."""

import httpx
import pytest
from langchain_core.messages import AIMessage, ToolMessage
from langgraph.checkpoint.memory import InMemorySaver

from sophie_code.cli import run_once
from sophie_code.core.agent import build_agent
from sophie_code.tools import web

from .conftest import scripted


def _search_turn(settings, workspace):
    llm = scripted(
        AIMessage(content="", tool_calls=[{"name": "web_search", "id": "w1", "args": {"query": "spx"}}]),
        AIMessage(content="searched"),
    )
    agent = build_agent(settings, cwd=workspace, checkpointer=InMemorySaver(), llm=llm)
    assert run_once(agent, "search", auto_approve=False, quiet=True) == 0
    tid = next(iter(agent.graph.checkpointer.storage))
    msgs = agent.graph.get_state({"configurable": {"thread_id": tid}}).values["messages"]
    return [m.content for m in msgs if isinstance(m, ToolMessage)][0]


def _backend(monkeypatch, *outcomes):
    calls = []

    def fn(query, n, key):
        out = outcomes[len(calls)]
        calls.append(query)
        if isinstance(out, Exception):
            raise out
        return out

    monkeypatch.setattr(web, "_pick_backend", lambda: ("fake", fn, None))
    return calls


def _status(code):
    req = httpx.Request("GET", "https://search.example/q")
    return httpx.HTTPStatusError(f"{code}", request=req, response=httpx.Response(code, request=req))


def test_a_network_blip_is_retried(settings, workspace, monkeypatch):
    monkeypatch.setenv("SOPHIE_OPEN_ERRORS", "0")
    calls = _backend(monkeypatch, httpx.ConnectError("reset"), [("SPX", "https://x", "index")])
    assert "1. SPX" in _search_turn(settings, workspace) and len(calls) == 2


def test_a_503_is_retried_and_a_404_is_not(settings, workspace, monkeypatch):
    monkeypatch.setenv("SOPHIE_OPEN_ERRORS", "0")
    calls = _backend(monkeypatch, _status(503), [("SPX", "https://x", "index")])
    assert "1. SPX" in _search_turn(settings, workspace) and len(calls) == 2
    calls = _backend(monkeypatch, _status(404))
    assert "HTTP 404" in _search_turn(settings, workspace) and len(calls) == 1


def test_fetch_refuses_binary_without_downloading_it(monkeypatch):
    def handler(request):
        return httpx.Response(200, headers={"content-type": "application/zip", "content-length": "999999999"},
                              content=b"PK")

    client = httpx.Client(transport=httpx.MockTransport(handler))
    monkeypatch.setattr(httpx, "stream", lambda method, url, verify, **kw: client.stream(method, url, **kw))
    out = web.web_fetch.invoke({"url": "https://example.com/big.zip"})
    assert "application/zip" in out and "999999999 bytes" in out and "not text" in out


def test_fetch_accepts_upper_case_content_types(monkeypatch):
    client = httpx.Client(transport=httpx.MockTransport(
        lambda request: httpx.Response(200, headers={"Content-Type": "TEXT/HTML; charset=UTF-8"},
                                       content=b"<html><body><p>Hello</p></body></html>")))
    monkeypatch.setattr(httpx, "stream", lambda method, url, verify, **kw: client.stream(method, url, **kw))
    out = web.web_fetch.invoke({"url": "https://example.com/"})
    assert "Hello" in out and "not text" not in out


def test_pages_are_checked_against_the_operating_systems_certificates(monkeypatch):
    import ssl

    import truststore

    monkeypatch.delenv("SSL_CERT_FILE", raising=False)
    monkeypatch.delenv("SSL_CERT_DIR", raising=False)
    seen = []
    client = httpx.Client(transport=httpx.MockTransport(
        lambda request: httpx.Response(200, headers={"content-type": "text/plain"}, content=b"ok")))

    def stream(method, url, verify, **kw):
        seen.append(verify)
        return client.stream(method, url, **kw)

    monkeypatch.setattr(httpx, "stream", stream)
    assert "ok" in web.web_fetch.invoke({"url": "https://example.com/"})
    assert isinstance(seen[0], truststore.SSLContext)
    assert seen[0].verify_mode == ssl.CERT_REQUIRED and seen[0].check_hostname  # never switched off
    monkeypatch.setenv("SSL_CERT_FILE", "company.pem")   # the user's own list wins: httpx reads it
    web.web_fetch.invoke({"url": "https://example.com/"})
    assert seen[1] is True


def _refuse(monkeypatch, message):
    def handler(request):
        raise httpx.ConnectError(message)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    monkeypatch.setattr(httpx, "stream", lambda method, url, verify, **kw: client.stream(method, url, **kw))


def test_a_bad_certificate_is_an_answer_not_a_crash(monkeypatch, tmp_path):
    _refuse(monkeypatch, "[SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed: unable to get local issuer")
    out = web.web_fetch.invoke({"url": "https://example.com/a"})
    assert out.startswith("error: the certificate of example.com") and "another source" in out
    with pytest.raises(web.DownloadError, match="certificate of example.com.*another copy"):
        web.download("https://example.com/a.pdf", tmp_path / "a.pdf")
    assert not list(tmp_path.iterdir())


def test_other_connection_errors_still_raise_so_they_are_retried(monkeypatch, tmp_path):
    _refuse(monkeypatch, "connection refused")
    with pytest.raises(httpx.ConnectError):
        web.download("https://example.com/a.pdf", tmp_path / "a.pdf")
