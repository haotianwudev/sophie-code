"""Chat models: a provider registry, the built-in providers, and local-server autostart.

    registry.py   Provider, register, resolve, build_model, check_model
    providers.py  opencode (default), vercel, llamacpp, ollama, deepseek, gemini; sampling presets; reasoning-keeping ChatOpenAI
    server.py     ensure_server: start SOPHIE_SERVER_CMD when the local server is down
"""

from sophie_code.models import providers as _providers  # noqa: F401 - registers the built-ins
from sophie_code.models.providers import LLAMACPP_URL, SAMPLING, sampling_for
from sophie_code.models.registry import PROVIDERS, Provider, build_model, check_model, register, resolve
from sophie_code.models.server import ensure_server

__all__ = ["LLAMACPP_URL", "PROVIDERS", "Provider", "SAMPLING", "build_model", "check_model",
           "ensure_server", "register", "resolve", "sampling_for"]
