"""The helper model (models/helper.py) and per-model context windows (models/registry.py). Offline:
the local server probe and model builds are faked."""

from __future__ import annotations

import pytest
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.outputs import ChatGeneration, ChatResult

from sophie_code.models import helper as helper_mod
from sophie_code.models.helper import Helper, char_budget, resolve_helper, short_model_name
from sophie_code.models.registry import build_model, known_window

from .conftest import scripted


SEEN: list = []  # (tag, last message) of every call to a Fake


class Fake(BaseChatModel):
    """A chat model that answers `reply`, or raises when `fail`; remembers what it was asked."""
    reply: str = "ok"
    fail: bool = False
    tag: str = ""

    @property
    def _llm_type(self) -> str:
        return "fake"

    def _generate(self, messages, stop=None, run_manager=None, **kw):
        SEEN.append((self.tag, messages[-1].content))
        if self.fail:
            raise ConnectionError("local server went away")
        return ChatResult(generations=[ChatGeneration(message=AIMessage(content=self.reply))])


def test_known_windows_and_override(settings):
    assert known_window("deepseek", "deepseek-chat") == 128_000
    assert known_window("deepseek", "deepseek-v4-pro") == 1_000_000
    assert known_window("DeepSeek", "deepseek-something-new") == 128_000  # family default, conservative
    assert known_window("anthropic", "whatever") is None
    local = build_model(settings.with_(num_ctx=65536))
    assert local.profile["max_input_tokens"] == 65536
    assert build_model(settings.with_(context_window=50_000)).profile["max_input_tokens"] == 50_000


def test_char_budget_fits_the_window():
    assert char_budget(None, 24000) == 24000
    assert char_budget(8192, 24000) == 12288           # half of 8k tokens at 3 chars a token
    assert char_budget(1_000_000, 24000) == 24000      # capped
    assert char_budget(100, 24000) == 2000             # never absurdly small


def test_short_model_name():
    assert short_model_name(r"C:\models\Qwen4-35B-A3B-UD-IQ3_S-00001-of-00002.gguf") == "qwen4-35b-a3b-ud-iq3_s"
    assert short_model_name("qwen4") == "qwen4"


def _builds(monkeypatch, fail_local=False):
    built = []

    def fake_build(s):
        built.append((s.provider, s.model, s.think))
        m = Fake(tag=s.provider, fail=fail_local and s.provider == "llamacpp", reply=f"from {s.provider}")
        m.profile = {"max_input_tokens": 32768 if s.provider == "llamacpp" else 128000}
        return m

    monkeypatch.setattr(helper_mod, "build_model", fake_build)
    return built


def test_auto_uses_the_free_local_server_for_a_hosted_main_model(monkeypatch, settings):
    built = _builds(monkeypatch)
    monkeypatch.setattr(helper_mod, "local_model_id", lambda url: "qwen4")
    s = settings.with_(provider="deepseek", model="deepseek-chat")
    h = resolve_helper(s, Fake(tag="main"))
    assert h.separate and h.window == 32768 and h.label == "llamacpp/qwen4 (local)"
    assert ("llamacpp", "qwen4", False) in built        # thinking off on the helper
    assert h.llm.invoke("hi").content == "from llamacpp"


def test_auto_falls_back_to_the_main_model_when_no_local_server(monkeypatch, settings):
    built = _builds(monkeypatch)
    monkeypatch.setattr(helper_mod, "local_model_id", lambda url: None)
    h = resolve_helper(settings.with_(provider="deepseek", model="deepseek-chat"), Fake(tag="main"))
    assert not h.separate and "no local server" in h.label and built == [("deepseek", "deepseek-chat", False)]


def test_a_local_main_model_is_its_own_helper_and_main_forces_it(monkeypatch, settings):
    built = _builds(monkeypatch)
    probes = []
    monkeypatch.setattr(helper_mod, "local_model_id", lambda url: probes.append(url) or "x")
    h = resolve_helper(settings, Fake())                  # llamacpp main: no probe, no second model
    assert not h.separate and probes == [] and built == [("llamacpp", settings.model, False)]
    h = resolve_helper(settings.with_(provider="deepseek", model="deepseek-chat", helper="main"), Fake())
    assert not h.separate and probes == []


def test_explicit_helper_and_its_fallback(monkeypatch, settings):
    _builds(monkeypatch, fail_local=True)
    SEEN.clear()
    h = resolve_helper(settings.with_(provider="deepseek", model="deepseek-chat", helper="llamacpp:qwen4"), Fake())
    assert h.separate and h.label == "llamacpp/qwen4 (local)"
    assert h.llm.invoke("title please").content == "from deepseek"   # local failed: the main model answered
    assert [t for t, _ in SEEN] == ["llamacpp", "deepseek"]
    with pytest.raises(ValueError):
        resolve_helper(settings.with_(provider="deepseek", helper="qwen4"), Fake())


def test_injected_model_is_the_helper(settings, workspace):
    from langgraph.checkpoint.memory import InMemorySaver

    from sophie_code.core.agent import build_agent

    llm = scripted(AIMessage(content="x"))
    agent = build_agent(settings.with_(provider="deepseek"), cwd=workspace, checkpointer=InMemorySaver(), llm=llm)
    assert agent.title_llm is llm and not agent.helper.separate


def test_summaries_go_to_a_separate_helper(monkeypatch, settings, workspace):
    from langgraph.checkpoint.memory import InMemorySaver

    from sophie_code.core import agent as agent_mod

    main = Fake(tag="main")
    main.profile = {"max_input_tokens": 128000}
    side = Fake(tag="helper", reply="the summary")
    side.profile = {"max_input_tokens": 32768}
    helper = Helper(side, 32768, "llamacpp/qwen4 (local)", True, side)
    monkeypatch.setattr(agent_mod, "build_model", lambda s: main)
    monkeypatch.setattr(helper_mod, "resolve_helper", lambda s, llm, injected=False: helper)
    agent = agent_mod.build_agent(settings.with_(provider="deepseek", model="deepseek-chat"), cwd=workspace,
                                  checkpointer=InMemorySaver())
    assert agent.helper is helper and agent.title_llm is side
    [mw] = agent_mod.helper_summarization(main, helper, backend=None)
    assert mw.name == "SummarizationMiddleware"
    assert mw.model is main                                        # the main window decides when
    SEEN.clear()
    assert mw._create_summary([HumanMessage(content="we fixed the parser"), AIMessage(content="done")]) == "the summary"
    assert [t for t, _ in SEEN] == ["helper"] and "we fixed the parser" in SEEN[0][1]
    assert agent_mod.helper_summarization(main, Helper(main, None, "", False, main), None) == []


def test_opencode_zen_provider(monkeypatch, settings, tmp_path):
    from sophie_code.models import providers

    providers.zen_catalog.cache_clear()
    monkeypatch.setattr(providers, "zen_catalog", lambda url=providers.ZEN_URL: {
        "flint-v1.1-free": {"id": "flint-v1.1-free", "limit": {"context": 262144},
                            "cost": {"text": {"input": {"price": 0}, "output": {"price": 0}}}},
        "big": {"id": "big", "limit": {"context": 1050000, "input": 922000},
                "cost": {"text": {"input": {"price": 8}, "output": {"price": 40}}}}})
    monkeypatch.delenv("OPENCODE_API_KEY", raising=False)
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    with pytest.raises(RuntimeError, match="needs a key"):
        build_model(settings.with_(provider="opencode", model="flint-v1.1-free"))
    (tmp_path / "opencode").mkdir()
    (tmp_path / "opencode" / "auth.json").write_text('{"opencode": {"type": "api", "key": "from-cli"}}')
    llm = build_model(settings.with_(provider="zen", model="flint-v1.1-free"))
    assert llm.openai_api_key.get_secret_value() == "from-cli" and str(llm.openai_api_base).startswith("https://opencode.ai/zen")
    assert llm.profile["max_input_tokens"] == 262144
    monkeypatch.setenv("OPENCODE_API_KEY", "from-env")
    big = build_model(settings.with_(provider="opencode", model="big"))
    assert big.openai_api_key.get_secret_value() == "from-env" and big.profile["max_input_tokens"] == 922000
    assert build_model(settings.with_(provider="opencode", model="unlisted")).profile["max_input_tokens"] == 128_000
    assert providers.zen_free({"cost": {"text": {"input": {"price": 0}, "output": {"price": 0}}}})
    assert not providers.zen_free({"cost": {"text": {"input": {"price": 0.1}, "output": {"price": 0}}}})



def test_model_catalog_and_numbered_model_command(monkeypatch, settings):
    from types import SimpleNamespace

    from sophie_code.models import catalog, providers
    from sophie_code.models import helper as h
    from sophie_code.ui.commands import COMMANDS

    zen = {"flint-v1.1-free": {"type": "chat", "capabilities": {"tools": {"supported": True}}, "name": "Flint",
                               "limit": {"context": 262144},
                               "cost": {"text": {"input": {"price": 0}, "output": {"price": 0}}}},
           "pro": {"type": "chat", "capabilities": {"tools": {"supported": True}}, "limit": {"context": 1000000},
                   "cost": {"text": {"input": {"price": 2}, "output": {"price": 10}}}},
           "no-tools-free": {"type": "chat", "capabilities": {"tools": {"supported": False}},
                             "cost": {"text": {"input": {"price": 0}, "output": {"price": 0}}}},
           "tts": {"type": "speech", "capabilities": {"tools": {"supported": True}}}}
    monkeypatch.setattr(providers, "zen_catalog", lambda url=providers.ZEN_URL: zen)
    monkeypatch.setattr(providers, "opencode_key", lambda s: "k")
    monkeypatch.setattr(h, "local_model_id", lambda url: "qwen4-35b")
    monkeypatch.setattr(catalog, "_deepseek", lambda s: [catalog.Choice("deepseek", "deepseek-flash", 128000, "paid")])

    found = catalog.available(settings)  # llamacpp/qwen4 main; "pro" is not featured by default
    assert [(c.provider, c.model, c.price) for c in found] == [("llamacpp", settings.model, "local"),
                                                               ("deepseek", "deepseek-flash", "paid")]
    everything = catalog.available(settings, everything=True)
    assert [(c.provider, c.model) for c in everything] == [   # Zen's free models last: limited
        ("llamacpp", settings.model), ("deepseek", "deepseek-flash"), ("opencode", "pro"),
        ("opencode", "flint-v1.1-free")]
    picked = catalog.available(settings.with_(featured_models="pro, gone-model"))   # a featured paid model
    assert [(c.provider, c.model) for c in picked] == [("llamacpp", settings.model), ("deepseek", "deepseek-flash"),
                                                       ("opencode", "pro")]
    zen["deepseek-v4.1-flash"] = zen["pro"]                                 # the default model is always offered
    assert ("opencode", "deepseek-v4.1-flash") in [(c.provider, c.model) for c in catalog.available(settings)]
    other = catalog.available(settings.with_(provider="anthropic", model="claude-x"))
    assert (other[0].model, other[0].note) == ("claude-x", "in use")       # the model in use is always listed
    assert other[1].model == "qwen4-35b"                                    # the local server's own name

    class FakeApp:
        def __init__(self):
            self.agent = SimpleNamespace(settings=settings, context_window=32768,
                                         helper=SimpleNamespace(label="llamacpp/qwen4 (the main model)", window=32768))
            self.msgs, self.rebuilt = [], []

        def info(self, t, *a):
            self.msgs.append(t)

        markdown = info

        def background(self, fn, then):
            then(fn())

        def rebuild(self, **changes):
            self.rebuilt.append(changes)

    app, cmd = FakeApp(), COMMANDS["/model"]
    cmd.run(app, "2")
    assert "list the models first" in app.msgs[-1]
    monkeypatch.setenv("SOPHIE_MODELS", "pro")
    app.agent.settings = settings.with_(featured_models="pro")
    cmd.run(app, "")
    view = app.msgs[-1]
    assert view.splitlines()[:3] == [f" 1  {settings.model} · llamacpp · 33k · local, free  ◀ in use",
                                     " 2  deepseek-flash · deepseek · 128k · paid",
                                     " 3  pro · opencode · 1M · $2 / $10"]
    assert len(view.splitlines()) == 4 and "type a number" in view and app.pick_command == "/model"
    cmd.run(app, "3")
    assert app.rebuilt == [{"model": "pro", "provider": "opencode"}]
    cmd.run(app, "9")
    assert "no model 9" in app.msgs[-1]
    cmd.run(app, "all")
    assert "flint-v1.1-free · opencode · 262k · free*" in app.msgs[-1] and "deepseek-flash" in app.msgs[-1]
    cmd.run(app, "deepseek-flash deepseek")
    assert app.rebuilt[-1] == {"model": "deepseek-flash", "provider": "deepseek"}


def test_refusals_only_the_user_can_fix_are_not_retried():
    from sophie_code.core.errors import needs_user, transient

    class RateLimitError(Exception):
        status_code = 429

    free = RateLimitError("Error code: 429 - {'type': 'error', 'error': {'type': 'FreeUsageLimitError', "
                          "'message': 'Free usage limit reached. Free models work in OpenCode'}}")
    hint = needs_user(free)
    assert hint and "Free usage limit reached" in hint and "/model" in hint and not transient(free)
    busy = RateLimitError("Error code: 429 - too many requests, slow down")
    assert needs_user(busy) is None and transient(busy)              # a plain rate limit is still retried

    class AuthenticationError(Exception):
        status_code = 401

    assert "new key" in needs_user(AuthenticationError('{"error": {"code": "api_key_expired"}}'))
    wrapped = RuntimeError("model call failed")
    wrapped.__cause__ = free
    assert needs_user(wrapped) is not None


def test_tui_quota_refusal_stops_without_recovery_and_a_number_picks(settings, workspace):
    import asyncio

    from langgraph.checkpoint.memory import InMemorySaver

    from sophie_code.core.agent import build_agent
    from sophie_code.ui.app import SophieApp

    class RateLimitError(Exception):
        status_code = 429

    class Refusing(BaseChatModel):
        calls: list = []

        @property
        def _llm_type(self):
            return "refusing"

        def _generate(self, messages, stop=None, run_manager=None, **kw):
            self.calls.append(1)
            raise RateLimitError("Free usage limit reached. Free models work in OpenCode")

        def bind_tools(self, tools, **kw):
            return self

    llm = Refusing()
    agent = build_agent(settings, cwd=workspace, checkpointer=InMemorySaver(), llm=llm)
    app = SophieApp(agent, agent.graph.checkpointer)
    infos, picked = [], []

    async def go():
        async with app.run_test(size=(110, 40)) as pilot:
            real = app.info
            app.info = lambda t, *a: (infos.append(str(t)), real(t, *a))
            app.query_one("#prompt").value = "hello"
            await pilot.press("enter")
            for _ in range(100):
                await pilot.pause(0.05)
                if not app.running and any("refused this model" in t for t in infos):
                    break
            await pilot.pause(0.3)
            # a bare number right after a numbered list picks from it
            import dataclasses

            from sophie_code.ui import commands as cmds

            cmds.COMMANDS["/model"] = dataclasses.replace(cmds.COMMANDS["/model"], run=lambda a, arg: picked.append(arg))
            app.pick_command = "/model"
            app.query_one("#prompt").value = "2"
            await pilot.press("enter")
            await pilot.pause(0.1)
            app.query_one("#prompt").value = "2"  # not right after a list: an ordinary message
            app.running = True                   # (queued, never sent to the refusing model here)
            await pilot.press("enter")

    from sophie_code.ui import commands as cmds

    real_model = cmds.COMMANDS["/model"]
    try:
        asyncio.run(go())
    finally:
        cmds.COMMANDS["/model"] = real_model
    assert any("refused this model" in t and "/model" in t for t in infos)
    assert not any("find a way to continue" in t for t in infos) and len(llm.calls) == 1  # no retry, no recovery
    assert picked == ["2"]


def test_gemini_provider_and_catalog(monkeypatch, settings):
    from sophie_code.models import catalog, providers

    pytest.importorskip("langchain_google_genai")
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    with pytest.raises(RuntimeError, match="GEMINI_API_KEY"):
        build_model(settings.with_(provider="gemini", model="gemini-3.5-flash"))
    assert catalog._gemini(settings, False) == []          # no key: no Gemini rows
    monkeypatch.setenv("GEMINI_API_KEY", "AIza-test")
    listed = {"gemini-3.5-flash": {"inputTokenLimit": 1048576, "displayName": "Gemini 3.5 Flash"},
              "gemini-4-neon": {"inputTokenLimit": 1048576}, "gemini-4-carbon-preview": {"inputTokenLimit": 2000000},
              "gemini-3.8-flash": {"inputTokenLimit": 1048576}, "gemini-2.5-pro": {"inputTokenLimit": 1048576},
              "gemini-embedding-2": {"inputTokenLimit": 8192}, "gemini-3.5-flash-tts": {}, "gemma-4": {}}
    monkeypatch.setattr(providers, "gemini_models", lambda key: listed)
    llm = build_model(settings.with_(provider="aistudio", model="gemini-3.5-flash", think=True))
    assert llm.google_api_key.get_secret_value() == "AIza-test" and llm.include_thoughts is True
    assert llm.profile["max_input_tokens"] == 1048576
    newest = [c.model for c in catalog._gemini(settings, False)]
    assert newest == ["gemini-4-neon", "gemini-4-carbon-preview", "gemini-3.8-flash"]   # stable before preview
    every = [c.model for c in catalog._gemini(settings, True)]
    assert "gemini-2.5-pro" in every and not any(w in m for m in every for w in ("embedding", "tts", "gemma"))
    monkeypatch.setattr(providers, "zen_catalog", lambda url=providers.ZEN_URL: {})
    monkeypatch.setattr(catalog, "_local", lambda s: [])
    rows = catalog.available(settings.with_(provider="gemini", model="gemini-4-neon"))
    assert rows[0].model == "gemini-4-neon" and rows[0].price == "Google credit"
