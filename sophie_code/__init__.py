"""SOPHIE: a light terminal coding agent on LangChain deepagents."""

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from sophie_code.config import Settings
    from sophie_code.core.agent import Agent, build_agent
    from sophie_code.extensions.plugins import PLUGIN_API, Plugin, PluginContext

__version__ = "0.48.12"
__all__ = ["Agent", "PLUGIN_API", "Plugin", "PluginContext", "Settings", "build_agent", "__version__"]

# Loaded on first use: launch.py must run without any installed package, or an update could not replace them.
_FROM = {"Agent": "core.agent", "build_agent": "core.agent", "Settings": "config",
         "PLUGIN_API": "extensions.plugins", "Plugin": "extensions.plugins", "PluginContext": "extensions.plugins"}


def __getattr__(name: str):
    if name not in _FROM:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    from importlib import import_module

    return getattr(import_module(f"{__name__}.{_FROM[name]}"), name)
