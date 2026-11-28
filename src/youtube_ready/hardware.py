"""Detect what this machine can run and recommend a local model for it.

Gemma 4 is the default family because one model covers both jobs this app has:
text (metadata, chapters, titles) and vision (thumbnail checks, image roles).
Each tier picks the best build format for the hardware:

* Apple Silicon -> MLX builds (Ollama ``gemma4:*-mlx`` tags, or the
  ``mlx-community/*-qat-4bit`` repos for the in-process MLX backend). MLX uses
  the unified memory and Metal directly and is the fastest option on a Mac.
* NVIDIA / CPU  -> QAT 4-bit GGUF builds (``gemma4:*-it-qat``): quantisation-
  aware trained, so they keep close to full quality at 4-bit size.

On a CPU-only machine with plenty of RAM the 26B mixture-of-experts model
(only ~4B parameters active per token) is both better and faster than the
dense 12B, so it is preferred there.
"""
from __future__ import annotations

import ctypes
import os
import platform
import re
import shutil
import subprocess
import sys
from dataclasses import asdict, dataclass

GIB = 1024**3


@dataclass(frozen=True)
class Hardware:
    os: str
    machine: str
    ram_gb: float
    apple_silicon: bool
    gpu_name: str | None
    vram_gb: float

    def as_dict(self) -> dict:
        return asdict(self)


@dataclass(frozen=True)
class ModelTier:
    key: str
    label: str
    ollama_mlx: str
    ollama_gguf: str
    mlx_repo: str
    download_gb: float


TIERS = {
    "e4b": ModelTier("e4b", "Gemma 4 E4B", "gemma4:e4b-mlx", "gemma4:e4b-it-qat", "mlx-community/gemma-4-E4B-it-qat-4bit", 4),
    "12b": ModelTier("12b", "Gemma 4 12B", "gemma4:12b-mlx", "gemma4:12b-it-qat", "mlx-community/gemma-4-12B-it-qat-4bit", 8),
    "26b": ModelTier("26b", "Gemma 4 26B-A4B (MoE)", "gemma4:26b-mlx", "gemma4:26b-a4b-it-qat", "mlx-community/gemma-4-26B-A4B-it-qat-4bit", 16),
    "31b": ModelTier("31b", "Gemma 4 31B", "gemma4:31b-mlx", "gemma4:31b-it-qat", "mlx-community/gemma-4-31B-it-qat-4bit", 19),
}
TIER_ORDER = ("31b", "26b", "12b", "e4b")


def _ram_bytes() -> int:
    try:
        if sys.platform == "darwin":
            return int(subprocess.run(["sysctl", "-n", "hw.memsize"], capture_output=True, text=True, timeout=5).stdout.strip())
        if sys.platform.startswith("linux"):
            with open("/proc/meminfo", encoding="utf-8") as handle:
                for line in handle:
                    if line.startswith("MemTotal:"):
                        return int(line.split()[1]) * 1024
        if os.name == "nt":
            class MemoryStatus(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]
            status = MemoryStatus()
            status.dwLength = ctypes.sizeof(MemoryStatus)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status))  # type: ignore[attr-defined]
            return int(status.ullTotalPhys)
    except (OSError, ValueError, subprocess.SubprocessError, AttributeError):
        pass
    return 8 * GIB


def _nvidia_gpu() -> tuple[str | None, float]:
    if not shutil.which("nvidia-smi"):
        return None, 0.0
    try:
        out = subprocess.run(
            ["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=10,
        ).stdout.strip().splitlines()
    except (OSError, subprocess.SubprocessError):
        return None, 0.0
    best_name, best_mb = None, 0.0
    for line in out:
        name, _, mb = line.rpartition(",")
        try:
            value = float(mb)
        except ValueError:
            continue
        if value > best_mb:
            best_name, best_mb = name.strip(), value
    return best_name, best_mb / 1024


def detect_hardware() -> Hardware:
    machine = platform.machine().lower()
    apple = sys.platform == "darwin" and machine in ("arm64", "aarch64")
    gpu_name, vram = (None, 0.0) if sys.platform == "darwin" else _nvidia_gpu()
    if apple:
        gpu_name = "Apple Silicon (unified memory)"
    return Hardware(
        os={"darwin": "macOS", "win32": "Windows"}.get(sys.platform, "Linux" if sys.platform.startswith("linux") else sys.platform),
        machine=machine,
        ram_gb=round(_ram_bytes() / GIB, 1),
        apple_silicon=apple,
        gpu_name=gpu_name,
        vram_gb=round(vram, 1),
    )


def recommended_tier(hw: Hardware) -> ModelTier:
    if hw.apple_silicon:
        # Unified memory: leave roughly a third for macOS, Whisper and the app.
        ram = hw.ram_gb
        key = "31b" if ram >= 64 else "26b" if ram >= 32 else "12b" if ram >= 16 else "e4b"
    elif hw.vram_gb >= 6:
        vram = hw.vram_gb
        key = "31b" if vram >= 28 else "26b" if vram >= 20 else "12b" if vram >= 10 else "e4b"
    else:
        # CPU only: the MoE model runs ~4B active parameters, so it is quicker than dense 12B.
        key = "26b" if hw.ram_gb >= 32 else "12b" if hw.ram_gb >= 20 else "e4b"
    return TIERS[key]


def model_name_for(tier: ModelTier, backend: str, hw: Hardware) -> str:
    if backend == "mlx":
        return tier.mlx_repo
    return tier.ollama_mlx if hw.apple_silicon else tier.ollama_gguf


def recommendation(backend: str = "ollama", hw: Hardware | None = None) -> dict:
    hw = hw or detect_hardware()
    tier = recommended_tier(hw)
    model = model_name_for(tier, backend, hw)
    if hw.apple_silicon:
        why = f"{hw.ram_gb:g} GB unified memory on Apple Silicon: the MLX build runs on the GPU via Metal."
    elif hw.vram_gb >= 6:
        why = f"{hw.gpu_name} with {hw.vram_gb:g} GB VRAM: the QAT 4-bit build fits on the GPU."
    else:
        why = f"No supported GPU found; {hw.ram_gb:g} GB RAM. Runs on the CPU (slower, but private and free)."
    return {
        "backend": backend,
        "model": model,
        "label": tier.label,
        "download_gb": tier.download_gb,
        "reason": why,
        "hardware": hw.as_dict(),
    }


_GEMMA4_RE = re.compile(r"gemma[-_]?4", re.IGNORECASE)


def _tier_of(name: str) -> str | None:
    lowered = name.lower()
    for key in TIER_ORDER:
        if key in lowered:
            return key
    return None


def resolve_model(requested: str | None, backend: str, installed: list[str], hw: Hardware | None = None) -> str | None:
    """Turn ``"auto"`` (or an empty request) into the best model that is actually installed.

    Preference: the hardware-recommended build, then the largest installed Gemma 4
    that is no bigger than the recommended tier, then anything installed. Returns
    None when nothing is installed, which callers treat exactly like ``--no-ai``.
    """
    if requested and requested.strip().lower() not in ("auto", ""):
        return requested.strip()
    if not installed:
        return None
    hw = hw or detect_hardware()
    tier = recommended_tier(hw)
    wanted = model_name_for(tier, backend, hw)
    normalized = {name.removesuffix(":latest"): name for name in installed}
    if wanted in normalized:
        return normalized[wanted]
    ceiling = TIER_ORDER.index(tier.key)
    gemma = [name for name in installed if _GEMMA4_RE.search(name)]
    for key in TIER_ORDER[ceiling:]:
        matches = [name for name in gemma if _tier_of(name) == key]
        if matches:
            # Prefer MLX builds on Apple Silicon, QAT builds elsewhere.
            preferred = "mlx" if hw.apple_silicon else "qat"
            matches.sort(key=lambda name: (preferred not in name.lower(), name))
            return matches[0]
    return sorted(installed)[0]


def resolve_installed_model(requested: str | None, backend: str) -> str | None:
    """``resolve_model`` against whatever the backend reports as installed right now."""
    if requested and requested.strip().lower() not in ("auto", ""):
        return requested.strip()
    from youtube_ready.metadata import list_models

    try:
        installed = list_models(backend)
    except Exception:  # noqa: BLE001 - backend not running/installed -> heuristic path
        installed = []
    return resolve_model(requested, backend, installed)
