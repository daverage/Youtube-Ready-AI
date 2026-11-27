"""A personal library of thumbnail backgrounds, shared by every session.

Stored locally in ``~/.youtube_ready/backgrounds`` (like custom fonts), so it
survives across videos and never leaves the machine. When a background is used
in a thumbnail it is copied into that session's ``thumbnails/backgrounds``
folder, so a session stays self-contained even if the library item is deleted.
"""

from __future__ import annotations

import re
import uuid
from pathlib import Path

from PIL import Image, ImageOps

_STORE = Path.home() / ".youtube_ready" / "backgrounds"
_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp"}
MAX_WIDTH = 1920


def library_dir() -> Path:
    return _STORE


def _safe_stem(name: str) -> str:
    # Only strip a real image extension: titles like "5.8 GHz" must keep their dot-part.
    base = Path(name).stem if Path(name).suffix.lower() in _SUFFIXES else name
    stem = re.sub(r"[^A-Za-z0-9 ._-]+", "", base).strip().replace(" ", "-").replace(".", "_")
    return stem[:40] or "background"


def list_backgrounds() -> list[dict]:
    directory = library_dir()
    if not directory.is_dir():
        return []
    items = [path for path in directory.iterdir() if path.suffix.lower() in _SUFFIXES and path.is_file()]
    items.sort(key=lambda path: path.stat().st_mtime, reverse=True)
    return [{"name": path.stem.rsplit("--", 1)[0].replace("-", " "), "filename": path.name} for path in items]


def resolve(filename: str) -> Path:
    """Library path for a filename, refusing anything that isn't a direct child."""
    directory = library_dir().resolve()
    path = (directory / Path(filename).name).resolve()
    if path.parent != directory or not path.is_file():
        raise FileNotFoundError(f"unknown background {filename!r}")
    return path


def save_background(image: Image.Image, name: str) -> dict:
    """Store an image (converted to RGB, at most 1920px wide) under a unique name."""
    directory = library_dir()
    directory.mkdir(parents=True, exist_ok=True)
    image = ImageOps.exif_transpose(image).convert("RGB")
    if image.width > MAX_WIDTH:
        image = image.resize((MAX_WIDTH, round(image.height * MAX_WIDTH / image.width)), Image.Resampling.LANCZOS)
    dest = directory / f"{_safe_stem(name)}--{uuid.uuid4().hex[:6]}.jpg"
    image.save(dest, "JPEG", quality=92)
    return {"name": dest.stem.rsplit("--", 1)[0].replace("-", " "), "filename": dest.name}


def add_background_file(source: Path, original_name: str) -> dict:
    try:
        with Image.open(source) as image:
            image.load()
            return save_background(image, original_name)
    except (OSError, ValueError) as exc:
        raise ValueError("Choose a readable JPEG, PNG or WebP image.") from exc


def delete_background(filename: str) -> None:
    resolve(filename).unlink()


def copy_into_session(filename: str, session_thumbnails: Path) -> Path:
    """Copy a library background next to the session's renders and return it."""
    source = resolve(filename)
    folder = session_thumbnails / "backgrounds"
    folder.mkdir(parents=True, exist_ok=True)
    dest = folder / source.name
    if not dest.is_file():
        dest.write_bytes(source.read_bytes())
    return dest
