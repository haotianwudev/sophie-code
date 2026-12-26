#!/usr/bin/env sh
# Install SOPHIE on Linux/macOS from this clone: sync the repo's own venv with uv, then put a
# `sophie` launcher in ~/.local/bin that runs `uv run --project <repo> sophie` (re-syncs from uv.lock).
set -e
repo=$(cd "$(dirname "$0")/.." && pwd)
command -v uv >/dev/null || { echo "uv is required: https://docs.astral.sh/uv/"; exit 1; }
uv sync --project "$repo" --all-extras --quiet
mkdir -p "$HOME/.local/bin"
cat > "$HOME/.local/bin/sophie" <<SH
#!/usr/bin/env sh
uv sync --project "$repo" --all-extras --quiet 2>/dev/null || echo "SOPHIE: her environment was not updated (another window?); starting the installed version."
exec uv run --project "$repo" --all-extras --no-sync --quiet python -m sophie_code "\$@"
SH
chmod +x "$HOME/.local/bin/sophie" scripts/llama-qwen4.sh 2>/dev/null || true
echo "Launcher: $HOME/.local/bin/sophie"
