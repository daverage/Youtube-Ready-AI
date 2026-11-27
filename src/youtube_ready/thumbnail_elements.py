"""Simple graphic elements (arrow, circle, box, underline) for thumbnails.

Each element is drawn once into a transparent PNG and then used like any other
image layer, so the renderer, layer tools and undo all work on it unchanged.
"""

from __future__ import annotations

import math
from pathlib import Path

from PIL import Image, ImageDraw

ELEMENT_KINDS = ("arrow", "circle", "box", "underline")
# Default placement (normalized canvas region) per element.
ELEMENT_BOUNDS = {
    "arrow": (.55, .35, .22, .3),
    "circle": (.4, .25, .3, .45),
    "box": (.35, .25, .3, .45),
    "underline": (.08, .42, .38, .08),
}
_SIZE = {"arrow": (600, 800), "circle": (800, 800), "box": (800, 800), "underline": (1000, 160)}


def _rgb(color: str) -> tuple[int, int, int]:
    value = color.lstrip("#")
    if len(value) != 6:
        raise ValueError("colour must be #rrggbb")
    return tuple(int(value[i:i + 2], 16) for i in (0, 2, 4))


def draw_element(kind: str, color: str, path: Path) -> Path:
    if kind not in ELEMENT_KINDS:
        raise ValueError(f"unknown element {kind!r}")
    fill = (*_rgb(color), 255)
    outline = (0, 0, 0, 255)
    width, height = _SIZE[kind]
    image = Image.new("RGBA", (width, height))
    draw = ImageDraw.Draw(image)
    if kind == "arrow":
        # A chunky downward-pointing arrow, the classic "look here" mark.
        cx = width / 2
        shaft = [(cx - 85, 40), (cx + 85, 40), (cx + 85, height * .55), (cx - 85, height * .55)]
        head = [(40, height * .5), (width - 40, height * .5), (cx, height - 40)]
        for shape in (shaft, head):
            draw.polygon(shape, fill=fill, outline=outline, width=14)
        draw.rectangle((cx - 78, height * .5 - 10, cx + 78, height * .55 + 12), fill=fill)
    elif kind == "circle":
        draw.ellipse((40, 40, width - 40, height - 40), outline=outline, width=70)
        draw.ellipse((52, 52, width - 52, height - 52), outline=fill, width=46)
    elif kind == "box":
        draw.rounded_rectangle((40, 40, width - 40, height - 40), radius=40, outline=outline, width=70)
        draw.rounded_rectangle((52, 52, width - 52, height - 52), radius=34, outline=fill, width=46)
    else:  # underline: a slightly tilted brush-like stroke
        points = [(30 + i * (width - 60) / 20, height / 2 + 18 * math.sin(i / 3)) for i in range(21)]
        draw.line(points, fill=outline, width=78, joint="curve")
        draw.line(points, fill=fill, width=54, joint="curve")
    path.parent.mkdir(parents=True, exist_ok=True)
    image.save(path)
    return path
