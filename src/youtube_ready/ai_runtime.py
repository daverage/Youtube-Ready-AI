from __future__ import annotations

import atexit
import shutil
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field

from youtube_ready.metadata import _load_mlx, list_models

_OLLAMA_PROCESS: subprocess.Popen | None = None


@dataclass
class AIRuntimeStatus:
    backend: str
    available: bool
    running: bool
    started: bool = False
    model: str | None = None
    model_available: bool | None = None
    message: str = ""

    def as_dict(self) -> dict:
        return {
            "backend": self.backend,
            "available": self.available,
            "running": self.running,
            "started": self.started,
            "model": self.model,
            "model_available": self.model_available,
            "message": self.message,
        }


def _ollama_models() -> list[str]:
    try:
        return list_models("ollama")
    except Exception:
        return []


def _ollama_running() -> bool:
    return bool(_ollama_models())


def ollama_executable() -> str | None:
    """Find Ollama even when a fresh install hasn't reached this process's PATH yet."""
    import os

    found = shutil.which("ollama")
    if found:
        return found
    candidates = []
    if sys.platform == "darwin":
        candidates = [
            "/Applications/Ollama.app/Contents/Resources/ollama",
            os.path.expanduser("~/Applications/Ollama.app/Contents/Resources/ollama"),
            "/opt/homebrew/bin/ollama",
            "/usr/local/bin/ollama",
        ]
    elif sys.platform == "win32":
        local = os.environ.get("LOCALAPPDATA", "")
        candidates = [os.path.join(local, "Programs", "Ollama", "ollama.exe")] if local else []
    else:
        candidates = ["/usr/local/bin/ollama", "/usr/bin/ollama"]
    return next((path for path in candidates if os.path.isfile(path)), None)


def _start_ollama(timeout: float = 8.0) -> AIRuntimeStatus:
    global _OLLAMA_PROCESS
    if _ollama_running():
        return AIRuntimeStatus("ollama", available=True, running=True, message="Ollama is already running.")
    executable = ollama_executable()
    if executable is None:
        return AIRuntimeStatus("ollama", available=False, running=False, message="Ollama is not installed or not on PATH.")

    if _OLLAMA_PROCESS is None or _OLLAMA_PROCESS.poll() is not None:
        # CREATE_NO_WINDOW stops a console window flashing up on Windows.
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
        _OLLAMA_PROCESS = subprocess.Popen(  # noqa: S603 - local user runtime, no shell
            [executable, "serve"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=flags,
        )

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if _ollama_running():
            return AIRuntimeStatus("ollama", available=True, running=True, started=True, message="Ollama started.")
        time.sleep(0.25)
    return AIRuntimeStatus("ollama", available=True, running=False, started=True, message="Ollama start was requested but is not responding yet.")


def ensure_ai_runtime(backend: str, model: str | None = None, *, start: bool = True) -> AIRuntimeStatus:
    if backend == "ollama":
        status = _start_ollama() if start else AIRuntimeStatus("ollama", available=ollama_executable() is not None, running=_ollama_running())
        if model:
            models = _ollama_models() if status.running else []
            status.model = model
            status.model_available = model in models
            if status.running and not status.model_available:
                status.message = f"Ollama is running, but model {model!r} is not pulled."
        return status

    if backend == "mlx":
        if not model:
            try:
                models = list_models("mlx")
            except Exception as exc:
                return AIRuntimeStatus("mlx", available=False, running=False, message=str(exc))
            return AIRuntimeStatus("mlx", available=True, running=bool(models), model_available=None, message=f"{len(models)} cached MLX model(s) found.")
        try:
            if start:
                _load_mlx(model)
            return AIRuntimeStatus("mlx", available=True, running=True, model=model, model_available=True, started=start, message=f"MLX model {model!r} is ready.")
        except Exception as exc:
            return AIRuntimeStatus("mlx", available=False, running=False, model=model, model_available=False, message=str(exc))

    return AIRuntimeStatus(backend, available=False, running=False, model=model, message=f"Unknown AI backend {backend!r}.")


def stop_started_runtime() -> None:
    """Stop an ``ollama serve`` this app started (never one the user was already running)."""
    global _OLLAMA_PROCESS
    process, _OLLAMA_PROCESS = _OLLAMA_PROCESS, None
    if process is None or process.poll() is not None:
        return
    process.terminate()
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        process.kill()


atexit.register(stop_started_runtime)


def ollama_install_hint() -> dict:
    if sys.platform == "darwin":
        return {"url": "https://ollama.com/download/mac", "command": "brew install ollama", "text": "Download Ollama for macOS and open it once."}
    if sys.platform == "win32":
        return {"url": "https://ollama.com/download/windows", "command": "winget install Ollama.Ollama", "text": "Download and run the Ollama installer for Windows."}
    return {"url": "https://ollama.com/download/linux", "command": "curl -fsSL https://ollama.com/install.sh | sh", "text": "Install Ollama with the official script."}


@dataclass
class PullState:
    backend: str = ""
    model: str = ""
    status: str = "idle"  # idle | running | done | error
    message: str = ""
    completed: int = 0
    total: int = 0
    lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def as_dict(self) -> dict:
        percent = round(100 * self.completed / self.total, 1) if self.total else None
        return {"backend": self.backend, "model": self.model, "status": self.status,
                "message": self.message, "completed": self.completed, "total": self.total, "percent": percent}


PULL = PullState()


def _pull_ollama(model: str, state: PullState) -> None:
    import ollama

    for update in ollama.pull(model, stream=True):
        data = update if isinstance(update, dict) else update.model_dump()
        state.message = str(data.get("status") or "")
        if data.get("total"):
            state.total = int(data["total"])
            state.completed = int(data.get("completed") or 0)


def _pull_mlx(model: str, state: PullState) -> None:
    from huggingface_hub import snapshot_download

    state.message = "Downloading from Hugging Face"
    snapshot_download(model)


def start_pull(backend: str, model: str, *, wait: bool = False) -> dict:
    """Download a model in the background (one at a time); poll ``PULL.as_dict()`` for progress."""
    with PULL.lock:
        if PULL.status == "running":
            return PULL.as_dict()
        PULL.backend, PULL.model, PULL.status = backend, model, "running"
        PULL.message, PULL.completed, PULL.total = "Starting download", 0, 0

    def work() -> None:
        try:
            if backend == "ollama":
                status = _start_ollama()
                if not status.running:
                    raise RuntimeError(status.message)
                _pull_ollama(model, PULL)
            elif backend == "mlx":
                _pull_mlx(model, PULL)
            else:
                raise ValueError(f"unknown backend {backend!r}")
            PULL.status, PULL.message = "done", f"{model} is ready."
        except Exception as exc:  # noqa: BLE001 - reported to the UI
            PULL.status, PULL.message = "error", str(exc)

    if wait:
        work()
    else:
        threading.Thread(target=work, daemon=True, name="model-pull").start()
    return PULL.as_dict()


def setup_status(backend: str = "ollama") -> dict:
    """Everything the first-run panel needs: hardware, recommendation, what's installed."""
    from youtube_ready.hardware import recommendation, resolve_model
    from youtube_ready.tools import ffmpeg_status

    rec = recommendation(backend)
    try:
        installed = list_models(backend)
    except Exception:  # noqa: BLE001
        installed = []
    active = resolve_model("auto", backend, installed)
    return {
        "recommendation": rec,
        "installed": installed,
        "recommended_installed": rec["model"] in {m.removesuffix(":latest") for m in installed},
        "auto_model": active,
        "ollama_installed": ollama_executable() is not None,
        "ollama_auto_install": ollama_install_command() is not None,
        "install": INSTALL.as_dict(),
        "transcription": transcription_status(),
        "ollama_running": bool(installed) or (backend == "ollama" and _ollama_running()),
        "install_hint": ollama_install_hint(),
        "ffmpeg": ffmpeg_status(),
        "pull": PULL.as_dict(),
    }


INSTALL = PullState()


_MAC_APP_INSTALL = (
    'set -e; tmp="$(mktemp -d)"; '
    'curl -fsSL https://ollama.com/download/Ollama-darwin.zip -o "$tmp/Ollama.zip"; '
    'ditto -xk "$tmp/Ollama.zip" "$HOME/Applications"; rm -rf "$tmp"; '
    'open -g "$HOME/Applications/Ollama.app"'
)


def ollama_install_command(*, interactive: bool = False) -> list[str] | None:
    """A command that installs Ollama on this OS, or None if it needs the user.

    macOS: Homebrew if present, else the official app into ~/Applications (no admin
    rights needed). Windows: winget. Linux: the official script, which asks for
    sudo, so only when ``interactive`` (a terminal the user is watching).
    """
    if sys.platform == "darwin":
        if shutil.which("brew"):
            return ["brew", "install", "ollama"]
        return ["/bin/sh", "-c", _MAC_APP_INSTALL]
    if sys.platform == "win32":
        if shutil.which("winget"):
            return ["winget", "install", "--id", "Ollama.Ollama", "-e", "--silent",
                    "--accept-source-agreements", "--accept-package-agreements"]
        return None
    if interactive and shutil.which("curl"):
        return ["/bin/sh", "-c", "curl -fsSL https://ollama.com/install.sh | sh"]
    return None


def start_ollama_install(*, wait: bool = False, interactive: bool = False) -> dict:
    command = ollama_install_command(interactive=interactive)
    if command is None:
        hint = ollama_install_hint()
        INSTALL.status, INSTALL.message = "error", f"Automatic install isn't available here. {hint['text']} {hint['url']}"
        return INSTALL.as_dict()
    with INSTALL.lock:
        if INSTALL.status == "running":
            return INSTALL.as_dict()
        INSTALL.backend, INSTALL.model, INSTALL.status = "ollama", "ollama", "running"
        INSTALL.message = "Installing Ollama (this can take a few minutes)"

    def work() -> None:
        try:
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
            if interactive:  # show the installer's own output and sudo prompt
                result = subprocess.run(command, text=True, timeout=1800, creationflags=flags)  # noqa: S603
            else:
                result = subprocess.run(command, capture_output=True, text=True, timeout=1800, creationflags=flags)  # noqa: S603
            if result.returncode != 0 and ollama_executable() is None:
                tail = ((result.stderr or result.stdout or "").strip().splitlines()[-1:]) or [f"exit code {result.returncode}"]
                raise RuntimeError(tail[0])
            status = _start_ollama(timeout=20)
            INSTALL.status = "done"
            INSTALL.message = "Ollama installed." + ("" if status.running else " Open the Ollama app once if it doesn't start.")
        except Exception as exc:  # noqa: BLE001
            INSTALL.status, INSTALL.message = "error", f"Ollama install failed: {exc}"

    if wait:
        work()
    else:
        threading.Thread(target=work, daemon=True, name="ollama-install").start()
    return INSTALL.as_dict()


def transcription_status() -> dict:
    from youtube_ready.transcribe import select_engine

    try:
        engine, model, device, _compute = select_engine("balanced")
    except Exception as exc:  # noqa: BLE001
        return {"engine": None, "label": f"Unavailable ({exc})", "accelerated": False}
    label = {"metal": "Apple Silicon GPU (MLX Whisper)", "cuda": "NVIDIA GPU (faster-whisper)"}.get(device, "CPU (faster-whisper)")
    return {"engine": engine, "device": device, "label": label, "accelerated": device != "cpu"}
