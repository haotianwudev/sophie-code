"""SOPHIE configures herself: read and change her own settings (SOPHIE_HOME/.env) and MCP servers
(mcp.json / .mcp.json) when the user asks, e.g. "use my quant-wiki", "add the GitHub MCP server",
"switch to DeepSeek".

    config_get(key=None)                    every setting: value, where it comes from, what it does
    config_set(key, value)                  update .env in place (comments kept, quoting handled)
    mcp_add_server(name, server_config, scope)  add or replace an MCP server (Claude Code's format)
                                            (not `config`: LangChain reserves that parameter name)
    mcp_remove_server(name, scope)          remove one

Writes are approval tools (core/agent.py APPROVAL_TOOLS) and refused in plan mode. Changes apply
to the next build of the agent: the user runs /reload (or restarts). Values are shown in full when
the session model is local (it never leaves the machine) and API keys are masked for hosted models.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
import threading
from pathlib import Path

from langchain_core.tools import tool

from sophie_code.config import ENV_TEMPLATE, Settings, _quote

WRITE_TOOLS = ("config_set", "mcp_add_server", "mcp_remove_server")
KEY = re.compile(r"^[A-Z][A-Z0-9_]*$")
ADDED_SECTION = "# --- Added by SOPHIE"
SECRET = re.compile(r"(KEY|TOKEN|SECRET|PASSWORD)", re.I)
# The model may call config_set several times in one step, and parallel tool calls run at the same
# time: without the lock, one call can read .env while another is rewriting it and save a file with
# every other setting gone. Writes are also atomic (temp file + rename), so no reader ever sees a
# half-written file.
_WRITE_LOCK = threading.Lock()


def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
            f.write(text)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def known_settings() -> dict[str, tuple[str, str]]:
    """{key: (default, note)} from the .env template."""
    return {k: (default, note) for _, entries in ENV_TEMPLATE for k, default, note in entries}


def _read_env_file(path: Path) -> dict[str, str]:
    from dotenv import dotenv_values

    return {k: v for k, v in dotenv_values(path).items() if v is not None} if path.is_file() else {}


def describe(settings: Settings, key: str | None, show_secrets: bool) -> str:
    env_file = _read_env_file(settings.env_file)
    known = known_settings()
    keys = [key] if key else list(known) + sorted(k for k in env_file if k not in known)
    lines = [f"settings file: {settings.env_file}", ""]
    for k in keys:
        default, note = known.get(k, ("", "(custom)"))
        if k in env_file:
            value, source = env_file[k], ".env"
            if os.environ.get(k) not in (None, value):
                value, source = os.environ[k], "environment (overrides .env)"
        elif os.environ.get(k):
            value, source = os.environ[k], "environment"
        else:
            value, source = default, "default"
        if value and SECRET.search(k) and not show_secrets:
            value = value[:4] + "…(set)"
        lines.append(f"{k} = {value!r}   [{source}]" + (f"  — {note}" if note else ""))
    return "\n".join(lines)


def set_value(env_path: Path, key: str, value: str) -> str:
    """Replace KEY=… in place (first occurrence), or add it under an 'Added by SOPHIE' section.
    Locked and atomic: safe when the model sets several keys in parallel."""
    with _WRITE_LOCK:
        return _set_value_locked(env_path, key, value)


def _set_value_locked(env_path: Path, key: str, value: str) -> str:
    line = f"{key}={_quote(value)}" if value else f"{key}="
    text = env_path.read_text(encoding="utf-8") if env_path.is_file() else ""
    rows = text.splitlines()
    pattern = re.compile(rf"^\s*{re.escape(key)}\s*=")
    for i, row in enumerate(rows):
        if pattern.match(row):
            old = row
            rows[i] = line
            break
    else:
        old = None
        if ADDED_SECTION not in rows:
            rows += ["", ADDED_SECTION]
        rows.append(line)
    _atomic_write(env_path, "\n".join(rows) + "\n")
    return old or "(new)"


def mcp_file(settings: Settings, cwd: Path, scope: str) -> Path:
    return (cwd / ".mcp.json") if scope == "project" else (settings.home / "mcp.json")


def _load_mcp(path: Path) -> dict:
    if not path.is_file():
        return {"mcpServers": {}}
    data = json.loads(path.read_text(encoding="utf-8") or "{}")
    data.setdefault("mcpServers", {})
    return data


def make_config_tools(settings: Settings, cwd: Path, local_model: bool) -> list:
    @tool
    def config_get(key: str | None = None) -> str:
        """Show SOPHIE's own settings (all, or one key): value, where it comes from (.env,
        environment or default) and what it does. Use before changing a setting."""
        return describe(settings, key.strip().upper() if key else None, show_secrets=local_model)

    @tool
    def config_set(key: str, value: str) -> str:
        """Change one of SOPHIE's settings in her .env file, e.g. SOPHIE_WIKI_DIR, SOPHIE_MODEL,
        SOPHIE_PROVIDER, SOPHIE_NUM_CTX, SOPHIE_SERVER_CMD, SOPHIE_THINK, or an API key such as
        DEEPSEEK_API_KEY. An empty value clears it. Applies after the user runs /reload; tell them."""
        key = key.strip().upper()
        if not KEY.match(key):
            return f"error: {key!r} is not a setting name (UPPER_CASE letters, digits, _)"
        old = set_value(settings.env_file, key, value)
        if value:
            os.environ[key] = value  # so /reload sees it even though .env loading never overrides
        else:
            os.environ.pop(key, None)
        note = "" if key in known_settings() else " (not a built-in setting; plugins or providers may read it)"
        return (f"saved in {settings.env_file}: {key}={_quote(value) if value else ''} (was {old}){note}. "
                "Ask the user to run /reload to apply it.")

    @tool
    def mcp_add_server(name: str, server_config: str, scope: str = "personal") -> str:
        """Add or replace an MCP server. `server_config` is JSON in Claude Code's format:
        {"command": "npx", "args": ["-y", "pkg"], "env": {...}} for a local server, or
        {"type": "http", "url": "https://…", "headers": {...}} for a remote one; add "trust": true to
        skip approvals for its tools. scope: "personal" (every project) or "project" (this folder's
        .mcp.json). Applies after /reload."""
        from sophie_code.extensions.mcp import connection

        try:
            conf = json.loads(server_config)
            if not isinstance(conf, dict):
                raise ValueError("config must be a JSON object")
            connection(conf, cwd)  # validates the shape and transport
        except (ValueError, KeyError) as exc:
            return f"error: invalid server config: {exc}"
        path = mcp_file(settings, cwd, scope)
        with _WRITE_LOCK:  # see _WRITE_LOCK; _atomic_write also creates a fresh install's folder
            data = _load_mcp(path)
            replaced = name in data["mcpServers"]
            data["mcpServers"][name] = conf
            _atomic_write(path, json.dumps(data, indent=2) + "\n")
        return f"{'replaced' if replaced else 'added'} MCP server {name!r} in {path}. Ask the user to run /reload."

    @tool
    def mcp_remove_server(name: str, scope: str = "personal") -> str:
        """Remove an MCP server by name from mcp.json (scope "personal") or .mcp.json ("project")."""
        path = mcp_file(settings, cwd, scope)
        with _WRITE_LOCK:
            data = _load_mcp(path)
            if data["mcpServers"].pop(name, None) is None:
                return f"no MCP server {name!r} in {path}"
            _atomic_write(path, json.dumps(data, indent=2) + "\n")
        return f"removed MCP server {name!r} from {path}. Ask the user to run /reload."

    return [config_get, config_set, mcp_add_server, mcp_remove_server]
