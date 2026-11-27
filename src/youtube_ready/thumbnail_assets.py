"""Local image preparation. No model downloads or source-file writes."""
from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


def _native_person_mask(image, cache_dir: Path):
    """Use Apple's on-device model when available; compilation stays in cache."""
    if sys.platform != "darwin" or not shutil.which("swiftc"):
        return None
    from PIL import Image

    source = Path(__file__).parent / "assets" / "person_mask.swift"
    if not source.is_file():
        return None
    native_cache = Path(tempfile.gettempdir()) / "youtube-ready-native"
    native_cache.mkdir(parents=True, exist_ok=True)
    version = hashlib.sha256(source.read_bytes()).hexdigest()[:12]
    binary = native_cache / f"person-mask-{version}"
    try:
        if not binary.is_file():
            # /usr/bin/swiftc may just be an installer stub. Do not prompt for
            # developer-tool installation from a thumbnail render.
            ready = subprocess.run(["xcode-select", "-p"], capture_output=True, timeout=5)
            if ready.returncode != 0:
                return None
            subprocess.run(["swiftc", "-module-cache-path", str(native_cache / "swift-modules"),
                            str(source), "-o", str(binary)], check=True, capture_output=True, timeout=120)
        with tempfile.TemporaryDirectory(prefix="person-", dir=native_cache) as folder:
            original, output = Path(folder) / "source.png", Path(folder) / "mask.png"
            image.convert("RGB").save(original)
            subprocess.run([str(binary.resolve()), str(original.resolve()), str(output.resolve())],
                           check=True, capture_output=True, timeout=60)
            with Image.open(output) as result:
                alpha = result.convert("L").resize(image.size)
            coverage = sum(alpha.getdata()) / (255 * image.width * image.height)
            return alpha if .03 < coverage < .95 else None
    except (OSError, subprocess.SubprocessError):
        return None


def face_regions(image) -> list[tuple[float, float, float, float]]:
    """Best-effort face boxes; not a claim about identity or eye contact."""
    try:
        import cv2
        import numpy as np

        rgb = image.convert("RGB")
        rgb.thumbnail((640, 640))
        gray = cv2.cvtColor(np.array(rgb), cv2.COLOR_RGB2GRAY)
        cascade = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
        faces = cascade.detectMultiScale(gray, scaleFactor=1.1, minNeighbors=5, minSize=(25, 25))
        return [(x / rgb.width, y / rgb.height, w / rgb.width, h / rgb.height) for x, y, w, h in faces]
    except Exception:
        return []


def _grabcut(image):
    """Conservative foreground proposal. Reject empty, tiny and near-full masks."""
    import cv2
    import numpy as np
    from PIL import Image, ImageFilter

    small = image.convert("RGB")
    small.thumbnail((640, 640))
    rgb = np.array(small)
    h, w = rgb.shape[:2]
    if min(h, w) < 32:
        return None
    mask = np.zeros((h, w), np.uint8)
    inset_x, inset_y = max(2, int(w * .035)), max(2, int(h * .025))
    faces = face_regions(small)
    if faces:
        # Seed a presenter rather than treating the entire middle of the room
        # as probable foreground (which often cuts out the curtains too).
        fx, fy, fw, fh = max(faces, key=lambda box: box[2] * box[3])
        x, y, face_w, face_h = int(fx * w), int(fy * h), max(1, int(fw * w)), max(1, int(fh * h))
        cx = x + face_w // 2
        left, right = max(1, cx - face_w * 2), min(w - 1, cx + face_w * 2)
        top = max(1, y - int(face_h * .25))
        mask[top:h - 1, left:right] = cv2.GC_PR_BGD
        cv2.ellipse(mask, (cx, min(h - 1, y + int(face_h * 2.3))),
                    (int(face_w * 1.7), int(face_h * 1.9)), 0, 0, 360, cv2.GC_PR_FGD, -1)
        cv2.ellipse(mask, (cx, y + face_h // 2), (max(1, int(face_w * .55)), max(1, int(face_h * .6))),
                    0, 0, 360, cv2.GC_PR_FGD, -1)
        mask[y + face_h // 4:y + 3 * face_h // 4, x + face_w // 4:x + 3 * face_w // 4] = cv2.GC_FGD
        mask[:top] = mask[h - 1:] = cv2.GC_BGD
        mask[:, :left] = mask[:, right:] = cv2.GC_BGD
        mode, rect = cv2.GC_INIT_WITH_MASK, None
    else:
        mode, rect = cv2.GC_INIT_WITH_RECT, (inset_x, inset_y, w - 2 * inset_x, h - 2 * inset_y)
    cv2.grabCut(rgb, mask, rect, np.zeros((1, 65), np.float64), np.zeros((1, 65), np.float64), 4, mode)
    foreground = np.isin(mask, [cv2.GC_FGD, cv2.GC_PR_FGD]).astype("uint8")
    area = float(foreground.mean())
    if area < .08 or area > .88:
        return None
    # Reject speckles. Presenter masks keep the face-connected component;
    # object-only images can retain several substantial source objects.
    count, labels, stats, _ = cv2.connectedComponentsWithStats(foreground)
    if count < 2 or max(stats[1:, cv2.CC_STAT_AREA]) / (w * h) < .05:
        return None
    if faces:
        subject_label = int(labels[min(h - 1, y + face_h // 2), min(w - 1, cx)])
        if subject_label == 0:
            return None
        foreground = (labels == subject_label).astype("uint8")
    else:
        keep = [index for index in range(1, count) if stats[index, cv2.CC_STAT_AREA] / (w * h) >= .01]
        foreground = np.isin(labels, keep).astype("uint8")
    alpha = Image.fromarray(foreground * 255).resize(image.size, Image.Resampling.LANCZOS)
    return alpha.filter(ImageFilter.GaussianBlur(.6))


def prepared_subject(path: Path, cache_dir: Path, *, cutout: bool = True):
    """Return an RGBA image and preparation note. Failed masks become photo cards.

    A user-provided local ONNX model enables rembg without implicit downloads.
    Otherwise OpenCV proposes a mask; neither dependency is required.
    """
    from PIL import Image, ImageOps

    with Image.open(path) as source:
        image = ImageOps.exif_transpose(source).convert("RGBA")
    if not cutout:
        return image, "photo"
    if image.getchannel("A").getextrema()[0] < 255:
        return image, "supplied transparency"
    model_path = os.environ.get("YOUTUBE_READY_CUTOUT_MODEL", "")
    model = Path(model_path).expanduser() if model_path else None
    model_stamp = str(model.stat().st_mtime_ns) if model and model.is_file() else "none"
    digest = hashlib.sha256(path.read_bytes() + f"cutout-v5:{sys.platform}:{model_path}:{model_stamp}".encode()).hexdigest()[:24]
    cached = cache_dir / f"{digest}.png"
    if cached.is_file():
        with Image.open(cached) as source:
            note = cached.with_suffix(".txt")
            return source.convert("RGBA"), note.read_text(encoding="utf-8") if note.is_file() else "cached local cutout"
    alpha = None
    method = "local model cutout"
    if model and model.is_file():
        try:
            from rembg import new_session, remove

            result = remove(image, session=new_session("u2net_custom", model_path=str(model)))
            alpha = result.getchannel("A")
            if alpha.getextrema() == (255, 255) or alpha.getbbox() is None:
                alpha = None
        except Exception:
            alpha = None
    if alpha is None:
        if face_regions(image):
            alpha = _native_person_mask(image, cache_dir)
            if alpha is not None:
                method = "macOS on-device subject cutout (person + held objects)"
    if alpha is None:
        try:
            alpha = _grabcut(image)
            method = "approximate OpenCV cutout — check edges"
        except Exception:
            alpha = None
    if alpha is None:
        return image, "photo card — no reliable local cutout"
    image.putalpha(alpha)
    cache_dir.mkdir(parents=True, exist_ok=True)
    image.save(cached)
    cached.with_suffix(".txt").write_text(method, encoding="utf-8")
    return image, method


def reference_palette(path: Path) -> tuple[str, str]:
    """Read actual colours from a reference; do not borrow its subjects or claims."""
    from PIL import Image, ImageOps
    import colorsys

    with Image.open(path) as source:
        image = ImageOps.exif_transpose(source).convert("RGB")
        image.thumbnail((128, 128))
        palette = image.quantize(colors=8).convert("RGB").getcolors(128 * 128) or []
    colours = [colour for _, colour in sorted(palette, reverse=True)]
    background = min(colours, key=lambda c: sum(c)) if colours else (21, 25, 35)
    accent = max(colours, key=lambda c: colorsys.rgb_to_hsv(*(v / 255 for v in c))[1]
                 * colorsys.rgb_to_hsv(*(v / 255 for v in c))[2]) if colours else (255, 219, 69)
    # Reserve colour for accents; pale or dark samples are unhelpful highlights.
    if max(accent) < 100 or max(accent) - min(accent) < 35:
        accent = (255, 219, 69)
    return "#%02x%02x%02x" % background, "#%02x%02x%02x" % accent


def inspect_reference_style(path: Path, model: str | None, backend: str) -> dict:
    """Optional local vision examines design grammar, never copies source content."""
    import json
    from youtube_ready.thumbnails import VISION_MODEL_RE
    from youtube_ready.metadata import _extract_json_object

    fallback = {"method": "palette", "note": "Colours sampled locally. Choose the layout and typography using the composition controls."}
    if not model or not VISION_MODEL_RE.search(model):
        return fallback
    prompt = '''Inspect this thumbnail's STYLE ONLY. Do not identify, copy or propose its people, products, words or factual claims.
Return one small JSON object: {"preset":"natural|editorial|focus|product_hero|presenter_product|evidence|comparison|cutout_blur","text_position":"left|right|top|bottom","text_case":"original|uppercase","text_style":"outline|panel|plain","background":"#RRGGBB","accent":"#RRGGBB","text_color":"#RRGGBB","text_align":"left|center|right","text_scale":1.0,"text_bounds":{"x":0.05,"y":0.05,"width":0.5,"height":0.3}}.
Use normalized 0–1 coordinates for the actual headline rectangle; text_scale ranges 0.6–1.5. Sample actual background, highlight and main lettering colours. Describe the actual composition and typography, not what you think would get clicks.'''
    try:
        if backend == "ollama":
            import ollama
            response = ollama.chat(model=model, messages=[{"role": "user", "content": prompt, "images": [str(path)]}], format="json")
            text = response["message"]["content"]
        elif backend == "mlx":
            from youtube_ready.metadata import _generate_mlx_vlm, _load_mlx
            kind, bundle = _load_mlx(model)
            if kind != "vlm":
                return fallback
            text = _generate_mlx_vlm(bundle, prompt, images=[str(path)])
        else:
            return fallback
        raw = json.loads(_extract_json_object(text))
        allowed = {"preset": {"natural", "editorial", "focus", "product_hero", "presenter_product", "evidence", "comparison", "cutout_blur"},
                   "text_position": {"left", "right", "top", "bottom"}, "text_case": {"original", "uppercase"},
                   "text_style": {"outline", "panel", "plain"}}
        result = {key: raw[key] for key, values in allowed.items() if raw.get(key) in values}
        for key in ("background", "accent", "text_color", "text_bounds", "text_scale", "text_align"):
            if key in raw:
                result[key] = raw[key]
        if not result:
            return fallback
        return {**result, "method": "local_vision", "note": "Local vision estimated the reference's layout and typography; only supported layouts were applied."}
    except Exception:
        return fallback


def corrected_subject(path: Path, cache_dir: Path, mask_name: str | None = None, *, cutout=True):
    """Use an immutable local correction mask, leaving source pixels untouched."""
    from PIL import Image, ImageOps
    if cutout and mask_name and Path(mask_name).name == mask_name:
        mask_path = cache_dir / mask_name
        if mask_path.is_file():
            with Image.open(path) as source, Image.open(mask_path) as mask:
                image = ImageOps.exif_transpose(source).convert("RGBA")
                image.putalpha(mask.convert("L").resize(image.size))
                return image, "Manually refined cutout"
    return prepared_subject(path, cache_dir, cutout=cutout)


def cutout_outline_mask(cache_dir: Path, mask_name: str | None):
    """Return the pre-smoothing silhouette saved alongside a corrected mask."""
    from PIL import Image

    if not mask_name or Path(mask_name).name != mask_name:
        return None
    path = cache_dir / (Path(mask_name).stem + "-outline.png")
    if path.is_file():
        with Image.open(path) as image:
            return image.convert("L")
    return None


def paint_cutout_mask(mask, strokes):
    """Blend radial brushes into alpha; feather=0 preserves hard brush edges."""
    import math
    from PIL import Image

    group = None
    for index, stamp in enumerate(strokes):
        x, y, radius, mode, feather = stamp[:5]
        stroke_id = stamp[5] if len(stamp) > 5 else index
        if index == 0 or group != (stroke_id, mode):
            group = (stroke_id, mode)
            baseline = mask.copy().load()
            coverage = Image.new("L", mask.size).load()
        pixels = mask.load()
        cx, cy, r = x * mask.width, y * mask.height, radius * mask.width
        target = 255 if mode == "restore" else 0
        outer = r * (1 + .5 * feather)
        core = r * (max(.65, 1 - feather) if mode == "smooth" else 1 - feather)
        falloff = outer - core
        sample_step = max(1, round(r * .24))
        samples = tuple(zip(range(-2 * sample_step, 3 * sample_step, sample_step), (1, 4, 6, 4, 1)))

        def smoothed(x, y):
            total = 0
            for dy, wy in samples:
                sy = min(mask.height - 1, max(0, y + dy))
                for dx, wx in samples:
                    sx = min(mask.width - 1, max(0, x + dx))
                    total += baseline[sx, sy] * wx * wy
            return total / 256

        for py in range(max(0, math.floor(cy-outer)), min(mask.height, math.ceil(cy+outer)+1)):
            for px in range(max(0, math.floor(cx-outer)), min(mask.width, math.ceil(cx+outer)+1)):
                distance = math.hypot(px-cx, py-cy)
                strength = min(1, max(0, (outer-distance)/falloff)) if feather else int(distance <= r)
                strength = strength * strength * (3 - 2 * strength)
                weight = round(255*strength)
                if weight > coverage[px, py]:
                    coverage[px, py] = weight
                    original = baseline[px, py]
                    destination = smoothed(px, py) if mode == "smooth" else target
                    pixels[px, py] = round(original + (destination-original)*weight/255)
    return mask
