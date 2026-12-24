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

    found = catalog.available(settings)  # llamacpp/qwen4 main
    assert [(c.provider, c.model, c.price) for c in found] == [
        ("llamacpp", settings.model, "local"), ("opencode", "flint-v1.1-free", "free"),
        ("deepseek", "deepseek-flash", "paid")]
    assert ("opencode", "pro") in [(c.provider, c.model) for c in catalog.available(settings, everything=True)]
    picked = catalog.available(settings.with_(featured_models="pro, gone-model"))   # a featured paid model
    assert [(c.model, c.price) for c in picked if c.provider == "opencode"] == [("flint-v1.1-free", "free"),
                                                                              ("pro", "$2 / $10")]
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
    cmd.run(app, "")
    table = app.msgs[-1]
    assert f"| 1 | `{settings.model}` ◀ in use | llamacpp | 33k | local |" in table
    assert "| 2 | `flint-v1.1-free` | opencode | 262k | free |" in table and "deepseek-flash" in table
    assert "Helper (titles" in table and "/model all" in table and "`pro`" not in table
    cmd.run(app, "2")
    assert app.rebuilt == [{"model": "flint-v1.1-free", "provider": "opencode"}]
    cmd.run(app, "9")
    assert "no model 9" in app.msgs[-1]
    cmd.run(app, "all")
    assert "| $2 / $10 |" in app.msgs[-1]
    cmd.run(app, "deepseek-flash deepseek")
    assert app.rebuilt[-1] == {"model": "deepseek-flash", "provider": "deepseek"}
