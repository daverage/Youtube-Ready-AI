"""Locate external media tools, with a bundled fallback so end users needn't install FFmpeg.

Order: an ``ffmpeg`` on PATH (the user's own, usually newest), then the static
binary shipped by the ``imageio-ffmpeg`` wheel (a base dependency, available
for Windows, macOS and Linux). Duration probing uses PyAV, which
faster-whisper already depends on, so ``ffprobe`` is never required.
"""
from __future__ import annotations

import shutil
from functools import lru_cache
from pathlib import Path


@lru_cache(maxsize=1)
def ffmpeg_path() -> str | None:
    found = shutil.which("ffmpeg")
    if found:
        return found
    try:
        import imageio_ffmpeg

        bundled = imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:  # noqa: BLE001 - not installed, or no binary for this platform
        return None
    return bundled if bundled and Path(bundled).is_file() else None


def ffmpeg_status() -> dict:
    path = ffmpeg_path()
    if path is None:
        return {"available": False, "path": None, "source": None}
    return {"available": True, "path": path, "source": "system" if shutil.which("ffmpeg") == path else "bundled"}


def probe_duration(video_path: str | Path) -> float:
    """Media duration in seconds, or 0.0 if it can't be read."""
    try:
        import av

        with av.open(str(video_path)) as container:
            if container.duration:
                return float(container.duration) / 1_000_000  # av.time_base
            stream = next(iter(container.streams.video), None) or next(iter(container.streams.audio), None)
            if stream is not None and stream.duration and stream.time_base:
                return float(stream.duration * stream.time_base)
    except Exception:  # noqa: BLE001
        pass
    return 0.0
