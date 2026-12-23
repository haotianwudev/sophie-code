"""SOPHIE: a light terminal coding agent on LangChain deepagents."""

from .agent import Agent, build_agent
from .config import Settings
from .plugins import Plugin, PluginContext

__version__ = "0.3.0"
__all__ = ["Agent", "Plugin", "PluginContext", "Settings", "build_agent", "__version__"]
