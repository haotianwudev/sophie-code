"""SOPHIE: a light terminal coding agent on LangChain deepagents."""

from sophie_code.core.agent import Agent, build_agent
from sophie_code.config import Settings
from sophie_code.extensions.plugins import PLUGIN_API, Plugin, PluginContext

__version__ = "0.28.28"
__all__ = ["Agent", "PLUGIN_API", "Plugin", "PluginContext", "Settings", "build_agent", "__version__"]
