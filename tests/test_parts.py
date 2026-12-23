from langchain_core.messages import AIMessage, AIMessageChunk

from sophie_code.commands import COMMANDS, help_markdown
from sophie_code.config import Settings
from sophie_code.messages import reasoning_of, text_of
from sophie_code.models import build_model, resolve
from sophie_code.plugins import PluginContext, load_plugins
from sophie_code.tools import html_to_text


def test_llamacpp_is_default_and_declares_context(monkeypatch):
    for k in ("SOPHIE_PROVIDER", "SOPHIE_MODEL", "SOPHIE_BASE_URL"):
        monkeypatch.delenv(k, raising=False)
    s = Settings(num_ctx=12345)
    assert resolve(s.provider).name == "llamacpp"
    llm = build_model(s)
    assert llm.profile["max_input_tokens"] == 12345
    assert "127.0.0.1:8080" in str(llm.openai_api_base)
    assert llm.extra_body["chat_template_kwargs"]["enable_thinking"] is True


def test_provider_aliases():
    assert resolve("llama.cpp").name == resolve("LlamaCpp").name == "llamacpp"
    assert resolve("Ollama").name == "ollama"
    assert resolve("anthropic") is None  # falls through to init_chat_model


def test_reasoning_extraction():
    assert reasoning_of(AIMessageChunk(content="", additional_kwargs={"reasoning_content": "hmm"})) == "hmm"
    anthropic = AIMessage(content=[{"type": "thinking", "thinking": "let me see"}, {"type": "text", "text": "ok"}])
    assert reasoning_of(anthropic) == "let me see"
    assert text_of(anthropic) == "ok"
    assert reasoning_of(AIMessage(content="plain")) == ""


def test_llamacpp_keeps_streamed_reasoning():
    llm = build_model(Settings())
    chunk = {"choices": [{"index": 0, "delta": {"role": "assistant", "content": "", "reasoning_content": "thinking…"}}]}
    gen = llm._convert_chunk_to_generation_chunk(chunk, AIMessageChunk, {})
    assert reasoning_of(gen.message) == "thinking…"


def test_bad_plugin_is_reported_not_raised(tmp_path):
    s = Settings(home=tmp_path, entry_point_plugins=False, plugins=("no_such_module:load",))
    plugins, errors = load_plugins(PluginContext(s, llm=None, cwd=tmp_path))
    assert plugins == [] and "no_such_module" in errors[0]


def test_help_lists_every_command_once():
    md = help_markdown(COMMANDS)
    for name in ("/help", "/clear", "/threads", "/model", "/think", "/init", "/quit"):
        assert md.count(f"`{name}") == 1
    assert "/exit" in COMMANDS


def test_html_to_text():
    assert html_to_text("<html><head><title>x</title></head><body><p>Hi</p><script>no</script><p>there</p></body>") == "Hi\nthere"
