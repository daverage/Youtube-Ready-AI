#!/usr/bin/env bash
# One-click launcher for the youtube-ready-ai web UI (macOS / Linux).
# Usage: ./start.sh            install anything missing, then open the app
#        ./start.sh --install  install everything (incl. Ollama + AI model), don't start
set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")"

INSTALL_ONLY=0
if [ "${1:-}" = "--install" ]; then
    INSTALL_ONLY=1
    shift
fi

# Find a Python 3.11+ (python3 may be an older system build).
PYTHON=""
for candidate in python3.13 python3.12 python3.11 python3; do
    if command -v "$candidate" >/dev/null 2>&1 \
        && "$candidate" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)' >/dev/null 2>&1; then
        PYTHON="$candidate"
        break
    fi
done
if [ -z "$PYTHON" ] && [ "$(uname -s)" = "Darwin" ] && command -v brew >/dev/null 2>&1; then
    echo "Python 3.11+ was not found. Installing Python 3.12 with Homebrew..."
    brew install python@3.12 && PYTHON="$(brew --prefix python@3.12)/bin/python3.12"
fi
if [ -z "$PYTHON" ]; then
    echo "Python 3.11 or newer is required but was not found." >&2
    if [ "$(uname -s)" = "Darwin" ]; then
        echo "Install it from https://www.python.org/downloads/macos/ (or: brew install python@3.12)." >&2
    else
        echo "Install it with your package manager, e.g.: sudo apt install python3.12 python3.12-venv" >&2
    fi
    exit 1
fi

if [ ! -x ".venv/bin/python" ]; then
    echo "Setting up youtube-ready-ai for the first time (this only happens once)..."
    if ! "$PYTHON" -m venv .venv; then
        echo "Could not create a virtual environment. On Debian/Ubuntu: sudo apt install python3-venv" >&2
        exit 1
    fi
fi

# shellcheck disable=SC1091
source .venv/bin/activate

EXTRAS=".[web,thumbnails]"
CHECK="import fastapi, uvicorn, PIL, cv2, imageio_ffmpeg"
if [ "$(uname -s)" = "Darwin" ] && [ "$(uname -m)" = "arm64" ]; then
    # Apple Silicon: MLX runs the language model and Whisper on the GPU.
    EXTRAS=".[web,thumbnails,mlx]"
    CHECK="$CHECK, mlx_lm, mlx_vlm, mlx_whisper"
fi

if ! python -c "$CHECK" >/dev/null 2>&1; then
    echo "Installing dependencies (first run or after an update)..."
    python -m pip install --quiet --upgrade pip
    python -m pip install --quiet -e "$EXTRAS"
fi

# Minimal Linux installs lack the system libraries OpenCV needs.
if [ "$(uname -s)" = "Linux" ] && ! python -c "import cv2" >/dev/null 2>&1; then
    echo "Note: OpenCV couldn't load (thumbnail face detection is skipped)." >&2
    echo "  Debian/Ubuntu: sudo apt install libgl1 libglib2.0-0   Fedora: sudo dnf install mesa-libGL glib2" >&2
fi

# Guided AI setup (Ollama + the right model for this computer): always with
# --install, and once on the first interactive launch. Never blocks the app:
# everything works without it, and the app's Setup button does the same job.
if [ "$INSTALL_ONLY" -eq 1 ] || { [ ! -f .venv/.ai-setup-offered ] && [ -t 0 ]; }; then
    touch .venv/.ai-setup-offered
    echo
    python -m youtube_ready setup || echo "AI setup didn't finish; you can retry from the Setup button in the app."
fi

if [ "$INSTALL_ONLY" -eq 1 ]; then
    echo
    echo "All installed. Start the app any time with: ./start.sh  (or double-click start.command on a Mac)"
    exit 0
fi

echo "Starting youtube-ready-ai..."
exec python -m youtube_ready web "$@"
