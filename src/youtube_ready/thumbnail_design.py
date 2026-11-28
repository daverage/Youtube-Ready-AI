"""Executable, source-grounded thumbnail layouts and small-size checks."""
from __future__ import annotations

import json
import math
import re
from pathlib import Path

from youtube_ready.models import ThumbnailDesign, ThumbnailLayer, ThumbnailRegion, ThumbnailVariant
from youtube_ready.thumbnail_assets import face_regions, prepared_subject, corrected_subject, cutout_outline_mask, reference_palette

PRESET_LABELS = {
    "feature_closeup": "Feature close-up",
    "in_use": "In use",
    "product_detail": "Whole product + detail",
    "test_result": "Test result",
    "natural": "Strong photograph", "editorial": "Photo + headline", "focus": "Subject close-up",
    "product_hero": "Product hero", "presenter_product": "Presenter + product",
    "evidence": "Evidence first", "comparison": "Two-product comparison",
    "cutout_blur": "Subject cutout + blurred background",
    "big_statement": "Big statement",
    "time_later": "Time later verdict",
    "banner_statement": "Banner statement",
    "versus": "Versus",
    "diagonal_hero": "Product diagonal hero",
}


def region(x, y, width, height):
    return ThumbnailRegion(x=x, y=y, width=width, height=height)


def source_paths(variant: ThumbnailVariant) -> dict[str, Path]:
    paths = {"frame": Path(variant.frame_path)} if variant.frame_path else {}
    for asset in variant.source_assets.get("uploaded_assets", []):
        if isinstance(asset, dict) and asset.get("path") and asset.get("role") != "reference":
            paths[Path(asset["path"]).name] = Path(asset["path"])
    return paths


def available_presets(variant: ThumbnailVariant) -> list[str]:
    assets = variant.source_assets.get("uploaded_assets", [])
    roles = [a.get("role") for a in assets if isinstance(a, dict)]
    choices = ["natural", "editorial", "focus"]
    if variant.frame_path or "person" in roles or "product" in roles:
        choices.append("cutout_blur")
    if variant.frame_path:
        choices += ["big_statement", "banner_statement"]
        if detect_format(variant) == "time_later":
            choices.append("time_later")
    if "product" in roles:
        choices.append("diagonal_hero")
    if roles.count("product") >= 2 or ("product" in roles and detect_format(variant) == "versus"):
        choices.append("versus")
    if "product" in roles:
        choices += ["product_hero", "presenter_product"]
    if any(r in roles for r in ("result", "screenshot", "chart")):
        choices += ["evidence"]
    visual_layout = variant.visual_layout if variant.visual_layout_frame == variant.frame_path and variant.frame_path else ""
    if "detail" in roles or visual_layout == "feature_closeup":
        choices.append("feature_closeup")
    if "demo" in roles or visual_layout == "in_use":
        choices.append("in_use")
    if "product" in roles and "detail" in roles:
        choices.append("product_detail")
    if "result" in roles or "chart" in roles:
        choices.append("test_result")
    # Two photographs alone do not establish a factual comparison.
    if roles.count("product") >= 2 and any(word in (variant.title + " " + variant.audience_promise).lower()
                                          for word in (" vs ", "versus", "compar", "better", "upgrade")):
        choices += ["comparison"]
    return choices


def planned_preset(variant: ThumbnailVariant) -> str:
    """Translate a composition recommendation into an asset-supported template."""
    available = available_presets(variant)
    plan = variant.composition
    layout = plan.layout.lower() if plan and plan.layout else ""
    verified_layout = variant.visual_layout if variant.visual_layout_frame == variant.frame_path else ""
    layout = verified_layout or layout
    if layout in {"feature_closeup", "in_use", "product_detail", "test_result"}:
        preferred = [layout]
    elif "compar" in layout or "versus" in layout:
        preferred = ["comparison", "product_hero"]
    elif any(word in layout for word in ("evidence", "result", "screen")):
        preferred = ["evidence"]
    elif "presenter_left" in layout or ("presenter" in layout and "product" in layout):
        preferred = ["presenter_product"]
    elif "person" in layout or "presenter" in layout:
        preferred = ["big_statement", "cutout_blur", "editorial"] if variant.overlay_text.strip() else ["focus"]
    else:
        preferred = [{"search": "product_hero", "browse": "presenter_product", "outcome": "evidence"}.get(variant.strategy)]
    if variant.strategy == "outcome":
        preferred += ["test_result"]
    elif variant.strategy == "search":
        preferred += ["product_detail", "feature_closeup"]
    elif variant.strategy == "browse":
        preferred += ["in_use", "big_statement"] if variant.overlay_text.strip() else ["in_use"]
    if variant.overlay_text.strip():
        preferred = FORMAT_PRESETS.get(detect_format(variant), []) + preferred
    fallback = "editorial" if variant.overlay_text.strip() else "natural"
    return next((preset for preset in preferred if preset in available), fallback)


def diversify_presets(variants: list[ThumbnailVariant]) -> list[str]:
    """Pick a preset per option so the three options are different *formats*,
    not one layout with different words. Each keeps its own best choice when
    it is unique; later duplicates fall back to their next supported preset."""
    chosen: list[str] = []
    for variant in variants:
        first = planned_preset(variant)
        if first not in chosen:
            chosen.append(first)
            continue
        ranked = FORMAT_PRESETS.get(detect_format(variant), []) + list(DIVERSITY_ORDER)
        available = available_presets(variant)
        chosen.append(next((preset for preset in ranked if preset in available and preset not in chosen), first))
    return chosen


# Headline formats recurring in well-performing thumbnails (see THUMBNAIL_RESEARCH.md).
FORMAT_PRESETS = {
    "time_later": ["time_later", "banner_statement"],
    "versus": ["versus", "comparison"],
    "question": ["big_statement"],
    "number": ["banner_statement", "big_statement"],
    "statement": ["banner_statement", "big_statement"],
}
DIVERSITY_ORDER = ("big_statement", "banner_statement", "diagonal_hero", "cutout_blur", "presenter_product",
                   "product_hero", "in_use", "editorial", "focus", "natural")
_NUMBER_WORDS = r"(?:\d+|a|one|two|three|four|five|six|seven|eight|nine|ten|twelve)"
_TIME_LATER = re.compile(rf"\b{_NUMBER_WORDS}\s+(?:day|week|month|year|hour)s?\b.*\blater\b", re.IGNORECASE)
_VERSUS = re.compile(r"\bvs\.?\b|\bversus\b", re.IGNORECASE)
_NUMBER = re.compile(r"[$£€]\s?\d|\b\d+\s?(?:%|x|k)\b|\b\d{2,}\b", re.IGNORECASE)


def detect_format(variant: ThumbnailVariant) -> str:
    """Classify the headline into a known thumbnail format; the overlay wins,
    the title only decides versus/time-later when the overlay is silent."""
    overlay = variant.overlay_text.strip()
    for text in (overlay, variant.title):
        if _TIME_LATER.search(text):
            return "time_later"
        if _VERSUS.search(text):
            return "versus"
    if overlay.endswith("?"):
        return "question"
    if _NUMBER.search(overlay):
        return "number"
    return "statement"


def _time_emphasis(text: str) -> list[str]:
    match = re.search(rf"\b({_NUMBER_WORDS})\s+((?:day|week|month|year|hour)s?)\b", text, re.IGNORECASE)
    return [_emphasis_key(match.group(1)), _emphasis_key(match.group(2))] if match else auto_emphasis(text)


def _subject_side(variant: ThumbnailVariant) -> str:
    """Which half the presenter's face is in, so text can take the other half."""
    try:
        from PIL import Image, ImageOps

        with Image.open(variant.frame_path) as image:
            faces = face_regions(ImageOps.exif_transpose(image))
        if faces:
            x, _, w, _ = max(faces, key=lambda face: face[2] * face[3])
            return "left" if x + w / 2 < .5 else "right"
    except (OSError, TypeError, ValueError):
        pass
    return "left"


def _bold_base(design: ThumbnailDesign, variant: ThumbnailVariant) -> str:
    """Shared look for the bold presets: sharp cut-out subject over a darker,
    cooler, softened copy of the scene. Returns the side the text should use."""
    design.background_mode = "blur"
    design.blur_radius = 6
    design.background_brightness = .5
    design.background_adjustments.saturation = .85
    design.background_adjustments.warmth = -.5
    design.background_adjustments.contrast = 1.1
    design.subject_adjustments.contrast = 1.08
    design.subject_adjustments.saturation = 1.1
    design.text_case = "uppercase"
    design.auto_text_placement = False
    design.text_color = "#ffffff"
    design.text_accent_first_line = False
    design.layers.append(subject_layer(variant, shadow=True))
    return "left" if _subject_side(variant) == "right" else "right"


def _portrait_crop(path: Path) -> ThumbnailRegion:
    from PIL import Image, ImageOps
    try:
        with Image.open(path) as image:
            faces = face_regions(ImageOps.exif_transpose(image))
        if faces:
            x, y, w, h = max(faces, key=lambda box: box[2] * box[3])
            left, top = max(0, x - w * .9), max(0, y - h * .4)
            right, bottom = min(1, x + w * 1.9), min(1, y + h * 4.0)
            return region(left, top, right - left, bottom - top)
    except Exception:
        pass
    return ThumbnailRegion()


_EMPHASIS_SKIP = {"the", "a", "an", "is", "this", "that", "it", "of", "to", "in", "on", "and", "or", "for", "with",
                  "how", "why", "what", "my", "your", "i", "you", "we", "be", "are", "was", "do", "does", "can"}


def auto_emphasis(text: str) -> list[str]:
    """Highlight the payload: the second half of the headline, the way bold
    thumbnails stack a white set-up over a coloured punchline
    ("HOW SMART | IS THIS GUITAR?"). Deterministic, no model needed."""
    words = [word for word in text.split() if _emphasis_key(word)]
    if not words:
        return []
    tail = words[-(len(words) - len(words) // 2):] if len(words) > 2 else words[-1:]
    if all(_emphasis_key(word) in _EMPHASIS_SKIP for word in tail):
        tail = words[-1:]
    return list(dict.fromkeys(_emphasis_key(word) for word in tail))


def subject_layer(variant: ThumbnailVariant, *, shadow: bool = False, layer_id: str | None = None) -> ThumbnailLayer:
    """The presenter/subject cut out of the frame as its own full-canvas layer,
    aligned exactly with the background photo so it can be moved, scaled and
    styled independently (like duplicating + masking a layer in an editor)."""
    import uuid

    crop = variant.crop
    if (crop.width >= 1 and crop.height >= 1) and variant.frame_path and Path(variant.frame_path).is_file():
        from PIL import Image, ImageOps
        from youtube_ready.render import compute_crop_box

        with Image.open(variant.frame_path) as image:
            crop = compute_crop_box(ImageOps.exif_transpose(image).size, variant.focal_x, variant.focal_y, 1)
    return ThumbnailLayer(layer_id=layer_id or f"subject-{uuid.uuid4().hex[:6]}", source_key="frame", role="subject",
                          source_crop=ThumbnailRegion.model_validate(crop.model_dump()), fit="cover", cutout=True,
                          shadow=shadow)


def make_design(variant: ThumbnailVariant, preset: str, *, reference: Path | None = None) -> ThumbnailDesign:
    if preset not in available_presets(variant):
        raise ValueError("This layout needs suitable source assets or a supported comparison title.")
    assets = variant.source_assets.get("uploaded_assets", [])
    products = [a for a in assets if a.get("role") == "product"]
    people = [a for a in assets if a.get("role") == "person"]
    evidence = [a for a in assets if a.get("role") in {"result", "screenshot", "chart"}]
    key = lambda asset: Path(asset["path"]).name
    design = ThumbnailDesign(preset=preset, concept=PRESET_LABELS[preset])
    if reference is not None:
        design.background, design.accent = reference_palette(reference)
        design.reference_key = reference.name
    elif variant.design:
        design.background, design.accent = variant.design.background, variant.design.accent
        design.reference_key = variant.design.reference_key
        design.reference_style = variant.design.reference_style.copy()
        design.text_case = variant.design.text_case
        design.text_style = variant.design.text_style
    design.background_mode = "photo" if preset in {"natural", "focus"} else "solid"
    if preset == "natural":
        design.text_bounds = region(.05, .08, .44, .3)
        design.hypothesis = "A clear source photograph feels immediate and credible."
    elif preset == "focus":
        design.text_bounds = region(.05, .62, .65, .23)
        design.hypothesis = "A tighter crop makes the actual subject easier to recognise at feed size."
    elif preset == "big_statement":
        # Presenter cut out sharp over a darker, cooler, softened copy of the
        # scene; a huge stacked headline on the free side with the punchline in
        # a warm gradient, a drop shadow and an underline swoosh.
        side = _bold_base(design, variant)
        design.text_style = "outline"
        design.text_outline_width = 9
        design.text_align = "center"
        design.text_scale = 1.35
        design.text_line_spacing = 1.02
        design.text_bounds = region(.5, .07, .47, .72) if side == "right" else region(.03, .07, .47, .72)
        design.accent, design.accent_2 = "#ffd21f", "#ff7a00"
        design.text_gradient = design.text_shadow = design.text_underline = True
        design.text_hierarchy = True
        design.text_emphasis = auto_emphasis(variant.overlay_text)
        design.hypothesis = "A sharp presenter against a darker scene plus a few huge words reads instantly at feed size."
    elif preset == "time_later":
        # "2 WEEKS LATER": the elapsed time is the hook, so it is the biggest,
        # brightest element, on tilted colour blocks for energy.
        side = _bold_base(design, variant)
        design.text_style = "banner"
        design.text_rotation = -4
        design.text_align = "left" if side == "left" else "right"
        design.text_scale = 1.3
        design.text_line_spacing = 1.0
        design.text_bounds = region(.04, .1, .5, .62) if side == "left" else region(.46, .1, .5, .62)
        design.accent, design.text_panel_color = "#ffd21f", "#d7261e"
        design.text_shadow = True
        design.text_emphasis = _time_emphasis(variant.overlay_text)
        design.hypothesis = "Elapsed time promises an honest long-term verdict; make the number the first thing read."
    elif preset == "banner_statement":
        # Short statement on tilted solid blocks ("I FINALLY TRIED IT").
        side = _bold_base(design, variant)
        design.text_style = "banner"
        design.text_rotation = -3
        design.text_align = "left" if side == "left" else "right"
        design.text_scale = 1.2
        design.text_line_spacing = 1.0
        design.text_bounds = region(.04, .08, .5, .66) if side == "left" else region(.46, .08, .5, .66)
        design.accent, design.text_panel_color = "#ffd21f", "#111318"
        design.text_shadow = True
        design.text_hierarchy = True
        design.text_emphasis = auto_emphasis(variant.overlay_text)
        design.hypothesis = "Solid colour blocks keep a short statement readable over any scene at sidebar size."
    elif preset == "versus":
        # Two items left/right at equal size, a big VS badge between them and the
        # stakes (e.g. prices) across the top.
        design.background_mode = "blur" if variant.frame_path else "solid"
        design.background_brightness = .45
        design.text_case = "uppercase"
        design.text_style = "banner"
        design.text_align = "center"
        design.text_bounds = region(.06, .03, .88, .24)
        design.auto_text_placement = False
        design.accent, design.text_panel_color = "#ffd21f", "#111318"
        design.badge = "vs"
        items = [key(asset) for asset in products[:2]]
        if len(items) < 2 and variant.frame_path:
            items = ["frame"] + items
        for index, source in enumerate(items[:2]):
            design.layers.append(ThumbnailLayer(layer_id=f"versus-{index}", source_key=source,
                                                role="product" if source != "frame" else "subject",
                                                bounds=region(.01 + index * .53, .22, .46, .78), outline=True,
                                                shadow=True))
        design.text_emphasis = auto_emphasis(variant.overlay_text)
        design.hypothesis = "Two real items at equal size with a VS badge makes the comparison instant."
    elif preset == "diagonal_hero":
        # The product itself, large and angled across the frame with a glow.
        side = _bold_base(design, variant)
        design.layers = [layer for layer in design.layers if layer.role != "subject"]
        if products:
            design.layers.append(ThumbnailLayer(layer_id="hero-product", source_key=key(products[0]), role="product",
                                                bounds=region(.3, .08, .68, .9) if side == "left" else region(.02, .08, .68, .9),
                                                rotation=-18 if side == "left" else 18, glow=True, shadow=True))
        design.text_style = "outline"
        design.text_outline_width = 9
        design.text_scale = 1.25
        design.text_align = "left" if side == "left" else "right"
        design.text_bounds = region(.04, .08, .42, .7) if side == "left" else region(.54, .08, .42, .7)
        design.accent, design.accent_2 = "#ffd21f", "#ff7a00"
        design.text_gradient = design.text_shadow = True
        design.text_hierarchy = True
        design.text_emphasis = auto_emphasis(variant.overlay_text)
        design.hypothesis = "A big, angled product shot makes the gear itself the hook."
    elif preset == "cutout_blur":
        design.background_mode = "blur"
        design.subject_outline = True  # normalize_cutouts turns this into per-layer outlines
        design.text_case = "uppercase"
        design.text_style = "panel"
        design.text_bounds = region(.045, .06, .64, .34)
        design.hypothesis = "Sharp source subjects, white separation outlines and a softer background make the presenter and product easier to identify."
        if products:
            presenter = key(people[0]) if people else "frame"
            paths = source_paths(variant)
            if presenter in paths:
                design.layers.append(ThumbnailLayer(layer_id="presenter", source_key=presenter, role="person",
                    source_crop=_portrait_crop(paths[presenter]), bounds=region(.72, .02, .28, .96), outline=True))
            count = min(len(products), 3)
            for index, product in enumerate(products[:count]):
                design.layers.append(ThumbnailLayer(layer_id=f"product-{index}", source_key=key(product), role="product",
                    bounds=region(.04 + index * (.72 / count), .45, .70 / count, .50), outline=True))
        elif people:
            design.layers = [ThumbnailLayer(layer_id="presenter", source_key=key(people[0]), role="person",
                bounds=region(.57, .03, .40, .93), outline=True)]
            design.text_bounds = region(.045, .10, .48, .55)
        else:
            design.text_bounds = region(.045, .06, .42, .40)
    elif preset == "editorial":
        design.text_bounds = region(.045, .16, .34, .62)
        design.layers = [ThumbnailLayer(layer_id="scene", source_key="frame", role="scene",
                                        bounds=region(.40, 0, .60, 1), fit="cover", cutout=False)]
        design.hypothesis = "A separate headline area makes the title's question easier to grasp."
    elif preset == "product_hero":
        design.text_bounds = region(.045, .14, .34, .6)
        design.layers = [ThumbnailLayer(layer_id="product", source_key=key(products[0]),
                                        bounds=region(.42, .05, .55, .8))]
        design.hypothesis = "A large, unobstructed product gives the viewer an immediate identifier."
    elif preset == "presenter_product":
        presenter = key(people[0]) if people else "frame"
        design.text_bounds = region(.05, .055, .85, .22)
        crop = _portrait_crop(source_paths(variant)[presenter]) if presenter in source_paths(variant) else ThumbnailRegion()
        design.layers = [
            ThumbnailLayer(layer_id="presenter", source_key=presenter, role="person",
                           source_crop=crop, bounds=region(.025, .31, .41, .57)),
            ThumbnailLayer(layer_id="product", source_key=key(products[0]), bounds=region(.48, .32, .49, .53)),
        ]
        design.hypothesis = "A readable presenter expression and a large product establish a personal review."
    elif preset == "evidence":
        design.text_bounds = region(.045, .08, .33, .7)
        design.layers = [ThumbnailLayer(layer_id="evidence", source_key=key(evidence[0]), role=evidence[0]["role"],
                                        bounds=region(.41, .07, .56, .77), cutout=False)]
        design.hypothesis = "Visible source evidence makes the video's promise concrete."
    elif preset in {"feature_closeup", "in_use", "product_detail", "test_result"}:
        detail = next((a for a in assets if a.get("role") == "detail"), None)
        demo = next((a for a in assets if a.get("role") == "demo"), None)
        result = next((a for a in evidence if a.get("role") in {"chart", "result"}), None)
        design.text_bounds = region(.05, .05, .9, .22)
        if preset == "product_detail":
            design.layers = [
                ThumbnailLayer(layer_id="product", source_key=key(products[0]), bounds=region(.03,.29,.53,.66), cutout=False),
                ThumbnailLayer(layer_id="detail", source_key=key(detail), role="detail", bounds=region(.59,.33,.38,.58), cutout=False),
            ]
            design.hypothesis = "Show the whole product and a distinct view of the feature."
        elif preset == "test_result":
            design.layers = [ThumbnailLayer(layer_id="result", source_key=key(result), role="result",
                                            bounds=region(.08,.28,.84,.67), cutout=False)]
            design.hypothesis = "Make the actual test result the largest visual."
        else:
            selected = detail if preset == "feature_closeup" else demo
            design.layers = [ThumbnailLayer(layer_id="scene", source_key=key(selected) if selected else "frame",
                                            role="scene", bounds=region(0,0,1,1), fit="cover", cutout=False)]
            design.text_bounds = region(.05,.06,.4,.24)
            design.hypothesis = ("Show the feature large enough to recognise at feed size." if preset == "feature_closeup"
                                 else "Show the actual action that demonstrates the feature.")
    elif preset == "comparison":
        design.text_bounds = region(.07, .045, .82, .22)
        design.layers = [ThumbnailLayer(layer_id=f"product-{i}", source_key=key(asset),
                         bounds=region(.035 + i * .48, .32, .44, .52)) for i, asset in enumerate(products[:2])]
        design.hypothesis = "Two actual products at comparable size clarify the supported comparison."
    if variant.design:
        # "Big statement" is a complete look; carry over only personal choices
        # (font, and highlighted words if the creator picked some).
        styled = preset in {"big_statement", "time_later", "banner_statement", "versus", "diagonal_hero"}
        fields = ("text_font",) if styled else ("text_font", "text_outline_color", "text_outline_width", "text_panel_color",
                                                "text_accent_first_line", "text_line_spacing", "text_emphasis")
        for field in fields:
            setattr(design, field, getattr(variant.design, field))
        if styled and variant.design.text_emphasis:
            design.text_emphasis = list(variant.design.text_emphasis)
        if not styled:
            design.background_adjustments = variant.design.background_adjustments.model_copy(deep=True)
            design.subject_adjustments = variant.design.subject_adjustments.model_copy(deep=True)
        design.cutout_frame = variant.design.cutout_frame
        # A cutout the creator made is a layer; keep it when switching to a
        # template that has no image layers of its own.
        if not design.layers:
            design.layers = [layer.model_copy(deep=True) for layer in variant.design.layers
                             if layer.layer_id.startswith("subject-") and layer.visible]
        design.cutout_masks = variant.design.cutout_masks.copy()
    apply_reference_style(design, design.reference_style)
    normalize_cutouts(variant.model_copy(update={"design": design}))  # mutates `design` in place
    return design


def apply_reference_style(design: ThumbnailDesign, style: dict) -> None:
    """Apply validated visual properties without changing source content."""
    import re
    for key in ("background", "accent", "text_color"):
        if isinstance(style.get(key), str) and re.fullmatch(r"#[0-9a-fA-F]{6}", style[key]):
            setattr(design, key, style[key])
    for key, allowed in {"text_align": {"left", "center", "right"}, "text_case": {"original", "uppercase"},
                         "text_style": {"outline", "panel", "plain", "banner"}}.items():
        if isinstance(style.get(key), str) and style[key] in allowed:
            setattr(design, key, style[key])
    try:
        if "text_scale" in style:
            design.text_scale = max(.6, min(1.5, float(style["text_scale"])))
        if "text_bounds" in style:
            design.text_bounds = ThumbnailRegion.model_validate(style["text_bounds"])
            design.auto_text_placement = False
        elif isinstance(style.get("text_position"), str) and style["text_position"] in {"left", "right", "top", "bottom"}:
            design.text_bounds = {"left": region(.045,.1,.34,.65), "right": region(.62,.1,.34,.65),
                                  "top": region(.05,.05,.85,.23), "bottom": region(.05,.62,.65,.23)}[style["text_position"]]
            design.auto_text_placement = False
    except (ValueError, TypeError):
        pass


def validate_design_sources(variant: ThumbnailVariant) -> None:
    if variant.design is None:
        return
    allowed = {"frame": None, **source_paths(variant)}
    for layer in variant.design.layers:
        if layer.source_key not in allowed:
            raise ValueError(f"Unknown source for layer {layer.layer_id!r}; choose an image from this session.")
    if len({layer.layer_id for layer in variant.design.layers}) != len(variant.design.layers):
        raise ValueError("Layer identifiers must be unique.")


def overlap(a: ThumbnailRegion, b: ThumbnailRegion) -> float:
    return max(0, min(a.x + a.width, b.x + b.width) - max(a.x, b.x)) * max(
        0, min(a.y + a.height, b.y + b.height) - max(a.y, b.y))


def _face_protection(image) -> list[ThumbnailRegion]:
    return [region(max(x - .015, 0), max(y - .015, 0), min(w + .03, 1 - max(x - .015, 0)),
                   min(h + .03, 1 - max(y - .015, 0))) for x, y, w, h in face_regions(image)]


OCCUPANCY_SIZE = (160, 90)


def occupancy_mask(plates, protected):
    """Low-res map of what the headline must not cover: the real pixels of every
    image layer (so a full-canvas cutout counts only where the person is), plus
    faces, the duration badge and any protected regions."""
    from PIL import Image, ImageChops, ImageDraw

    mask = Image.new("L", OCCUPANCY_SIZE, 0)
    for key, plate in plates:
        if key in {"background", "logo", "headline", "badge"} or key.startswith("backdrop:"):
            continue
        mask = ImageChops.lighter(mask, plate.getchannel("A").resize(OCCUPANCY_SIZE))
    draw = ImageDraw.Draw(mask)
    w, h = OCCUPANCY_SIZE
    for box in protected:
        draw.rectangle((box.x * w, box.y * h, (box.x + box.width) * w, (box.y + box.height) * h), fill=255)
    return mask


def _box_cost(box, protected, occupancy=None) -> float:
    """Share of the box covering subject pixels/faces (0-1)."""
    if occupancy is None:
        return sum(overlap(box, p) for p in protected)
    from PIL import ImageStat

    w, h = OCCUPANCY_SIZE
    left, top = int(box.x * w), int(box.y * h)
    right, bottom = max(left + 1, round((box.x + box.width) * w)), max(top + 1, round((box.y + box.height) * h))
    return ImageStat.Stat(occupancy.crop((left, top, right, bottom))).mean[0] / 255


def _choose_text_region(design, protected, occupancy=None):
    """Keep the creator's box when it's clear; otherwise slide the SAME-SIZE box
    to the clearest spot in the frame (never shrinking the headline, never
    leaving the canvas)."""
    if not design.auto_text_placement:
        return design.text_bounds
    current = design.text_bounds
    width, height = current.width, current.height
    current_cost = _box_cost(current, protected, occupancy)
    if current_cost <= .04:
        return current
    clamp_x = lambda value: min(max(value, 0), 1 - width)
    clamp_y = lambda value: min(max(value, 0), 1 - height)
    candidates = [region(clamp_x(x), clamp_y(y), width, height)
                  for x in (current.x, .03, (1 - width) / 2, .97 - width)
                  for y in (current.y, .04, (1 - height) / 2, .96 - height)]
    def score(box):
        return (round(_box_cost(box, protected, occupancy), 3), abs(box.x - current.x) + abs(box.y - current.y))
    best = min(candidates, key=score)
    return best if _box_cost(best, protected, occupancy) < current_cost - .02 else current


def _emphasis_key(word: str) -> str:
    return "".join(ch for ch in word.casefold() if ch.isalnum())


def _draw_gradient_word(ink, ink_draw, position, word, font, top, bottom, stroke_width, stroke_fill):
    """Outline first, then the letter fill as a vertical top->bottom gradient."""
    from PIL import Image, ImageDraw

    ink_draw.text(position, word, font=font, fill=stroke_fill, stroke_width=stroke_width, stroke_fill=stroke_fill)
    left, upper, right, lower = ink_draw.textbbox(position, word, font=font)
    left, upper, right, lower = (int(left), int(upper), int(right + .999), int(lower + .999))
    width, height = max(1, right - left), max(1, lower - upper)
    mask = Image.new("L", (width, height))
    ImageDraw.Draw(mask).text((position[0] - left, position[1] - upper), word, font=font, fill=255)
    gradient = Image.new("RGBA", (width, height))
    for row in range(height):
        t = row / max(1, height - 1)
        gradient.paste((*[round(a + (b - a) * t) for a, b in zip(top, bottom)], 255), (0, row, width, row + 1))
    ink.paste(gradient, (round(left), round(upper)), mask)


def _draw_vs_badge(plate, design, font_path):
    """A big italic-looking "VS" with a hot gradient and heavy outline, centred
    between the two compared items."""
    from PIL import Image, ImageDraw
    from youtube_ready.render import _hex_to_rgb, _load_font

    size = 230
    font = _load_font(size, font_path)
    word = Image.new("RGBA", (int(size * 1.9), int(size * 1.5)))
    draw = ImageDraw.Draw(word)
    _draw_gradient_word(word, draw, (size * .2, size * .1), "VS", font, (255, 214, 40), (230, 30, 30),
                        16, "#07090d")
    word = word.transform(word.size, Image.Transform.AFFINE, (1, .22, -size * .25, 0, 1, 0), resample=Image.Resampling.BICUBIC)
    shadow = _shadow_from(word, offset=(10, 12), blur=10, strength=.8)
    x, y = (1280 - word.width) // 2, int(720 * .56 - word.height / 2)
    _composite_clipped(plate, shadow, x, y)
    _composite_clipped(plate, word, x, y)


def _draw_swoosh(ink_draw, last_line, font_size, color, outline):
    """A tapered brush stroke under the last line, rising slightly to the right."""
    x, bottom, width = last_line  # bottom = measured bottom of the last line's letters
    thick = max(6, font_size // 7)
    base = bottom + thick * 1.1
    left, right = x + width * .04, x + width * 1.02
    points = [(left, base + thick * .2), (right, base - thick * 1.2), (right - thick * .6, base - thick * .2),
              (left + width * .1, base + thick * .9)]
    ink_draw.polygon(points, fill=color, outline=outline, width=max(2, thick // 4))


def _text_segments(copy: str, emphasized: set[str], hierarchy: bool) -> list[tuple[str, float, bool]]:
    """Split the headline into (text, relative size, is_punchline) segments.

    With hierarchy on, the set-up before the first highlighted word is set
    smaller and the punchline big ("how smart / IS THIS GUITAR?")."""
    words = copy.split()
    first = next((i for i, word in enumerate(words) if _emphasis_key(word) in emphasized), None)
    if hierarchy and first:
        return [(" ".join(words[:first]), .58, False), (" ".join(words[first:]), 1.0, True)]
    return [(copy, 1.0, False)]


def _draw_design_text(canvas, variant, protected, font_path, occupancy=None):
    from PIL import Image as _Image, ImageDraw
    from youtube_ready.render import _hex_to_rgb, _load_font, _wrap_text

    design = variant.design
    if not variant.overlay_text.strip():
        return None, []
    box = _choose_text_region(design, protected, occupancy)
    if box is not design.text_bounds:
        # Persist the move so the editor's selection box matches the render.
        design.text_bounds = box
    if design.text_font:
        from youtube_ready.branding import list_fonts, resolve_font_path
        entry = next((font for font in list_fonts() if font["name"] == design.text_font), None)
        if entry:
            font_path = Path(entry["path"]) if entry["path"] else resolve_font_path(None)
    x, y = round(box.x * 1280), round(box.y * 720)
    width, height = round(box.width * 1280), round(box.height * 720)
    draw = ImageDraw.Draw(canvas)
    copy = variant.overlay_text.upper() if design.text_case == "uppercase" else variant.overlay_text
    emphasized = {_emphasis_key(word) for word in design.text_emphasis} - {""}
    segments = _text_segments(copy, emphasized, design.text_hierarchy)
    banner = design.text_style == "banner"
    padding = max(8, design.text_outline_width or 0) + (14 if banner else 0)
    usable_width = max(1, width - 2 * padding)
    max_lines = 4 if len(segments) > 1 else 3

    def layout(base):
        lines = []
        for text, scale, punch in segments:
            size = max(12, round(base * scale))
            font = _load_font(size, font_path)
            for line in _wrap_text(draw, text, font, usable_width):
                lines.append((line, size, font, punch))
        return lines

    def line_height(size):
        return math.ceil(size * design.text_line_spacing) + (10 if banner else 0)

    base = round((150 if len(segments) > 1 else 124) * design.text_scale)
    while True:
        lines = layout(base)
        total = sum(line_height(size) for _, size, _, _ in lines)
        if (total <= height and len(lines) <= max_lines
                and all(draw.textlength(line, font=font) <= usable_width for line, _, font, _ in lines)) or base <= 26:
            break
        base -= 2
    # Apply emphasis after fitting so a tight box cannot collapse all three
    # choices to the same size.
    emphasis = {"clear": .65, "balanced": .84, "bold": 1}.get(variant.style_intent, .84)
    if emphasis < 1:
        base = max(1, round(base * emphasis))
        lines = layout(base)
    font_size = base
    fill = _hex_to_rgb(design.text_color, (255, 255, 255))
    accent = _hex_to_rgb(design.accent, (255, 219, 69))
    accent_2 = _hex_to_rgb(design.accent_2, (255, 122, 0))
    outline_rgb = _hex_to_rgb(design.text_outline_color, (7, 9, 13))
    use_accent = design.text_accent_first_line
    if use_accent is None:
        use_accent = "text_color" not in design.reference_style
    # Draw onto a separate transparent layer so the whole headline can cast one
    # shadow, be rotated as a unit and mask in gradient words.
    ink = _Image.new("RGBA", canvas.size)
    ink_draw = ImageDraw.Draw(ink)
    last_line = None
    cursor_y = y
    for i, (line, size, font, punch) in enumerate(lines):
        line_w = draw.textlength(line, font=font)
        line_x = x + padding
        if design.text_align == "center":
            line_x = x + (width - line_w) / 2
        elif design.text_align == "right":
            line_x = x + width - line_w - padding
        line_emphasized = punch or any(_emphasis_key(word) in emphasized for word in line.split())
        stroke_width = 0 if design.text_style in {"plain", "banner"} else (
            design.text_outline_width if design.text_outline_width is not None else max(2, size // 22))
        if design.text_style == "panel":
            # Tight, stacked strips, rather than a large mostly-empty panel.
            ink_draw.rectangle((max(0, line_x - 8), cursor_y, min(1280, line_x + line_w + 8),
                                cursor_y + line_height(size) - 3), fill=design.text_panel_color)
        if banner:
            # Solid colour block per line: punchline on the accent, set-up on the
            # panel colour. Text then needs no outline to stay readable.
            left, top, right, bottom = ink_draw.textbbox((line_x, cursor_y), line, font=font)
            pad_x, pad_y = max(10, size // 7), max(6, size // 10)
            block = accent if line_emphasized else _hex_to_rgb(design.text_panel_color, (0, 0, 0))
            ink_draw.rectangle((left - pad_x, top - pad_y, right + pad_x, bottom + pad_y), fill=block)
            ink_draw.text((line_x, cursor_y), line, font=font, fill=outline_rgb if line_emphasized else fill)
        elif emphasized or punch:
            # Draw word by word so individual words can take the accent colour.
            cursor = line_x
            space = draw.textlength(" ", font=font)
            for word in line.split(" "):
                key = punch or _emphasis_key(word) in emphasized
                if key and design.text_gradient:
                    _draw_gradient_word(ink, ink_draw, (cursor, cursor_y), word, font, accent, accent_2,
                                        stroke_width, design.text_outline_color)
                else:
                    ink_draw.text((cursor, cursor_y), word, font=font, fill=accent if key else fill,
                                  stroke_width=stroke_width, stroke_fill=design.text_outline_color)
                cursor += draw.textlength(word, font=font) + space
        else:
            ink_draw.text((line_x, cursor_y), line, font=font, fill=accent if i == 0 and use_accent else fill,
                          stroke_width=stroke_width, stroke_fill=design.text_outline_color)
        last_line = (line_x, ink_draw.textbbox((line_x, cursor_y), line, font=font)[3], line_w, size)
        cursor_y += line_height(size)
    if design.text_underline and last_line:
        _draw_swoosh(ink_draw, last_line[:3], last_line[3], accent, design.text_outline_color)

    if design.text_rotation:
        # Tilted text adds energy; rotate the whole block around its centre.
        ink = ink.rotate(design.text_rotation, resample=_Image.Resampling.BICUBIC,
                         center=(x + width / 2, y + height / 2))
    if design.text_glow:
        glow = cast_glow(ink, design.text_glow_style, _hex_to_rgb(design.glow_color or design.accent, (255, 219, 69)))
        canvas.paste(glow, (0, 0), glow)
    if design.text_shadow:
        auto = (max(4, font_size // 14) ** 2 + max(5, font_size // 11) ** 2) ** .5
        shadow = cast_shadow(ink, design.text_shadow_style, auto_distance=auto, auto_blur=max(4, font_size // 16))
        canvas.paste(shadow, (0, 0), shadow)
    canvas.paste(ink, (0, 0), ink)
    smallest = min(size for _, size, _, _ in lines)
    sidebar_px = round(smallest * 168 / 1280)
    checks = [{"key": "legibility", "status": "good" if smallest >= 54 else "review",
               "detail": f"Smallest text renders {smallest}px (about {sidebar_px}px tall at the 168px sidebar size)."}]
    if occupancy is not None:
        # Judge the letters actually drawn, not their (much larger) box.
        from PIL import ImageChops, ImageStat
        letters = ink.getchannel("A").resize(OCCUPANCY_SIZE)
        drawn = ImageStat.Stat(letters).sum[0]
        covered = ImageStat.Stat(ImageChops.multiply(letters, occupancy)).sum[0]
        covers_subject = drawn > 0 and covered / drawn > .12
    else:
        covers_subject = any(overlap(box, p) > .003 for p in protected)
    if covers_subject:
        checks.append({"key": "placement", "status": "review", "detail": "Text overlaps a subject or protected area. Move or shorten it."})
    if sum(line_height(size) for _, size, _, _ in lines) > height or any(
            draw.textlength(line, font=font) > usable_width for line, _, font, _ in lines):
        checks.append({"key": "overflow", "status": "review", "detail": "Text exceeds its region. Shorten it or enlarge the text area."})
    return box, checks


def _shadow_from(plate, offset=(10, 14), blur=14, strength=.75, color=(0, 0, 0)):
    from PIL import Image, ImageChops, ImageFilter

    alpha = plate.getchannel("A")
    if blur > 0:
        alpha = alpha.filter(ImageFilter.GaussianBlur(blur))
    alpha = alpha.point(lambda value: min(255, round(value * strength)))
    shadow = Image.new("RGBA", plate.size, (*color, 0))
    # Shift without wrapping: ImageChops.offset wraps around, so a subject
    # touching the bottom edge used to cast a dark strip along the top.
    shifted = Image.new("L", plate.size, 0)
    shifted.paste(alpha, offset)
    shadow.putalpha(shifted)
    return shadow


# Where YouTube draws the video-length badge, in canvas pixels (matches
# SAFE_ZONE in app.js and .studio-safe-zone in styles.css).
TIMESTAMP_ZONE = (1149, 644, 1265, 702)


def timestamp_overlap(plates, design) -> dict | None:
    """Pixel-accurate check for movable content under the duration badge.

    Uses each plate's real alpha (not its bounding box, which for text or a
    full-canvas cutout is far larger than what is drawn) and returns, per
    offending element, new bounds that clear the badge: the smallest slide
    left or up, or - when the element already touches the canvas edge (e.g. a
    full-canvas subject cutout) - the smallest shrink towards the opposite
    corner."""
    zx0, zy0, zx1, zy1 = TIMESTAMP_ZONE
    current = {layer.layer_id: layer.bounds for layer in design.layers if layer.visible}
    current["headline"] = design.text_bounds
    fixes = {}
    for key, plate in plates:
        if key not in current:
            continue
        alpha = plate.getchannel("A").point(lambda value: 255 if value > 64 else 0)
        if alpha.crop(TIMESTAMP_ZONE).getbbox() is None:
            continue
        b = current[key]
        # Moving left must clear every opaque pixel in the badge's rows;
        # moving up must clear every opaque pixel in its columns.
        rows = alpha.crop((0, zy0, 1280, zy1)).getbbox()
        cols = alpha.crop((zx0, 0, zx1, 720)).getbbox()
        left = (rows[2] - zx0 + 8) / 1280 if rows else 1
        up = (cols[3] - zy0 + 8) / 720 if cols else 1
        options = []
        if b.x - left >= 0:
            options.append((left, {"x": b.x - left, "y": b.y, "width": b.width, "height": b.height}))
        if b.y - up >= 0:
            options.append((up, {"x": b.x, "y": b.y - up, "width": b.width, "height": b.height}))
        if not options:
            # Scale about the canvas corner opposite the badge's edge we clear.
            for k, (ax, ay) in (((zx0 - 8) / max(1, rows[2]) if rows else 0, (0, 1)),
                                ((zy0 - 8) / max(1, cols[3]) if cols else 0, (1, 0))):
                if 0 < k < 1:
                    options.append((1 - k, {"x": ax + k * (b.x - ax), "y": ay + k * (b.y - ay),
                                            "width": b.width * k, "height": b.height * k}))
        if options:
            box = min(options, key=lambda item: item[0])[1]
            x, y = round(max(0, box["x"]), 4), round(max(0, box["y"]), 4)
            fixes[key] = {"x": x, "y": y, "width": math.floor(min(box["width"], 1 - x) * 1e4) / 1e4,
                          "height": math.floor(min(box["height"], 1 - y) * 1e4) / 1e4}
    if not fixes:
        return None
    names = ", ".join(fixes)
    return {"key": "timestamp", "status": "review", "fixes": fixes,
            "detail": f"YouTube's video-length badge will cover part of: {names}."}


def _composite_clipped(base, overlay, x, y):
    """alpha_composite that tolerates overlays hanging off any canvas edge
    (rotated or enlarged layers)."""
    left, top = max(0, -x), max(0, -y)
    right, bottom = min(overlay.width, base.width - x), min(overlay.height, base.height - y)
    if right <= left or bottom <= top:
        return
    base.alpha_composite(overlay.crop((left, top, right, bottom)), (x + left, y + top))


def cast_shadow(plate, style, *, auto_distance=17.0, auto_blur=14.0):
    """Drop shadow from a ShadowStyle; distance/blur of None scale with the element."""
    import math

    from youtube_ready.render import _hex_to_rgb

    distance = auto_distance if style.distance is None else style.distance
    blur = auto_blur if style.blur is None else style.blur
    radians = math.radians(style.angle)
    offset = (round(distance * math.cos(radians)), round(distance * math.sin(radians)))
    return _shadow_from(plate, offset=offset, blur=blur, strength=style.opacity,
                        color=_hex_to_rgb(style.color, (0, 0, 0)))


def cast_glow(plate, style, fallback_color):
    from youtube_ready.render import _hex_to_rgb

    color = _hex_to_rgb(style.color, fallback_color) if style.color else fallback_color
    return _shadow_from(plate, offset=(0, 0), blur=style.size, strength=style.strength, color=color)


def apply_layer_effects(plate, layer, accent):
    """Shadow, glow and opacity — the same effect stack for every image layer."""
    from PIL import Image

    if not (layer.shadow or layer.glow or layer.opacity < 1):
        return plate
    result = Image.new("RGBA", plate.size)
    if layer.glow:
        result.alpha_composite(cast_glow(plate, layer.glow_style, accent))
    if layer.shadow:
        result.alpha_composite(cast_shadow(plate, layer.shadow_style))
    result.alpha_composite(plate)
    if layer.opacity < 1:
        result.putalpha(result.getchannel("A").point(lambda value: round(value * layer.opacity)))
    return result


def _paste_outlined_subject(canvas, subject, position, color, width, outline_mask=None):
    """Expand into padding so strokes survive at the edge of a cropped cutout."""
    from PIL import Image, ImageChops, ImageFilter, ImageOps

    alpha = subject.getchannel("A") if outline_mask is None else outline_mask
    silhouette = alpha.point(lambda opacity: 255 if opacity >= 128 else 0)
    padded = ImageOps.expand(silhouette, border=width + 1, fill=0)
    expanded = padded.filter(ImageFilter.MaxFilter(width * 2 + 1))
    expanded = ImageChops.subtract(expanded, padded)
    stroke = Image.new("RGB", padded.size, color)
    offset = (position[0] - width - 1, position[1] - width - 1)
    if canvas.mode == "RGBA":
        stroke.putalpha(expanded)
        _composite_clipped(canvas, stroke, *offset)
    else:
        canvas.paste(stroke, offset, expanded)


def adjust_image(image, settings):
    """Adjust RGB independently of alpha, preserving even soft mask edges."""
    from PIL import Image, ImageEnhance, ImageOps
    alpha = image.getchannel("A") if image.mode == "RGBA" else None
    rgb = image.convert("RGB")
    for enhancer, value in ((ImageEnhance.Brightness, settings.brightness),
                            (ImageEnhance.Contrast, settings.contrast),
                            (ImageEnhance.Color, settings.saturation),
                            (ImageEnhance.Sharpness, settings.sharpness)):
        if value != 1:
            rgb = enhancer(rgb).enhance(value)
    if settings.warmth or settings.tint:
        gains = (1 + settings.warmth*.25 + settings.tint*.12,
                 1-settings.tint*.20, 1-settings.warmth*.25+settings.tint*.12)
        rgb = Image.merge("RGB", tuple(channel.point([max(0,min(255,round(v*gain))) for v in range(256)])
                                      for channel,gain in zip(rgb.split(),gains)))
    if settings.colorize_amount:
        # Preserve luminance detail while applying a controllable colour wash.
        toned = ImageOps.colorize(ImageOps.grayscale(rgb), "#000000", settings.colorize)
        rgb = Image.blend(rgb, toned, settings.colorize_amount)
    if alpha is not None:
        rgb.putalpha(alpha)
    return rgb


def normalize_cutouts(variant: ThumbnailVariant) -> None:
    """One cutout model: every cutout is an image layer with the same effects.

    Older designs cut the presenter out implicitly (``cutout_frame`` or a
    blurred scene with no layers) and had a design-wide ``subject_outline``.
    Convert both into the layer model so outline/shadow/glow/opacity and the
    Cutout tab work identically however the cutout was made."""
    design = variant.design
    if design is None:
        return
    # Only legacy designs that never had layers get converted. A design whose
    # layers are merely hidden is the creator's choice: never add one back.
    # A library background replaces the scene, so the presenter needs to be a
    # cutout layer on top of it (same rule as a blurred scene).
    implicit = design.cutout_frame or design.background_mode in {"blur", "library"}
    if implicit and variant.frame_path and not design.layers:
        design.layers.append(subject_layer(variant))
    design.cutout_frame = False
    # Repair duplicate ids from older sessions so edits can always be saved.
    seen = set()
    for layer in design.layers:
        if layer.layer_id in seen:
            import uuid
            layer.layer_id = f"{layer.layer_id.split('-')[0]}-{uuid.uuid4().hex[:6]}"
        seen.add(layer.layer_id)
    if design.subject_outline:
        for layer in design.layers:
            if layer.cutout:
                layer.outline = True
        design.subject_outline = False


def render_design(variant: ThumbnailVariant, output_path: Path, branding=None) -> str:
    from PIL import Image, ImageEnhance, ImageFilter, ImageOps
    from youtube_ready.branding import resolve_font_path
    from youtube_ready.render import _draw_logo, _hex_to_rgb, _pixel_box, compute_crop_box, resolve_frame_path

    normalize_cutouts(variant)
    design = variant.design
    validate_design_sources(variant)
    paths = source_paths(variant)
    frame = resolve_frame_path(variant.frame_path, output_path)
    if frame:
        paths["frame"] = frame
    canvas = Image.new("RGB", (1280, 720), _hex_to_rgb(design.background, (21, 25, 35)))
    library_path = output_path.parent / "backgrounds" / Path(design.background_library).name if design.background_library else None
    use_library = design.background_mode == "library" and library_path is not None and library_path.is_file()
    library_failed = False
    if use_library:
        try:
            with Image.open(library_path) as source:
                canvas = ImageOps.fit(ImageOps.exif_transpose(source).convert("RGB"), (1280, 720), method=Image.Resampling.LANCZOS)
        except (OSError, ValueError):
            use_library, library_failed = False, True  # unreadable file: fall back to the solid backdrop
    if use_library:
        if design.library_blur:
            canvas = canvas.filter(ImageFilter.GaussianBlur(design.library_blur))
        canvas = adjust_image(canvas, design.background_adjustments)
    if not use_library and not any(layer.visible for layer in design.layers):
        canvas = adjust_image(canvas, design.background_adjustments)
    checks = []
    if design.background_mode == "library" and not use_library:
        checks.append({"key": "background", "status": "review",
                       "detail": ("The chosen library background could not be read" if library_failed else
                                  "The chosen library background is missing") + "; pick another one or switch the scene treatment."})
    protected = list(design.protected_regions) + [region(.82, .87, .17, .12)]
    if design.background_mode != "solid" and (not frame or not frame.is_file()):
        detail = ("No background photograph is available; using the solid backdrop behind your image layers."
                  if any(layer.visible for layer in design.layers) else
                  "No source photograph is available. This is a text-only draft; add a real image before publishing.")
        checks.append({"key": "source", "status": "review", "detail": detail})
    background = None
    has_layers = any(layer.visible for layer in design.layers)
    # Layered themes retain their canvas/panels. Image backdrops belong to
    # their source layer, rather than replacing the entire composition.
    has_main_photo_layer = any(layer.layer_id == "main-photo" for layer in design.layers)
    template_layers = any(layer.visible and not layer.layer_id.startswith("image-") for layer in design.layers)
    has_subject_layer = any(layer.visible and layer.layer_id.startswith("subject-") for layer in design.layers)
    full_bleed = not has_main_photo_layer and (not template_layers or has_subject_layer
                                               or design.preset in {"cutout_blur", "versus", "diagonal_hero"})
    if not use_library and full_bleed and (design.background_mode != "solid" or design.cutout_frame) and frame and frame.is_file():
        try:
            with Image.open(frame) as source:
                source = ImageOps.exif_transpose(source).convert("RGB")
                zoom = .76 if design.preset == "focus" else 1.0
                box = variant.crop if variant.crop.width < 1 or variant.crop.height < 1 else compute_crop_box(
                    source.size, variant.focal_x, variant.focal_y, zoom)
                background = source.crop(_pixel_box(source.size, box)).resize((1280, 720), Image.Resampling.LANCZOS)
        except (OSError, ValueError):
            checks.append({"key": "source", "status": "review", "detail": "The source photograph could not be decoded. Choose another image."})
    if background is not None:
        if design.background_mode == "blur" and not design.cutout_frame and (template_layers or has_subject_layer):
            # The sharp foreground will be supplied by the independent layers;
            # retaining it here too would duplicate the presenter/product.
            canvas = adjust_image(ImageEnhance.Brightness(background.filter(ImageFilter.GaussianBlur(design.blur_radius))).enhance(design.background_brightness), design.background_adjustments)
        elif design.background_mode == "blur" or design.cutout_frame:
            subject, note = (corrected_subject(frame, output_path.parent / "cutouts", design.cutout_masks[frame.name]) if frame.name in design.cutout_masks else prepared_subject(frame, output_path.parent / "cutouts"))
            if subject.getchannel("A").getextrema()[0] < 255:
                subject = subject.crop(_pixel_box(subject.size, box)).resize((1280, 720), Image.Resampling.LANCZOS)
                canvas = ImageEnhance.Brightness(background.filter(ImageFilter.GaussianBlur(design.blur_radius))).enhance(design.background_brightness) if design.background_mode == "blur" else (background.copy() if design.background_mode == "photo" else Image.new("RGB", (1280, 720), _hex_to_rgb(design.background, (21,25,35))))
                canvas = adjust_image(canvas, design.background_adjustments)
                subject = adjust_image(subject, design.subject_adjustments)
                outline = cutout_outline_mask(output_path.parent / "cutouts", design.cutout_masks.get(frame.name))
                if outline is not None:
                    outline = outline.crop(_pixel_box(outline.size, box)).resize((1280, 720), Image.Resampling.LANCZOS)
                canvas.paste(subject, (0, 0), subject)
                if design.subject_outline:
                    _paste_outlined_subject(canvas, subject, (0, 0), _hex_to_rgb(design.outline_color, (255, 255, 255)), design.outline_width, outline)
                checks.append({"key": "foreground", "status": "review", "detail": f"{note}; foreground kept sharp. Check hair and product edges."})
            else:
                canvas = adjust_image(background, design.background_adjustments)
                checks.append({"key": "background", "status": "review", "detail": "Kept the original sharp photo because no reliable foreground mask was available."})
        else:
            canvas = adjust_image(background, design.background_adjustments)
        protected += _face_protection(background)
    plates = [("background", canvas.copy())]
    layer_rects = []  # image-layer rectangles; the occupancy map uses their real pixels instead
    def add_plate(key, plate):
        canvas.paste(plate, (0, 0), plate.getchannel("A"))
        plates.append((key, plate))

    for layer in design.layers:
        if not layer.visible:
            continue
        path = paths.get(layer.source_key)
        if path is None or not path.is_file():
            checks.append({"key": layer.layer_id, "status": "review", "detail": "Source image is unavailable; choose another session image."})
            continue
        try:
            asset, note = (corrected_subject(path, output_path.parent / "cutouts", design.cutout_masks[path.name], cutout=layer.cutout) if path.name in design.cutout_masks else prepared_subject(path, output_path.parent / "cutouts", cutout=layer.cutout))
        except (OSError, ValueError):
            checks.append({"key": layer.layer_id, "status": "review", "detail": "This source image could not be decoded. Choose another session image."})
            continue
        # Keep the original image extent. Alpha bounds must never drive fitting:
        # changing the mask should reveal pixels, not resize/reposition subjects.
        with Image.open(path) as source:
            backdrop = ImageOps.exif_transpose(source).convert("RGB")
        crop_box = _pixel_box(asset.size, layer.source_crop)
        asset = adjust_image(adjust_image(asset, design.subject_adjustments), layer.adjustments).crop(crop_box)
        backdrop = backdrop.crop(crop_box)
        outline = cutout_outline_mask(output_path.parent / "cutouts", design.cutout_masks.get(path.name)) if layer.cutout else None
        if outline is not None:
            outline = outline.crop(crop_box)
        bounds = layer.bounds
        w, h = max(1, round(bounds.width * 1280)), max(1, round(bounds.height * 720))
        if layer.fit == "cover":
            asset = ImageOps.fit(asset, (w, h), method=Image.Resampling.LANCZOS)
            if outline is not None:
                outline = ImageOps.fit(outline, (w, h), method=Image.Resampling.LANCZOS)
        else:
            ratio = min(w / asset.width, h / asset.height)
            if ratio > 1.5:
                checks.append({"key": layer.layer_id, "status": "review", "detail": "This source is being enlarged substantially; inspect sharpness at full size."})
            size = (max(1, round(asset.width * ratio)), max(1, round(asset.height * ratio)))
            asset = asset.resize(size, Image.Resampling.LANCZOS)
            if outline is not None:
                outline = outline.resize(size, Image.Resampling.LANCZOS)
        if layer.rotation:
            # Rotate after fitting so the layer keeps its size; the bounds stay
            # the layer's footprint and the rotated image is centred in them.
            asset = asset.rotate(layer.rotation, expand=True, resample=Image.Resampling.BICUBIC)
            if outline is not None:
                outline = outline.rotate(layer.rotation, expand=True, resample=Image.Resampling.BICUBIC)
        x = round(bounds.x * 1280 + (w - asset.width) / 2)
        y = round(bounds.y * 720 + (h - asset.height) / 2)
        plate = Image.new("RGBA", canvas.size)
        if layer.cutout and design.background_mode not in {"solid", "library"} and not full_bleed:
            if design.background_mode == "blur":
                backdrop = ImageEnhance.Brightness(backdrop.filter(ImageFilter.GaussianBlur(design.blur_radius))).enhance(design.background_brightness)
            pinned = layer.backdrop_bounds or bounds
            bw, bh = max(1, round(pinned.width * 1280)), max(1, round(pinned.height * 720))
            if layer.fit == "cover":
                backdrop = ImageOps.fit(backdrop, (bw, bh), method=Image.Resampling.LANCZOS)
            else:
                backdrop.thumbnail((bw, bh), Image.Resampling.LANCZOS)
                ratio = min(bw / backdrop.width, bh / backdrop.height)
                backdrop = backdrop.resize((max(1, round(backdrop.width * ratio)),
                                            max(1, round(backdrop.height * ratio))), Image.Resampling.LANCZOS)
            bx = round(pinned.x * 1280 + (bw - backdrop.width) / 2)
            by = round(pinned.y * 720 + (bh - backdrop.height) / 2)
            background_plate = Image.new("RGBA", canvas.size)
            background_plate.paste(adjust_image(backdrop, design.background_adjustments), (bx, by))
            add_plate(f"backdrop:{layer.layer_id}", background_plate)
        has_cutout = asset.getchannel("A").getextrema()[0] < 255 or "transparency" in note or ("cutout" in note and "photo card" not in note)
        if layer.layer_id.startswith("subject-") and not has_cutout and design.background_mode == "library":
            # Pasting the whole original frame would hide the chosen background.
            checks.append({"key": "background", "status": "review",
                           "detail": "No person or object could be cut out of this picture, so the library background shows on its own."})
            continue
        if layer.layer_id.startswith("subject-") and not has_cutout:
            # No reliable mask: show the untouched original sharp, rather than a
            # rectangular "photo card" or a failed proposal over the blur.
            with Image.open(path) as source:
                original = ImageOps.exif_transpose(source).convert("RGBA").crop(crop_box)
            asset = ImageOps.fit(original, (w, h), method=Image.Resampling.LANCZOS)
            checks.append({"key": "background", "status": "review",
                           "detail": "Kept the original sharp photo because no reliable foreground mask was available."})
        _composite_clipped(plate, asset, x, y)
        if has_cutout and layer.outline:
            # One outline style for every cutout, however it was created.
            _paste_outlined_subject(plate, asset, (x, y), _hex_to_rgb(design.outline_color, (255, 255, 255)),
                                    design.outline_width, outline)
        plate = apply_layer_effects(plate, layer, _hex_to_rgb(design.glow_color or design.accent, (255, 219, 69)))
        add_plate(layer.layer_id, plate)
        # Rotated/enlarged layers can hang off the canvas; protect only the visible part.
        px, py = max(0, x), max(0, y)
        pw, ph = min(1280, x + asset.width) - px, min(720, y + asset.height) - py
        if pw > 0 and ph > 0:
            layer_rect = region(px / 1280, py / 720, pw / 1280, ph / 720)
            protected.append(layer_rect)
            layer_rects.append(layer_rect)
        if layer.cutout:
            checks.append({"key": layer.layer_id, "status": "review" if "photo card" in note or "approximate" in note else "good", "detail": note})
    if design.badge:
        badge = Image.new("RGBA", canvas.size)
        _draw_vs_badge(badge, design, resolve_font_path(branding))
        add_plate("badge", badge)
    headline = Image.new("RGBA", canvas.size)
    _, text_checks = _draw_design_text(headline, variant, protected, resolve_font_path(branding),
                                       occupancy_mask(plates, [p for p in protected if not any(p is r for r in layer_rects)]))
    add_plate("headline", headline)
    checks.extend(text_checks)
    active_layers = sum(layer.visible for layer in design.layers)
    if active_layers:
        checks.append({"key": "hierarchy", "status": "good" if active_layers <= 2 else "review",
                       "detail": f"{active_layers} visible image layers. Check that one subject clearly dominates at feed size."})
    if not variant.overlay_text.strip():
        checks.append({"key": "legibility", "status": "review", "detail": "No overlay text. Confirm the subject is recognisable in the 168px preview."})
    checks.append({"key": "promise", "status": "review", "detail": "Confirm the picture and title promise something the video actually delivers. Layout checks do not predict clicks."})
    logo = Image.new("RGBA", canvas.size)
    _draw_logo(logo, branding)
    add_plate("logo", logo)
    timestamp = timestamp_overlap(plates, design)
    if timestamp:
        checks.append(timestamp)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    atlas = Image.new("RGBA", (1280, 720 * len(plates)))
    for index, (_, plate) in enumerate(plates):
        atlas.paste(plate, (0, index * 720))
    atlas.save(output_path.with_suffix(".layers.png"), compress_level=1)
    output_path.with_suffix(".layers.json").write_text(json.dumps([key for key, _ in plates]), encoding="utf-8")
    canvas.save(output_path, "JPEG", quality=94)
    for width in (320, 168):
        canvas.resize((width, round(width * 720 / 1280)), Image.Resampling.LANCZOS).save(
            output_path.with_name(f"{output_path.stem}-{width}.jpg"), quality=90)
    variant.design_checks = checks
    return str(output_path)
