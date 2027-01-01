"""A scripted chat model, so the real deepagents graph runs offline in tests."""

from __future__ import annotations

import pytest
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage

from sophie_code.config import Settings


class ScriptedModel(GenericFakeChatModel):
    """Replies with the given AIMessages in order; accepts tools like a real model."""

    def bind_tools(self, tools, **kwargs):
        return self


def scripted(*replies: AIMessage) -> ScriptedModel:
    # Non-streaming: the fake cannot stream tool-call messages, and the TUI streams.
    return ScriptedModel(messages=iter(replies), disable_streaming=True)


@pytest.fixture(autouse=True)
def no_real_notebooklm_home(tmp_path, monkeypatch):
    """The NotebookLM kit records the notebooks SOPHIE creates in SOPHIE_HOME and reads the CLI's sign-in from
    ~/.notebooklm: never the real ones in tests."""
    from sophie_code.extensions import notebooklm

    monkeypatch.setattr(notebooklm, "_home", lambda: tmp_path / "nlm-home")
    monkeypatch.setattr(notebooklm, "NLM_DIR", tmp_path / "dot-notebooklm")  # no real sign-in either


@pytest.fixture(autouse=True)
def isolated_environ():
    """config_set writes os.environ directly (so /reload sees it); never let that leak between tests."""
    import os

    saved = dict(os.environ)
    yield
    os.environ.clear()
    os.environ.update(saved)


@pytest.fixture(autouse=True)
def no_local_clis(monkeypatch):
    """Built-in plugins that switch on when a CLI is installed on this machine (notebooklm) stay off,
    so the suite gives the same plugins everywhere; their own tests set the CLI explicitly."""
    from sophie_code.extensions import notebooklm

    monkeypatch.setattr(notebooklm, "_cli_path", lambda: None)


@pytest.fixture(autouse=True)
def no_terminal_windows(monkeypatch):
    """Nothing in the suite may open a real terminal window (open_terminal, /terminal, /nlm login);
    launches are recorded here instead."""
    from sophie_code.tools import terminal

    opened: list[tuple[str, str]] = []
    monkeypatch.setattr(terminal, "open_window", lambda command, cwd: opened.append((command, str(cwd))) or "a test window")
    return opened


@pytest.fixture(autouse=True)
def no_browser(monkeypatch):
    """Nothing in the suite may open a real browser window (the viewer, tearsheets, projects do on
    purpose); calls are recorded here instead."""
    import webbrowser

    opened: list[str] = []
    monkeypatch.setattr(webbrowser, "open", lambda url, *a, **k: opened.append(url) or True)
    monkeypatch.setenv("SOPHIE_VIEWER_ON_START", "0")
    monkeypatch.setenv("SOPHIE_UPDATE", "off")  # never ask git or GitHub about the real checkout
    monkeypatch.setenv("SOPHIE_DESK_URL", "http://127.0.0.1:9")  # never the real job desk service (a test that needs one starts a fake)
    monkeypatch.setenv("SOPHIE_DASHBOARD", "0")  # never the real dashboard either
    monkeypatch.setenv("SOPHIE_REMOTE", "")  # never the machine's own .env SOPHIE_REMOTE=auto: a window would attach on start
    return opened


@pytest.fixture
def settings(tmp_path, monkeypatch):
    monkeypatch.delenv("SOPHIE_PLUGINS", raising=False)
    monkeypatch.delenv("SOPHIE_MONITORS", raising=False)
    return Settings(home=tmp_path / "home", entry_point_plugins=False, plugins=(), provider="llamacpp", model="qwen4")


@pytest.fixture
def workspace(tmp_path):
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "hello.py").write_text("print('hi')\n", encoding="utf-8")
    return ws


@pytest.fixture(autouse=True)
def no_other_agents_skills(monkeypatch):
    """Never read the machine's real ~/.claude/skills or ~/.gemini/config/skills (the default SOPHIE_SKILL_DIRS)."""
    monkeypatch.setenv("SOPHIE_SKILL_DIRS", "")
