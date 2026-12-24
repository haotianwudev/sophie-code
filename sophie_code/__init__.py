"""SOPHIE: a light terminal coding agent on LangChain deepagents."""

from sophie_code.core.agent import Agent, build_agent
from sophie_code.config import Settings
from sophie_code.extensions.plugins import Plugin, PluginContext

__version__ = "0.16.1"
__all__ = ["Agent", "Plugin", "PluginContext", "Settings", "build_agent", "__version__"]
