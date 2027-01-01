"""Vercel AI Gateway and its Token Pass: the key, the request, the list, what is left, and a used-up pass."""

import httpx
import pytest

from sophie_code.config import Settings
from sophie_code.core.errors import needs_user, transient
from sophie_code.models import build_model, catalog, providers, resolve

FLASH = "deepseek/deepseek-v4.1-flash"
MODELS = {
    FLASH: {"id": FLASH, "type": "language", "tags": ["tool-use", "reasoning"], "context_window": 900_000,
            "pricing": {"input": "0.00000015", "output": "0.0000006"}},
    "zai/glm-5.3": {"id": "zai/glm-5.3", "type": "language", "tags": ["tool-use"], "context_window": 200_000,
                    "reasoning_options": [{"type": "toggle"}], "pricing": {"input": "0.0000014", "output": "0.0000044"}},
    "openai/big": {"id": "openai/big", "type": "language", "tags": ["tool-use"], "context_window": 400_000,
                   "reasoning_options": [{"type": "effort", "values": ["low", "high"]}]},
    "openai/embed": {"id": "openai/embed", "type": "embedding"},
}


@pytest.fixture(autouse=True)
def gateway(monkeypatch):
    for k in ("SOPHIE_API_KEY", "SOPHIE_BASE_URL", "VERCEL_AI_GATEWAY_API_KEY", "AI_GATEWAY_API_KEY", "VERCEL_OIDC_TOKEN", "SOPHIE_MODELS"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(providers, "vercel_catalog", lambda url=providers.VERCEL_URL: MODELS)


def test_the_key_and_where_it_goes(monkeypatch):
    s = Settings(provider="token-pass", model=FLASH)
    with pytest.raises(RuntimeError, match="VERCEL_AI_GATEWAY_API_KEY"):
        build_model(s)
    monkeypatch.setenv("VERCEL_OIDC_TOKEN", "oidc")
    assert build_model(s).openai_api_key.get_secret_value() == "oidc"
    monkeypatch.setenv("AI_GATEWAY_API_KEY", "key")
    llm = build_model(s)
    assert llm.openai_api_key.get_secret_value() == "key" and str(llm.openai_api_base) == "https://ai-gateway.vercel.sh/v1"
    monkeypatch.setenv("VERCEL_AI_GATEWAY_API_KEY", "own")  # SOPHIE's own name comes first
    assert build_model(s).openai_api_key.get_secret_value() == "own"
    assert resolve("ai-gateway").name == "vercel" and llm.profile["max_input_tokens"] == 900_000
    assert build_model(s.with_(model="zai/unlisted")).profile["max_input_tokens"] == 128_000


def test_thinking_goes_in_the_gateways_own_shape():
    def sent(model, **kw):
        return build_model(Settings(provider="vercel", api_key="k", model=model, **kw))._get_request_payload("hi")

    on = sent(FLASH, think=True, effort="")
    assert on["extra_body"] == {"reasoning": {"effort": "high"}} and "temperature" not in on
    assert sent(FLASH, think=True, effort="max")["extra_body"] == {"reasoning": {"effort": "max"}}
    assert sent(FLASH, think=False)["extra_body"] == {"reasoning": {"enabled": False}}
    assert not sent("zai/glm-5.3", think=True).get("extra_body")
    assert sent("zai/glm-5.3", think=False)["extra_body"] == {"reasoning": {"enabled": False}}
    assert not sent("openai/big", think=False).get("extra_body")   # it cannot stop: asking could fail


def test_a_real_request_carries_the_token_and_brings_back_the_thinking():
    """Through a local stand-in server: what is sent, and the gateway's `reasoning` field in the answer."""
    import json
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer

    seen = {}

    class Gateway(BaseHTTPRequestHandler):
        def do_POST(self):
            seen.update(path=self.path, auth=self.headers["Authorization"],
                        body=json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            chunks = [{"reasoning": "hm"}, {"content": "hello"}]
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            for d in chunks:
                c = {"id": "gen_1", "object": "chat.completion.chunk", "created": 1, "model": FLASH,
                     "choices": [{"index": 0, "delta": d, "finish_reason": None}]}
                self.wfile.write(f"data: {json.dumps(c)}\n\n".encode())
            self.wfile.write(b"data: [DONE]\n\n")

        def log_message(self, *a):
            pass

    server = HTTPServer(("127.0.0.1", 0), Gateway)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        s = Settings(provider="vercel", model=FLASH, api_key="secret", base_url=f"http://127.0.0.1:{server.server_port}/v1")
        out = list(build_model(s).stream("hi"))
    finally:
        server.shutdown()
        server.server_close()
    assert seen["path"] == "/v1/chat/completions" and seen["auth"] == "Bearer secret"
    assert seen["body"]["model"] == FLASH and seen["body"]["reasoning"] == {"effort": "high"}
    assert "".join(str(c.content) for c in out) == "hello"
    assert "".join(c.additional_kwargs.get("reasoning_content", "") for c in out) == "hm"


def test_the_list_has_the_pass_models_first(monkeypatch, settings):
    assert catalog._vercel(settings, False) == []          # no key, nothing listed
    monkeypatch.setenv("AI_GATEWAY_API_KEY", "key")
    short = catalog._vercel(settings, False)
    assert [(c.model, c.price) for c in short] == [(FLASH, "Token Pass, else $0.15 / $0.6"),
                                                   ("zai/glm-5.3", "Token Pass, else $1.4 / $4.4")]
    assert [c.model for c in catalog._vercel(settings, True)] == [FLASH, "zai/glm-5.3", "openai/big"]
    assert [c.model for c in catalog._vercel(settings.with_(featured_models="openai/big"), False)][-1] == "openai/big"
    monkeypatch.setattr(providers, "vercel_catalog", lambda url=providers.VERCEL_URL: {})   # unreadable
    offline = catalog._vercel(settings, False)
    assert [c.model for c in offline] == list(providers.TOKEN_PASS_MODELS) and offline[0].window == 1_000_000


@pytest.mark.parametrize("body, status, expected", [
    ({"balance": "95.50", "token_pass": {"remaining": "12.34", "resets_at": "2026-12-01T00:00:00.000Z",
      "window": {"limit": "4.00", "used": "1.25", "resets_at": "2026-11-15T17:00:00.000Z"}}}, 200,
     "Vercel: Token Pass $12.34 left, resets 2026-12-01 · 5-hour window $1.25 of $4.00 used, resets 17:00 UTC"
     " · other gateway credits $95.50"),
    ({"balance": "0", "token_pass": {"remaining": None, "resets_at": "2026-12-01T00:00:00.000Z", "window": None}}, 200,
     "Vercel: Token Pass unknown left, resets 2026-12-01 · other gateway credits $0.00"),
    ({"balance": "5", "token_pass": None}, 200, "Vercel: no active Token Pass · other gateway credits $5.00"),
    ({"error": {"message": "no"}}, 401, ""),
    (["odd"], 200, ""),
])
def test_what_is_left(monkeypatch, settings, body, status, expected):
    asked = []

    def get(url, **kw):
        asked.append((url, kw["headers"]["Authorization"]))
        return httpx.Response(status, json=body)

    monkeypatch.setattr(httpx, "get", get)
    assert catalog.credits_line(settings) == "" and asked == []
    monkeypatch.setenv("AI_GATEWAY_API_KEY", "key")
    assert catalog.credits_line(settings) == expected
    assert asked == [("https://ai-gateway.vercel.sh/v1/credits", "Bearer key")]


@pytest.mark.parametrize("message", [
    "Your Vercel Token Pass credits are used up until your next billing cycle.",
    "Your Vercel Token Pass 5-hour limit is used up. It resets at 17:00 UTC.",
    "This API key is scoped to Vercel Token Pass and can only be used with Token Pass models.",
])
def test_a_used_up_pass_is_for_the_user_and_not_retried(message):
    class RateLimitError(Exception):
        status_code = 429

    exc = RateLimitError(f"Error code: 429 - {{'error': {{'message': '{message}'}}}}")
    assert message in needs_user(exc) and "/model" in needs_user(exc) and not transient(exc)


def test_a_helper_on_the_gateway_keeps_the_slash_in_its_model(monkeypatch, settings):
    from sophie_code.models import helper

    monkeypatch.setenv("AI_GATEWAY_API_KEY", "key")
    for choice, label in ((f"vercel:{FLASH}", f"vercel/{FLASH}"), (f"vercel/{FLASH}", f"vercel/{FLASH}"),
                          ("llamacpp/qwen3:8b", "llamacpp/qwen3:8b (local)")):
        assert helper.resolve_helper(settings.with_(helper=choice), object()).label == label
