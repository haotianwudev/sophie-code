import pytest
from langchain_core.messages import AIMessage, AIMessageChunk

from sophie_code.ui.commands import COMMANDS, help_markdown
from sophie_code.config import Settings
from sophie_code.core.messages import reasoning_of, text_of
from sophie_code.models import build_model, resolve
from sophie_code.extensions.plugins import PluginContext, load_plugins
from sophie_code.tools.web import html_to_text


def test_deepseek_through_opencode_is_default_and_llamacpp_declares_context(monkeypatch):
    for k in ("SOPHIE_PROVIDER", "SOPHIE_MODEL", "SOPHIE_BASE_URL"):
        monkeypatch.delenv(k, raising=False)
    d = Settings()
    assert resolve(d.provider).name == "opencode" and d.model == "deepseek-v4.1-flash"
    s = Settings(provider="llamacpp", model="qwen4", num_ctx=12345)
    assert resolve(s.provider).name == "llamacpp"
    llm = build_model(s)
    assert llm.profile["max_input_tokens"] == 12345
    assert "127.0.0.1:8080" in str(llm.openai_api_base)
    assert llm.extra_body["chat_template_kwargs"]["enable_thinking"] is True


def test_deepseek_without_a_key_says_what_to_do(monkeypatch):
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    with pytest.raises(RuntimeError, match="DEEPSEEK_API_KEY.*llamacpp"):
        build_model(Settings(provider="deepseek", model="deepseek-flash", api_key=None))


def test_the_default_without_a_key_says_what_to_do(monkeypatch, tmp_path):
    for k in ("SOPHIE_PROVIDER", "SOPHIE_MODEL", "SOPHIE_API_KEY", "OPENCODE_API_KEY"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))   # no OpenCode CLI login
    with pytest.raises(RuntimeError, match="OPENCODE_API_KEY.*llamacpp"):
        build_model(Settings())


@pytest.mark.parametrize("provider, model", [("opencode", "deepseek-v4.1-flash"), ("deepseek", "deepseek-flash")])
def test_deepseek_thinks_at_high_effort_unless_thinking_is_off(monkeypatch, provider, model):
    from sophie_code.models import providers

    monkeypatch.setattr(providers, "zen_catalog", lambda url: {})
    payload = lambda **kw: build_model(Settings(provider=provider, api_key="k", base_url=None, **kw))._get_request_payload("hi")  # noqa: E731
    on = payload(model=model, think=True)
    assert "messages" in on and on["extra_body"] == {"thinking": {"type": "enabled"}, "reasoning_effort": "high"}
    assert payload(model=model, think=False)["extra_body"] == {"thinking": {"type": "disabled"}}
    tuned = payload(model=model, think=True, effort="max")["extra_body"]
    assert tuned["reasoning_effort"] == "max"
    assert payload(model=model, think=True, effort="typo")["extra_body"]["reasoning_effort"] == "high"
    if provider == "opencode":   # other Zen models get nothing extra
        assert not payload(model="glm-5.3", think=True).get("extra_body")


def test_thinking_level_from_the_env_and_its_label(monkeypatch):
    from sophie_code.models.providers import efforts_of, thinking_label

    monkeypatch.delenv("SOPHIE_THINK_EFFORT", raising=False)
    s = Settings(provider="opencode", model="deepseek-v4.1-flash", think=True)
    assert s.effort == "" and thinking_label(s) == "on, high effort"
    monkeypatch.setenv("SOPHIE_THINK_EFFORT", "Max")
    assert thinking_label(Settings(provider="zen", model="deepseek-v4.1-flash", think=True)) == "on, max effort"
    assert thinking_label(s.with_(think=False)) == "off"
    local = Settings(provider="llamacpp", model="qwen4", think=True)
    assert thinking_label(local) == "on" and efforts_of(local) == ()


def test_think_command_sets_the_level():
    from types import SimpleNamespace

    said, built = [], []
    s = Settings(provider="opencode", model="deepseek-v4.1-flash", think=True, effort="")
    app = SimpleNamespace(agent=SimpleNamespace(settings=s), info=said.append, rebuild=lambda **kw: built.append(kw))
    for arg in ("low", "on", "off", "", "medium"):
        COMMANDS["/think"].run(app, arg)
    assert built == [{"think": True, "effort": "low"}, {"think": True}, {"think": False}]
    assert len(said) == 2 and "high effort" in said[0] and "low|high|max" in said[0]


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
    llm = build_model(Settings(provider="llamacpp", model="qwen4"))
    chunk = {"choices": [{"index": 0, "delta": {"role": "assistant", "content": "", "reasoning_content": "thinking…"}}]}
    gen = llm._convert_chunk_to_generation_chunk(chunk, AIMessageChunk, {})
    assert reasoning_of(gen.message) == "thinking…"


def test_bad_plugin_is_reported_not_raised(tmp_path):
    s = Settings(home=tmp_path, entry_point_plugins=False, plugins=("no_such_module:load",))
    plugins, errors = load_plugins(PluginContext(s, llm=None, cwd=tmp_path))
    from sophie_code.extensions.selfwiki import find_root

    own = {"selfwiki"} if find_root() is not None else set()  # SOPHIE's own wiki lives in its own repo
    assert {p.name for p in plugins} == {"viewer", "quant", "jobs"} | own and "no_such_module" in errors[0]  # built-ins still load


def test_help_lists_every_command_once():
    md = help_markdown(COMMANDS)
    for name in ("/help", "/clear", "/resume", "/plan", "/skills", "/model", "/think", "/init", "/quit"):
        assert md.count(f"- `{name}") == 1
    assert "/exit" in COMMANDS and "/threads" in COMMANDS


def test_html_to_text():
    assert html_to_text("<html><head><title>x</title></head><body><p>Hi</p><script>no</script><p>there</p></body>") == "Hi\nthere"


def test_skill_discovery_priority_and_prompt(tmp_path):
    from sophie_code.extensions.skills import discover, run_prompt

    def make(root, folder, name, desc):
        d = root / folder
        d.mkdir(parents=True)
        (d / "SKILL.md").write_text(f"---\nname: {name}\ndescription: \"{desc}\"\n---\n# body\n", encoding="utf-8")

    home, proj = tmp_path / "home", tmp_path / "proj"
    make(home, "deploy", "deploy", "personal deploy")
    make(proj, "deploy", "deploy", "project deploy")
    make(proj, "review", "review", "review a diff")
    skills = discover([("personal", home, "/~sophie/skills/"), (".agents/skills", proj, "/.agents/skills/")])
    assert [(s.name, s.description) for s in skills] == [("deploy", "personal deploy"), ("review", "review a diff")]
    assert skills[1].virtual_path == "/.agents/skills/review/SKILL.md"
    assert "/.agents/skills/review/SKILL.md" in run_prompt(skills[1], "HEAD~1")
    assert "HEAD~1" in run_prompt(skills[1], "HEAD~1")


def test_init_home_writes_env_once_and_env_wins(tmp_path, monkeypatch):
    from sophie_code.config import init_home

    home = tmp_path / "cache"
    monkeypatch.setenv("SOPHIE_SERVER_CMD", "start-server --fast")
    monkeypatch.delenv("SOPHIE_NUM_CTX", raising=False)
    env = init_home(home)
    text = env.read_text(encoding="utf-8")
    assert "SOPHIE_SERVER_CMD='start-server --fast'" in text and "SOPHIE_NUM_CTX=32768" in text
    assert (home / "plans").is_dir() and (home / "skills").is_dir()
    env.write_text(text.replace("SOPHIE_NUM_CTX=32768", "SOPHIE_NUM_CTX=8192"), encoding="utf-8")
    monkeypatch.delenv("SOPHIE_NUM_CTX", raising=False)
    init_home(home)  # existing .env is kept and loaded
    assert Settings().num_ctx == 8192
    monkeypatch.setenv("SOPHIE_NUM_CTX", "4096")  # the real environment wins over .env
    init_home(home)
    assert Settings().num_ctx == 4096


def test_help_is_grouped_and_detail_works():
    from sophie_code.ui.commands import GROUPS, help_detail

    md = help_markdown(COMMANDS)
    order = [g for g in GROUPS if f"**{g}**" in md]
    assert order == sorted(order, key=GROUPS.index) and len(order) >= 5
    conversation = md.split("**Conversation**")[1].split("**")[0]
    assert "`/resume [n|id]`" in conversation and "`/btw <question>`" in conversation
    assert "**Typing**" in md and "**Keys**" in md and "Shift+Tab" in md
    assert md.count("`/threads") == 0  # aliases are not listed twice

    plan = help_detail(COMMANDS, "plan")
    assert plan.startswith("**`/plan [task]`** · Modes & planning") and "optional" in plan
    assert "also: `/exit`" in help_detail(COMMANDS, "/quit")
    assert "did you mean `/plan`" in help_detail(COMMANDS, "pla")


def test_extra_skill_dirs_are_sources_and_routes(tmp_path):
    from sophie_code.core.agent import skill_sources
    from sophie_code.extensions.skills import discover

    extra = tmp_path / "claude-skills"
    (extra / "lower").mkdir(parents=True)
    (extra / "lower" / "skill.md").write_text("---\nname: lower\ndescription: lowercase file\n---\nbody\n")
    s = Settings(home=tmp_path / "home", entry_point_plugins=False, plugins=(), skill_dirs=(str(extra),))
    sources = skill_sources(s, tmp_path)
    assert ("extra", extra, "/~skills/0/") in sources
    found = {k.name: k for k in discover(sources)}
    assert found["lower"].virtual_path.endswith("/~skills/0/lower/skill.md")
