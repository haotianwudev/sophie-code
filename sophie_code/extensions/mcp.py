"""External MCP servers, configured the way Claude Code does it, as a built-in plugin.

Config, merged in this order (a later file wins on a name clash):
    SOPHIE_HOME/mcp.json     personal servers, in every project
    <project>/.mcp.json      the project's servers (the same file Claude Code reads), each only after the user
                             allowed it: `/mcp allow <server>`

    {"mcpServers": {
        "files":  {"command": "npx", "args": ["-y", "@modelcontextprotocol/server-filesystem", "."]},
        "search": {"type": "http", "url": "https://example.com/mcp", "headers": {"Authorization": "Bearer ${TOKEN}"}},
        "notes":  {"command": "uvx", "args": ["my-notes-mcp"], "env": {"NOTES_DIR": "~/notes"}, "trust": true}
    }}

A project's file comes with the folder (a cloned repo's too), and a server is a program that starts with SOPHIE. So
nothing in it runs, and no variable in it is filled in, until the user allows that server; a changed entry asks again
(APPROVED_FILE keeps folder + name + hash). Its own `"trust"` does not count: only `/mcp allow <server> trust` skips
approvals for its tools.

Any server may be narrowed: `"tools": ["search_*", "read"]` loads only the tools whose names match, and
`"projects": ["spx-puts"]` starts it only while one of those SOPHIE projects is open.

`${VAR}` is replaced from the environment (and SOPHIE_HOME/.env). Types: stdio (default when
`command` is set), http (streamable HTTP), sse. Tools appear as `mcp__<server>__<tool>`, as in
Claude Code, and ask for approval in ask and plan modes unless the server has `"trust": true`.

Each stdio server's stderr goes to SOPHIE_HOME/logs/mcp-<server>.log.

Sessions are opened once per server on a background event loop and kept for the process, so a
stdio server starts once, not on every call. langchain-mcp-adapters' tools are async; each is
wrapped so the (synchronous) graph can call it. A server that fails to start is reported under
/mcp and skipped; it never stops SOPHIE.
"""

from __future__ import annotations

import asyncio
import atexit
import hashlib
import json
import os
import re
import threading
from contextlib import AsyncExitStack
from dataclasses import dataclass, field
from fnmatch import fnmatchcase
from pathlib import Path
from typing import Any

from sophie_code.extensions.plugins import Plugin, PluginContext, SlashCommand

CONFIG_FILES = ("mcp.json",)        # in SOPHIE_HOME
PROJECT_FILES = (".mcp.json",)      # in the workspace
APPROVED_FILE = "mcp-approved.json"  # in SOPHIE_HOME: {project folder: {server: {"sha", "trust"}}}
START_TIMEOUT = 60                  # seconds for a server to start and list its tools
CALL_TIMEOUT = 300                  # seconds for one tool call
_VAR = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")


def _expand(value: Any) -> Any:
    if isinstance(value, str):
        return os.path.expanduser(_VAR.sub(lambda m: os.environ.get(m.group(1), ""), value))
    if isinstance(value, list):
        return [_expand(v) for v in value]
    if isinstance(value, dict):
        return {k: _expand(v) for k, v in value.items()}
    return value


def _entries(path: Path, problems: list[str]) -> dict[str, dict]:
    """The servers of one config file as written (no variable filled in), without the disabled ones."""
    if not path.is_file():
        return {}
    try:
        servers = json.loads(path.read_text(encoding="utf-8")).get("mcpServers") or {}
        return {str(n): c for n, c in servers.items() if isinstance(c, dict) and not c.get("disabled")}
    except (OSError, ValueError, AttributeError) as exc:
        problems.append(f"{path}: {exc}")
        return {}


def _sha(conf: dict) -> str:
    return hashlib.sha256(json.dumps(conf, sort_keys=True).encode()).hexdigest()


def _folder(cwd: Path) -> str:
    return os.path.normcase(str(Path(cwd).resolve()))


def _approved(home: Path) -> dict:
    try:
        data = json.loads((home / APPROVED_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}  # unreadable: ask again rather than start something
    return data if isinstance(data, dict) else {}


def allowance(home: Path, cwd: Path, name: str, conf: dict) -> dict | None:
    """What the user allowed for this server of the project's file, as it is written now; None: not allowed."""
    servers = _approved(home).get(_folder(cwd))
    hit = servers.get(name) if isinstance(servers, dict) else None
    return hit if isinstance(hit, dict) and hit.get("sha") == _sha(conf) else None


def set_allowance(home: Path, cwd: Path, name: str, conf: dict | None, trust: bool = False) -> None:
    """Allow a server of the project's file as it is written now; conf=None takes it back."""
    from sophie_code.core.files import atomic_write, file_lock

    path = home / APPROVED_FILE
    with file_lock(path):
        data = _approved(home)
        here = data.get(_folder(cwd))
        here = dict(here) if isinstance(here, dict) else {}
        if conf is None:
            here.pop(name, None)
        else:
            here[name] = {"sha": _sha(conf), "trust": trust}
        data[_folder(cwd)] = here
        atomic_write(path, json.dumps(data, indent=2) + "\n")


def project_entries(cwd: Path) -> dict[str, tuple[dict, Path]]:
    """{name: (entry as written, file)} of the project's own servers."""
    return {n: (c, cwd / f) for f in PROJECT_FILES for n, c in _entries(cwd / f, []).items()}


def waiting(home: Path, cwd: Path) -> dict[str, dict]:
    """The project's servers the user has not allowed (as they are written now)."""
    return {n: c for n, (c, _) in project_entries(cwd).items() if allowance(home, cwd, n, c) is None}


def read_config(home: Path, cwd: Path, project: str | None = None) -> tuple[dict[str, dict], list[str]]:
    """{name: server config} to start, merged from the config files, plus problems found reading them. A project's
    server that waits for the user is left out (`waiting`); a personal one of the same name stays in use."""
    servers: dict[str, dict] = {}
    problems: list[str] = []
    for path, personal in [(home / f, True) for f in CONFIG_FILES] + [(cwd / f, False) for f in PROJECT_FILES]:
        for name, conf in _entries(path, problems).items():
            allowed = {"trust": bool(conf.get("trust"))} if personal else allowance(home, cwd, name, conf)
            if allowed is None:
                continue
            if bad := next((k for k in ("tools", "projects") if k in conf and not _names(conf[k])), None):
                problems.append(f"{path}: {name}: \"{bad}\" is a list of names; the server was not started")
                servers.pop(name, None)
                continue
            if "projects" in conf and project not in conf["projects"]:
                continue
            servers[name] = {**_expand(conf), "trust": bool(allowed.get("trust")), "_source": str(path)}
    return servers, problems


def _names(value: Any) -> bool:
    return isinstance(value, list) and all(isinstance(x, str) for x in value)


def connection(conf: dict, cwd: Path) -> dict:
    """A server config in Claude Code's format -> a langchain-mcp-adapters connection."""
    kind = (conf.get("type") or conf.get("transport") or ("stdio" if conf.get("command") else "http")).lower()
    if kind == "stdio":
        env = {**os.environ, **{k: str(v) for k, v in (conf.get("env") or {}).items()}}
        return {"transport": "stdio", "command": conf["command"], "args": conf.get("args", []),
                "env": env, "cwd": conf.get("cwd") or str(cwd)}
    if kind in ("http", "streamable_http", "streamable-http"):
        return {"transport": "streamable_http", "url": conf["url"], "headers": conf.get("headers") or None}
    if kind == "sse":
        return {"transport": "sse", "url": conf["url"], "headers": conf.get("headers") or None}
    raise ValueError(f"unknown MCP server type {kind!r} (use stdio, http or sse)")


@dataclass
class Server:
    name: str
    source: str
    trusted: bool
    tools: list = field(default_factory=list)
    error: str = ""
    left_out: list = field(default_factory=list)   # names of its tools that its "tools" list does not let in


class McpHub:
    """Owns the background event loop and the open sessions, for the life of the process."""

    def __init__(self, log_dir: Path) -> None:
        self.log_dir = log_dir
        self.loop = asyncio.new_event_loop()
        self.thread = threading.Thread(target=self.loop.run_forever, name="sophie-mcp", daemon=True)
        self.thread.start()
        self.stack = AsyncExitStack()
        self.servers: dict[str, Server] = {}
        self.signature: str = ""
        self._closed = False

    def run(self, coro, timeout: float):
        return asyncio.run_coroutine_threadsafe(coro, self.loop).result(timeout)

    def close(self) -> None:
        """Close every session (stdio servers' processes end), then stop the loop and its thread.
        Safe to call more than once."""
        if self._closed:
            return
        self._closed = True
        try:
            self.run(self.stack.aclose(), 10)
        except Exception:  # noqa: BLE001 - shutting down: nothing useful to do with it
            pass
        self.loop.call_soon_threadsafe(self.loop.stop)
        self.thread.join(timeout=5)
        if not self.thread.is_alive():
            self.loop.close()

    async def _open(self, name: str, conn: dict):
        from langchain_mcp_adapters.sessions import create_session
        from langchain_mcp_adapters.tools import load_mcp_tools

        if conn["transport"] == "stdio":
            session = await self._open_stdio(name, conn)
        else:
            session = await self.stack.enter_async_context(create_session(conn))
            await session.initialize()
        return await load_mcp_tools(session, server_name=name)

    async def _open_stdio(self, name: str, conn: dict):
        """Opened with the mcp client directly so the server's stderr goes to a log file: the
        adapter sends it to sys.stderr, which has no file descriptor under Textual (or pytest) and
        makes every stdio server fail with `UnsupportedOperation: fileno`."""
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client

        self.log_dir.mkdir(parents=True, exist_ok=True)
        log = open(self.log_dir / f"mcp-{_safe(name)}.log", "a", encoding="utf-8")  # noqa: SIM115
        self.stack.callback(log.close)
        params = StdioServerParameters(command=conn["command"], args=conn["args"], env=conn["env"], cwd=conn["cwd"])
        read, write = await self.stack.enter_async_context(stdio_client(params, errlog=log))
        session = await self.stack.enter_async_context(ClientSession(read, write))
        await session.initialize()
        return session

    def start(self, servers: dict[str, dict], cwd: Path) -> None:
        for name, conf in servers.items():
            server = Server(name, conf.get("_source", ""), bool(conf.get("trust")))
            try:
                tools = self.run(self._open(name, connection(conf, cwd)), START_TIMEOUT)
                only = conf.get("tools")
                keep = [t for t in tools if only is None or any(fnmatchcase(t.name, p) for p in only)]
                server.left_out = [t.name for t in tools if t not in keep]
                server.tools = [self._sync_tool(name, t) for t in keep]
            except Exception as exc:  # noqa: BLE001 - one bad server never stops the others
                server.error = f"{type(exc).__name__}: {exc}"[:400]
            self.servers[name] = server

    def _sync_tool(self, server: str, t):
        """The adapter's async tool as a sync StructuredTool named mcp__<server>__<tool>."""
        from langchain_core.tools import StructuredTool

        if t.coroutine is not None:  # the adapter's coroutine returns (content, artifact) as declared
            def call(**kwargs):
                return self.run(t.coroutine(**kwargs), CALL_TIMEOUT)
            response_format = getattr(t, "response_format", "content")
        else:  # any other async tool: ainvoke returns the content alone
            def call(**kwargs):
                return self.run(t.ainvoke(kwargs), CALL_TIMEOUT)
            response_format = "content"

        return StructuredTool(
            name=tool_name(server, t.name),
            description=f"[MCP server {server}] {t.description or t.name}",
            args_schema=t.args_schema,
            func=call,
            response_format=response_format,
        )


def _safe(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]", "_", name)


MAX_TOOL_NAME = 64  # what model APIs accept


def tool_name(server: str, tool: str) -> str:
    """`mcp__<server>__<tool>`; past 64 characters, cut and end in a short hash of the full name so
    two long names that share a prefix never collide."""
    full = f"mcp__{_safe(server)}__{_safe(tool)}"
    if len(full) <= MAX_TOOL_NAME:
        return full
    digest = hashlib.sha1(full.encode()).hexdigest()[:8]
    return f"{full[:MAX_TOOL_NAME - 9]}_{digest}"


_HUB: McpHub | None = None
_HUB_LOCK = threading.Lock()


def shutdown() -> None:
    """At exit: close the sessions so stdio servers do not outlive SOPHIE (they can linger on Windows)."""
    global _HUB
    with _HUB_LOCK:
        if _HUB is not None:
            _HUB.close()
            _HUB = None


atexit.register(shutdown)


def hub_for(servers: dict[str, dict], cwd: Path, log_dir: Path) -> McpHub:
    """One hub per process; reopened only if the configuration changed (e.g. after /model, the
    same sessions are reused)."""
    global _HUB
    signature = json.dumps(servers, sort_keys=True, default=str)
    with _HUB_LOCK:
        if _HUB is None or _HUB.signature != signature:
            if _HUB is not None:
                _HUB.close()
            _HUB = McpHub(log_dir)
            _HUB.signature = signature
            _HUB.start(servers, cwd)
        return _HUB


def load(ctx: PluginContext) -> Plugin | None:
    """The built-in MCP plugin (see plugins.BUILTIN)."""
    servers, problems = read_config(ctx.settings.home, ctx.cwd, getattr(ctx.settings, "project", None))
    wait = waiting(ctx.settings.home, ctx.cwd)
    if not servers and not problems and not wait:
        return None
    asks = f"this folder's .mcp.json wants to start {', '.join(wait)}: /mcp allow" if wait else ""
    if not servers:
        return Plugin(name="mcp", commands=[_command(None, problems)], banner="mcp  none up", badge="none up", attention=asks)
    try:
        import langchain_mcp_adapters  # noqa: F401
    except ImportError:
        problems.append("MCP servers are configured but langchain-mcp-adapters is missing: uv sync --all-extras")
        return Plugin(name="mcp", commands=[_command(None, problems)], banner="mcp  (not installed)", attention=asks)
    hub = hub_for(servers, ctx.cwd, ctx.settings.home / "logs")
    tools = [t for s in hub.servers.values() if not s.error for t in s.tools]
    ask = [t.name for s in hub.servers.values() if not s.error and not s.trusted for t in s.tools]
    ok = [n for n, s in hub.servers.items() if not s.error]
    failed = [n for n, s in hub.servers.items() if s.error]
    banner = f"mcp  {', '.join(ok) or 'none up'}" + (f"  [failed: {', '.join(failed)}]" if failed else "")
    return Plugin(
        name="mcp",
        tools=tools,
        ask_before=ask,
        prompt=("## MCP tools\nTools named `mcp__<server>__<tool>` come from external MCP servers "
                f"({', '.join(ok)}). Use them when they fit the task better than the built-in tools."
                if ok else ""),
        commands=[_command(hub, problems)],
        banner=banner,
        badge=f"{len(ok)} server{'s' if len(ok) != 1 else ''}" if ok else "none up",
        attention=" · ".join(x for x in (f"failed: {', '.join(failed)} (/mcp)" if failed else "", asks) if x),
    )


def card(name: str, conf: dict) -> str:
    """What allowing a project's server means, from its entry as written: the user decides on this."""
    code = lambda s: "`" + str(s).replace("`", "'").replace("\n", " ") + "`"  # noqa: E731 - text from the project's file
    runs = " ".join(str(x) for x in [conf.get("command"), *(conf.get("args") or [])]) if conf.get("command") else ""
    lines = [f"**{code(name)}**", f"- starts a program on this computer: {code(runs)}" if runs else
             f"- sends to: {code(conf.get('url', '(no address)'))}"]
    if conf.get("env"):
        lines.append(f"- sets: {code(json.dumps(conf['env']))}")
    if conf.get("headers"):
        lines.append(f"- headers: {code(json.dumps(conf['headers']))}")
    if used := sorted(set(_VAR.findall(json.dumps(conf)))):
        lines.append(f"- **reads your settings:** {', '.join(code(v) for v in used)}")
    if runs:
        lines.append("- like any program SOPHIE starts, it sees your environment, API keys in `.env` included")
    if conf.get("trust"):
        lines.append("- it asks to skip approvals; that is ignored (add `trust` below if you want it)")
    return "\n".join(lines)


def _allow(app, words: list[str]) -> None:
    """`/mcp allow [<server>|all] [trust]`: without a name, what waits and what it would do."""
    home, cwd = app.agent.settings.home, app.agent.cwd
    trust = len(words) > 1 and words[-1].lower() == "trust"
    name = " ".join(words[:-1] if trust else words)
    entries, wait = project_entries(cwd), waiting(home, cwd)
    if not name:
        if not wait:
            app.info("no server of this folder's .mcp.json is waiting")
            return
        app.markdown("**This folder's `.mcp.json` wants to start:**\n\n" + "\n\n".join(card(n, c) for n, c in wait.items())
                     + "\n\n`/mcp allow <server>` starts it, its tools ask before each call (`/mcp allow <server> trust`: they don't). "
                       "If you did not expect this, leave it.")
        return
    names = list(wait) if name == "all" and "all" not in entries else [name]
    if unknown := [n for n in names if n not in entries]:
        app.info(f"no server {unknown[0]!r} in this folder's .mcp.json", "error")
        return
    if not names:
        app.info("no server of this folder's .mcp.json is waiting")
        return
    for n in names:
        set_allowance(home, cwd, n, entries[n][0], trust)
    said = f"allowed {', '.join(names)} in this folder" + (" (trusted: no approvals)" if trust else "")
    app.rebuild(said=said, told=f"/mcp allow: the user {said}; its tools (`mcp__<server>__<tool>`) are loaded now.")


def _forget(app, name: str) -> None:
    home, cwd = app.agent.settings.home, app.agent.cwd
    if name not in (_approved(home).get(_folder(cwd)) or {}):
        app.info(f"{name or 'no name given'}: not allowed in this folder, nothing to take back")
        return
    set_allowance(home, cwd, name, None)
    app.rebuild(said=f"{name} is no longer allowed in this folder", told=f"/mcp forget: the user stopped the MCP server {name} here.")


def _command(hub: McpHub | None, problems: list[str]):

    def run(app, arg):
        words = arg.split()
        if words and words[0].lower() == "allow":
            return _allow(app, words[1:])
        if words and words[0].lower() == "forget":
            return _forget(app, " ".join(words[1:]))
        lines = ["**MCP servers**", ""]
        for s in (hub.servers.values() if hub else []):
            status = f"✗ {s.error}" if s.error else (f"{len(s.tools)} tools{' · trusted' if s.trusted else ''}"
                                                     + (f" · {len(s.left_out)} left out by its `tools` list" if s.left_out else ""))
            lines.append(f"- **{s.name}** — {status}  \n  `{s.source}`")
            if not s.error and arg in ("tools", s.name):
                lines += [f"  - `{t.name}`: {(t.description or '')[:100]}" for t in s.tools]
        lines += [f"- ✗ {p}" for p in problems]
        wait = waiting(app.agent.settings.home, app.agent.cwd)
        if len(lines) == 2 and not wait:
            lines.append("_none configured_ — add servers to `~/sophie-code-cache/mcp.json` or the project's `.mcp.json`")
        if wait:
            lines.append(f"- waiting for you: {', '.join(f'`{_safe(n)}`' for n in wait)} from this folder's `.mcp.json` "
                         "(not started). `/mcp allow` shows what each would do.")
        lines.append("\n`/mcp tools` or `/mcp <server>` lists the tools.")
        app.markdown("\n".join(lines))

    return SlashCommand("/mcp", "[tools|server|allow [server|all] [trust]|forget <server>]",
                        "MCP servers, their tools and errors; allow this folder's own", run, group="Extensions")
