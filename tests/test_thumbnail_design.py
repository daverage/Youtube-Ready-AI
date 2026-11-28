import io
import json
import zipfile
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

from youtube_ready.models import (
    PublishingMetadata, ThumbnailDesign, ThumbnailFrame, ThumbnailLayer, ThumbnailRegion,
    ThumbnailVariant, ThumbnailVariantPackage, Transcript, UploadedThumbnailAsset,
)
from youtube_ready.pipeline import PipelineResult
from youtube_ready.render import render_variant
from youtube_ready.thumbnail_design import available_presets, make_design
from youtube_ready.web import jobs


@pytest.fixture
def design_job(tmp_path, monkeypatch):
    root = tmp_path / "session"
    frames = root / "thumbnails"
    frames.mkdir(parents=True)
    frame = frames / "frame.png"
    Image.new("RGB", (1280, 720), "#465267").save(frame)
    assets = []
    for name, role, color in [("person", "person", "red"), ("guitar", "product", "lime")]:
        path = frames / f"{name}.png"
        image = Image.new("RGBA", (300, 500), (0, 0, 0, 0))
        ImageDraw.Draw(image).rectangle((40, 40, 260, 460), fill=color)
        image.save(path)
        assets.append(UploadedThumbnailAsset(path=str(path), role=role))
    variants = [ThumbnailVariant(variant_id=f"v{i}", strategy=strategy, title="A real guitar review", overlay_text="Built-in amp?",
                                frame_path=str(frame), frame_timestamp=0,
                                source_assets={"uploaded_assets": [a.model_dump() for a in assets]})
                for i, strategy in enumerate(["search", "browse", "outcome"])]
    package = ThumbnailVariantPackage(frames=[ThumbnailFrame(path=str(frame), timestamp=0)], variants=variants, uploaded_assets=assets)
    job = jobs.Job(id="design-test", status="done", result=PipelineResult(
        output_dir=root, transcript=Transcript(duration=20), metadata=PublishingMetadata(), thumbnail_variants=package))
    from youtube_ready.models import BrandingProfile
    monkeypatch.setattr(jobs, "load_branding_profile", lambda: BrandingProfile())
    return job


def test_two_independent_subjects_render_and_sources_unchanged(design_job):
    job = design_job
    variant = job.result.thumbnail_variants.variants[0]
    original = {p: p.read_bytes() for p in job.result.output_dir.glob("thumbnails/*.png")}
    variant.overlay_text = ""
    variant.design = make_design(variant, "presenter_product")
    output = Path(render_variant(variant, job.result.output_dir / "thumbnails/result.jpg"))
    with Image.open(output) as result:
        assert result.size == (1280, 720)
        assert result.getpixel((280, 400))[0] > 200
        assert result.getpixel((920, 400))[1] > 180
    for width in (320, 168):
        with Image.open(output.with_name(f"result-{width}.jpg")) as preview:
            assert preview.width == width
    assert all(p.read_bytes() == data for p, data in original.items())


def test_missing_mask_keeps_sharp_source_and_reports_fallback(design_job, monkeypatch):
    import youtube_ready.thumbnail_design as module
    variant = design_job.result.thumbnail_variants.variants[0]
    variant.overlay_text = ""
    variant.design = make_design(variant, "natural")
    variant.design.background_mode = "blur"
    monkeypatch.setattr(module, "prepared_subject", lambda *a, **kw: (Image.new("RGBA", (1280, 720), "red"), "photo card"))
    output = design_job.result.output_dir / "thumbnails/result.jpg"
    render_variant(variant, output)
    assert any("no reliable" in check["detail"] for check in variant.design_checks)
    with Image.open(output) as result:
        assert result.getpixel((10, 10))[2] > result.getpixel((10, 10))[0]


def test_background_only_blur_preserves_masked_subject(design_job, monkeypatch):
    import youtube_ready.thumbnail_design as module
    variant = design_job.result.thumbnail_variants.variants[0]
    variant.overlay_text = ""
    variant.design = make_design(variant, "natural")
    variant.design.background_mode = "blur"
    subject = Image.new("RGBA", (1280, 720), (0, 0, 0, 0))
    ImageDraw.Draw(subject).rectangle((500, 200, 750, 600), fill="red")
    monkeypatch.setattr(module, "prepared_subject", lambda *a, **kw: (subject, "local cutout"))
    output = design_job.result.output_dir / "thumbnails/result.jpg"
    render_variant(variant, output)
    with Image.open(output) as result:
        assert result.getpixel((600, 400))[0] > 240
        assert result.getpixel((10, 10))[0] < 60


def test_comparison_requires_two_products_and_supported_title(design_job):
    variant = design_job.result.thumbnail_variants.variants[0]
    assert "comparison" not in available_presets(variant)
    second = variant.source_assets["uploaded_assets"][1].copy()
    second["path"] = "another.png"
    variant.source_assets["uploaded_assets"].append(second)
    assert "comparison" not in available_presets(variant)
    variant.title = "Guitar A vs Guitar B"
    assert "comparison" in available_presets(variant)


def test_regions_and_sources_reject_invalid_design_before_mutation(design_job):
    variant = design_job.result.thumbnail_variants.variants[0]
    with pytest.raises(ValueError):
        ThumbnailRegion(x=.8, width=.5)
    bad = make_design(variant, "presenter_product").model_dump()
    bad["layers"][0]["source_key"] = "/etc/passwd"
    with pytest.raises(ValueError, match="Unknown source"):
        jobs.update_thumbnail_variant(design_job, variant.variant_id, {"title": "Must not change", "design": bad})
    assert variant.title == "A real guitar review"
    assert not variant.history


def test_concepts_hold_title_fixed_and_export_separate_visual_hypotheses(design_job):
    package = jobs.create_thumbnail_concepts(design_job, "v0")
    assert package.experiment_mode == "thumbnail_only"
    assert len(package.variants) == 3
    assert len({v.title for v in package.variants}) == 1
    assert len({v.design.preset for v in package.variants}) == 3
    jobs.continue_thumbnail_render(design_job)
    manifest = jobs.thumbnail_test_manifest(package)
    assert manifest["mode"] == "thumbnail_only"
    assert len(manifest["options"]) == 3
    assert all(option["hypothesis"] for option in manifest["options"])
    jobs.update_thumbnail_variant(design_job, "v1", {"title": "Different title"})
    assert package.experiment_mode == "paired"


def test_refinement_restore_and_reopen_preserve_explicit_layers(design_job):
    job = design_job
    variant = jobs.update_thumbnail_variant(job, "v0", {"preset": "presenter_product"})
    before = variant.design.model_dump()
    index = len(variant.history)
    jobs.refine_thumbnail_design(job, "v0", "larger", "product")
    assert variant.design.layers[1].bounds.width > before["layers"][1]["bounds"]["width"]
    jobs.restore_thumbnail_version(job, "v0", index)
    assert variant.design.model_dump() == before
    saved = ThumbnailVariantPackage.model_validate_json((job.result.output_dir / "thumbnail_variants.json").read_text())
    assert saved.variants[0].design.model_dump() == before
    assert saved.variants[0].history


def test_reference_is_style_only_and_never_a_render_source(design_job):
    image = io.BytesIO()
    Image.new("RGB", (300, 160), "#e94420").save(image, "PNG")
    image.seek(0)
    from types import SimpleNamespace
    variant = jobs.upload_thumbnail_reference(design_job, "v0", SimpleNamespace(file=image, filename="inspiration.png"))
    assert variant.design.reference_key
    from youtube_ready.thumbnail_design import source_paths
    assert variant.design.reference_key not in source_paths(variant)
    assert all(layer.source_key != variant.design.reference_key for layer in variant.design.layers)


def test_remove_asset_removes_its_layers_from_every_option(design_job):
    job = design_job
    jobs.create_thumbnail_concepts(job, "v0")
    jobs.remove_thumbnail_asset(job, "v0", "guitar.png")
    assert all(layer.source_key != "guitar.png" for v in job.result.thumbnail_variants.variants for layer in v.design.layers)


def test_api_export_and_manual_test_result(design_job):
    from fastapi.testclient import TestClient
    from youtube_ready.web.server import app
    jobs.JOBS.put(design_job)
    try:
        client = TestClient(app)
        base = f"/api/jobs/{design_job.id}/thumbnail-variants"
        response = client.post(f"{base}/v0/concepts")
        assert response.status_code == 200
        assert response.json()["status"] == "waiting_for_thumbnail_assets"
        assert client.post(f"{base}/continue").status_code == 200
        response = client.post(f"{base}/v0/refine", json={"action": "larger", "layer_id": "product"})
        assert response.status_code == 200
        result = client.post(f"{base}/test-result", json={"result": "inconclusive", "notes": "Not enough impressions"})
        assert result.status_code == 200
        assert result.json()["experiment_results"][-1]["result"] == "inconclusive"
        response = client.get(f"{base}/download-all")
        with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
            assert "contact-sheet.jpg" in archive.namelist()
            assert "previews/search-168.jpg" in archive.namelist()
            manifest = json.loads(archive.read("experiment.json"))
            assert manifest["mode"] == "thumbnail_only"
            assert len(manifest["options"]) == 3
    finally:
        jobs.JOBS.drop(design_job.id)


def test_cutout_failure_is_local_and_preserves_original(tmp_path, monkeypatch):
    from youtube_ready import thumbnail_assets
    path = tmp_path / "source.jpg"
    Image.new("RGB", (80, 80), "blue").save(path)
    original = path.read_bytes()
    monkeypatch.delenv("YOUTUBE_READY_CUTOUT_MODEL", raising=False)
    monkeypatch.setattr(thumbnail_assets, "_grabcut", lambda *_: None)
    image, note = thumbnail_assets.prepared_subject(path, tmp_path / "cache")
    assert image.getchannel("A").getextrema() == (255, 255)
    assert "photo card" in note
    assert path.read_bytes() == original


def test_optional_cutout_model_uses_only_explicit_local_file(tmp_path, monkeypatch):
    import sys
    from types import SimpleNamespace
    from youtube_ready import thumbnail_assets
    path = tmp_path / "source.png"
    Image.new("RGB", (80, 80), "blue").save(path)
    weights = tmp_path / "u2netp.onnx"
    weights.write_bytes(b"mock weights; no download")
    calls = []
    def new_session(name, **kwargs):
        calls.append((name, kwargs))
        return object()
    def remove(image, session):
        alpha = Image.new("L", image.size)
        ImageDraw.Draw(alpha).rectangle((15, 15, 65, 65), fill=255)
        image.putalpha(alpha)
        return image
    monkeypatch.setitem(sys.modules, "rembg", SimpleNamespace(new_session=new_session, remove=remove))
    monkeypatch.setenv("YOUTUBE_READY_CUTOUT_MODEL", str(weights))
    image, _ = thumbnail_assets.prepared_subject(path, tmp_path / "cache")
    assert image.getchannel("A").getextrema() == (0, 255)
    assert calls == [("u2net_custom", {"model_path": str(weights)})]
    thumbnail_assets.prepared_subject(path, tmp_path / "cache")
    assert len(calls) == 1


def test_reference_style_falls_back_without_vision_and_filters_model_fields(tmp_path, monkeypatch):
    import sys
    from types import SimpleNamespace
    from youtube_ready.thumbnail_assets import inspect_reference_style
    path = tmp_path / "reference.png"
    Image.new("RGB", (80, 40), "red").save(path)
    assert inspect_reference_style(path, None, "ollama")["method"] == "palette"
    monkeypatch.setitem(sys.modules, "ollama", SimpleNamespace(chat=lambda **_: {"message": {"content": json.dumps({
        "preset": "product_hero", "text_case": "uppercase", "text_style": "panel", "claim": "invented"})}}))
    style = inspect_reference_style(path, "llava", "ollama")
    assert style["preset"] == "product_hero"
    assert "claim" not in style


def test_reference_images_are_excluded_from_factual_vision_sources(design_job):
    from youtube_ready.thumbnails import _vision_asset_paths
    variant = design_job.result.thumbnail_variants.variants[0]
    path = design_job.result.output_dir / "reference.png"
    Image.new("RGB", (80, 40), "red").save(path)
    variant.source_assets["uploaded_assets"].append({"path": str(path), "role": "reference"})
    assert str(path) not in _vision_asset_paths(variant)


def test_manual_text_position_survives_collision_checks(design_job):
    from youtube_ready.thumbnail_design import _choose_text_region, region
    variant = jobs.update_thumbnail_variant(design_job, "v0", {"preset": "presenter_product"})
    jobs.refine_thumbnail_design(design_job, "v0", "text_right")
    explicit = variant.design.text_bounds
    assert not variant.design.auto_text_placement
    assert _choose_text_region(variant.design, [region(0, 0, 1, 1)]) == explicit


def test_text_only_drafts_degrade_without_missing_source_errors(tmp_path):
    variant = ThumbnailVariant(variant_id="empty", overlay_text="A draft")
    variant.design = make_design(variant, "editorial")
    path = render_variant(variant, tmp_path / "placeholder.jpg")
    assert Path(path).is_file()
    assert any("unavailable" in check["detail"] for check in variant.design_checks)


def test_reopening_moved_pack_rebases_assets_and_history(design_job, tmp_path):
    job = design_job
    variant = jobs.update_thumbnail_variant(job, "v0", {"preset": "presenter_product"})
    import shutil
    moved = tmp_path / "moved"
    shutil.copytree(job.result.output_dir, moved)
    saved = ThumbnailVariantPackage.model_validate_json((moved / "thumbnail_variants.json").read_text())
    jobs._relocate_thumbnail_paths(saved, moved)
    assert saved.variants[0].frame_path == str(moved / "thumbnails/frame.png")
    assert saved.uploaded_assets[0].path.startswith(str(moved))
    assert saved.variants[0].history[0]["snapshot"]["frame_path"].startswith(str(moved))


def test_invalid_edit_is_atomic_even_with_a_valid_title_change(design_job):
    variant = design_job.result.thumbnail_variants.variants[0]
    design_job.result.thumbnail_variants.experiment_mode = "thumbnail_only"
    before = variant.model_dump()
    with pytest.raises(KeyError):
        jobs.update_thumbnail_variant(design_job, "v0", {"title": "Must not stick", "frame_filename": "not-a-frame.jpg"})
    assert variant.model_dump() == before
    assert design_job.result.thumbnail_variants.experiment_mode == "thumbnail_only"


def test_invalid_upload_is_rejected_without_changing_history(design_job):
    from types import SimpleNamespace
    variant = design_job.result.thumbnail_variants.variants[0]
    before = variant.model_dump()
    with pytest.raises(ValueError, match="readable"):
        jobs.upload_thumbnail_frame(design_job, "v0", SimpleNamespace(file=io.BytesIO(b"not an image"), filename="bad.jpg"))
    assert variant.model_dump() == before


def test_background_and_layer_decode_failures_report_actionable_fallback(design_job):
    variant = design_job.result.thumbnail_variants.variants[0]
    variant.design = make_design(variant, "editorial")
    Path(variant.frame_path).write_bytes(b"corrupt derived file")
    output = render_variant(variant, design_job.result.output_dir / "thumbnails/corrupt.jpg")
    assert Path(output).is_file()
    assert any("could not be decoded" in check["detail"] for check in variant.design_checks)


def test_rebuilding_from_text_free_option_does_not_erase_every_headline(design_job):
    design_job.result.thumbnail_variants.uploaded_assets = []
    for variant in design_job.result.thumbnail_variants.variants:
        variant.source_assets = {}
    package = jobs.create_thumbnail_concepts(design_job, "v0")
    # The natural-photo option intentionally has no copy. Rebuilding from it
    # must still preserve useful copy on the headline-led options.
    natural = next(v for v in package.variants if v.design.preset == "natural")
    package = jobs.create_thumbnail_concepts(design_job, natural.variant_id)
    assert all(v.overlay_text.strip() for v in package.variants if v.design.preset == "editorial")


def test_headline_layout_without_copy_preserves_sidebar(design_job):
    variant = design_job.result.thumbnail_variants.variants[0]
    variant.overlay_text = ""
    variant.design = make_design(variant, "editorial")
    output = Path(render_variant(variant, design_job.result.output_dir / "thumbnails/no-headline.jpg"))
    with Image.open(output) as image:
        # Removing copy must not silently change the chosen theme.
        assert image.getpixel((100, 360))[2] < 50
        assert image.getpixel((900, 360))[2] > 60


def test_layout_rebuild_keeps_relevant_alternative_frames(design_job, monkeypatch):
    from youtube_ready.models import TranscriptSegment
    job = design_job
    package = job.result.thumbnail_variants
    package.uploaded_assets = []
    for v in package.variants:
        v.source_assets = {}
    original = package.frames[0]
    alternate = original.model_copy(update={"timestamp": 10, "path": str(Path(original.path).with_name("other.png"))})
    alternate_image = Image.new("RGB", (1280, 720), "orange")
    ImageDraw.Draw(alternate_image).rectangle((0, 0, 650, 719), fill="black")
    alternate_image.save(alternate.path)
    package.frames.append(alternate)
    job.result.transcript.segments = [TranscriptSegment(start=0, end=20, text="A real guitar review")]
    monkeypatch.setattr("youtube_ready.thumbnails._score_frames", lambda frames: frames)
    rebuilt = jobs.create_thumbnail_concepts(job, "v0")
    assert len({v.frame_path for v in rebuilt.variants}) == 2
    assert all(v.title == "A real guitar review" for v in rebuilt.variants)


def test_full_regeneration_rescans_keeps_uploads_and_archives_old_plan(design_job, monkeypatch):
    from youtube_ready.models import TitleSuggestion
    from youtube_ready.thumbnails import heuristic_thumbnail_variants
    from fastapi.testclient import TestClient
    from youtube_ready.web.server import app

    job = design_job
    source = job.result.output_dir / "source.mp4"
    source.write_bytes(b"mock source, never modify")
    job.video_path = source
    previous = job.result.thumbnail_variants
    old_frame = Path(previous.frames[0].path)
    old_bytes = old_frame.read_bytes()
    seen = {}

    def extract(video, output, **_):
        seen["video"], seen["output"] = video, output
        output.mkdir(parents=True)
        frame = output / "fresh.png"
        Image.new("RGB", (1280, 720), "purple").save(frame)
        return [ThumbnailFrame(timestamp=8, path=str(frame))]

    def generate(transcript, frames, **kwargs):
        seen["titles"] = kwargs["titles"]
        return heuristic_thumbnail_variants(frames, transcript, kwargs["titles"], uploaded_assets=kwargs["uploaded_assets"])

    monkeypatch.setattr(jobs, "extract_candidate_frames", extract)
    monkeypatch.setattr(jobs, "generate_thumbnail_variants", generate)
    jobs.JOBS.put(job)
    try:
        response = TestClient(app).post(f"/api/jobs/{job.id}/thumbnail-variants/generate", json={
            "fixed_title": "My chosen review title", "render": True,
        })
        assert response.status_code == 200
        result = response.json()
        assert result["status"] == "done"
        assert seen["video"] == source
        assert seen["output"].parent == job.result.output_dir / "thumbnails"
        assert seen["output"].name.startswith("frames-")
        assert all(title.title == "My chosen review title" for title in seen["titles"])
        assert all(v["rendered_filename"] for v in result["thumbnail_variants"]["variants"])
        assert len(result["thumbnail_variants"]["uploaded_assets"]) == 2
        assert old_frame.read_bytes() == old_bytes
        assert source.read_bytes() == b"mock source, never modify"
        archived = list((job.result.output_dir / "thumbnails/versions").glob("plan-*.json"))
        assert len(archived) == 1
        assert ThumbnailVariantPackage.model_validate_json(archived[0].read_text()).variants[0].title == previous.variants[0].title
    finally:
        jobs.JOBS.drop(job.id)


def test_cutout_blur_preset_is_available_and_preserves_real_subjects(design_job):
    variant = design_job.result.thumbnail_variants.variants[0]
    assert "cutout_blur" in available_presets(variant)
    design = make_design(variant, "cutout_blur")
    assert design.background_mode == "blur"
    # One outline model: outlines live on each cutout layer, in the shared outline colour.
    assert not design.subject_outline and design.outline_color == "#ffffff"
    assert design.text_style == "panel" and design.text_case == "uppercase"
    assert {layer.role for layer in design.layers} == {"person", "product"}
    assert all(layer.outline for layer in design.layers)
    assert all(layer.source_key in {"person.png", "guitar.png"} for layer in design.layers)


def test_aligned_cutout_blur_keeps_foreground_sharp_and_draws_white_outline(design_job, monkeypatch):
    import youtube_ready.thumbnail_design as module
    variant = design_job.result.thumbnail_variants.variants[0]
    variant.source_assets = {}
    variant.overlay_text = ""
    variant.design = make_design(variant, "cutout_blur")
    variant.design.outline_width = 6
    subject = Image.new("RGBA", (1280, 720), (0, 0, 0, 0))
    ImageDraw.Draw(subject).rectangle((500, 200, 750, 600), fill="red")
    monkeypatch.setattr(module, "prepared_subject", lambda *a, **kw: (subject, "local cutout"))
    output = design_job.result.output_dir / "thumbnails/cutout-blur.jpg"
    render_variant(variant, output)
    with Image.open(output) as image:
        assert image.getpixel((600, 400))[0] > 240
        assert min(image.getpixel((496, 400))) > 200  # stroke outside the mask
        assert max(image.getpixel((10, 10))) < 90    # dim backdrop
    for layer in variant.design.layers:
        layer.outline = False
    render_variant(variant, output)
    with Image.open(output) as image:
        assert max(image.getpixel((496, 400))) < 120


def test_cutout_blur_settings_change_backdrop_but_not_foreground(design_job, monkeypatch):
    import youtube_ready.thumbnail_design as module
    variant = design_job.result.thumbnail_variants.variants[0]
    variant.source_assets = {}
    variant.overlay_text = ""
    variant.design = make_design(variant, "cutout_blur")
    variant.design.subject_outline = False
    subject = Image.new("RGBA", (1280, 720), (0, 0, 0, 0))
    ImageDraw.Draw(subject).rectangle((500, 200, 750, 600), fill="red")
    monkeypatch.setattr(module, "prepared_subject", lambda *a, **kw: (subject, "local cutout"))
    output = design_job.result.output_dir / "thumbnails/settings.jpg"
    variant.design.background_brightness = .2
    render_variant(variant, output)
    with Image.open(output) as image:
        dark = image.getpixel((20, 20))
        foreground = image.getpixel((600, 400))
    variant.design.background_brightness = 1
    render_variant(variant, output)
    with Image.open(output) as image:
        assert sum(image.getpixel((20, 20))) > sum(dark) * 3
        assert image.getpixel((600, 400)) == foreground
    with pytest.raises(ValueError):
        ThumbnailDesign(blur_radius=100)
    with pytest.raises(ValueError):
        ThumbnailDesign(background_brightness=0)


def test_cutout_blur_failed_mask_keeps_original_photo_and_explains(design_job, monkeypatch):
    import youtube_ready.thumbnail_design as module
    variant = design_job.result.thumbnail_variants.variants[0]
    variant.source_assets = {}
    variant.overlay_text = ""
    variant.design = make_design(variant, "cutout_blur")
    monkeypatch.setattr(module, "prepared_subject", lambda *a, **kw: (Image.new("RGBA", (1280, 720), "red"), "photo card"))
    output = design_job.result.output_dir / "thumbnails/no-mask.jpg"
    render_variant(variant, output)
    assert any("no reliable foreground mask" in check["detail"] for check in variant.design_checks)
    with Image.open(output) as image:
        assert image.getpixel((10, 10))[2] > 80  # actual original, not the red failed proposal


def test_native_person_matte_is_preferred_to_heuristic_and_cached(tmp_path, monkeypatch):
    from youtube_ready import thumbnail_assets
    path = tmp_path / "person.png"
    Image.new("RGB", (80, 80), "red").save(path)
    calls = []
    alpha = Image.new("L", (80, 80))
    ImageDraw.Draw(alpha).ellipse((20, 10, 60, 75), fill=255)
    monkeypatch.delenv("YOUTUBE_READY_CUTOUT_MODEL", raising=False)
    monkeypatch.setattr(thumbnail_assets, "face_regions", lambda _: [(.3, .2, .3, .3)])
    monkeypatch.setattr(thumbnail_assets, "_native_person_mask", lambda *a: calls.append(True) or alpha)
    def no_grabcut(*_):
        raise AssertionError("native mask should win")
    monkeypatch.setattr(thumbnail_assets, "_grabcut", no_grabcut)
    image, note = thumbnail_assets.prepared_subject(path, tmp_path / "cache")
    assert image.getchannel("A").getextrema() == (0, 255)
    assert "on-device subject" in note
    _, cached_note = thumbnail_assets.prepared_subject(path, tmp_path / "cache")
    assert cached_note == note
    assert len(calls) == 1


def test_presenter_grabcut_drops_background_and_unrelated_islands(monkeypatch):
    pytest.importorskip("cv2")
    from youtube_ready import thumbnail_assets
    image = Image.new("RGB", (240, 180), "#778866")
    draw = ImageDraw.Draw(image)
    draw.ellipse((96, 18, 144, 65), fill="#bb7766")
    draw.rectangle((70, 65, 170, 179), fill="#3355aa")
    draw.rectangle((3, 40, 15, 170), fill="#3355aa")
    monkeypatch.setattr(thumbnail_assets, "face_regions", lambda _: [(.4, .1, .2, .27)])
    alpha = thumbnail_assets._grabcut(image)
    assert alpha is not None
    assert alpha.getpixel((120, 40)) > 200
    assert alpha.getpixel((120, 110)) > 200
    assert alpha.getpixel((120, 2)) < 20
    assert alpha.getpixel((10, 100)) < 20


def test_reference_geometry_and_colours_survive_rebuild(design_job):
    variant = design_job.result.thumbnail_variants.variants[0]
    variant.design = make_design(variant, "editorial")
    variant.design.reference_style = {"text_color": "#11aaff", "text_bounds": {"x": .1, "y": .1, "width": .7, "height": .2}, "text_align": "center", "text_scale": 1.3}
    from youtube_ready.thumbnail_design import apply_reference_style
    apply_reference_style(variant.design, variant.design.reference_style)
    rebuilt = make_design(variant, "cutout_blur")
    assert rebuilt.text_color == "#11aaff"
    assert rebuilt.text_align == "center"
    assert rebuilt.text_bounds.width == .7
    assert rebuilt.auto_text_placement is False


def test_cutout_brush_restores_and_erases_without_changing_source(design_job):
    variant = design_job.result.thumbnail_variants.variants[0]
    variant.design = make_design(variant, "cutout_blur")
    source = Path(variant.frame_path)
    before = source.read_bytes()
    jobs.edit_thumbnail_cutout(design_job, variant.variant_id, "frame", [
        {"mode": "erase", "x": .5, "y": .5, "radius": .1},
        {"mode": "restore", "x": .5, "y": .5, "radius": .02},
    ])
    from youtube_ready.thumbnail_assets import corrected_subject
    image, _ = corrected_subject(source, source.parent / "cutouts", variant.design.cutout_masks.get(source.name))
    assert image.getchannel("A").getpixel((640, 360)) == 255
    assert image.getchannel("A").getpixel((700, 360)) == 0
    assert source.read_bytes() == before
    with pytest.raises(ValueError):
        jobs.edit_thumbnail_cutout(design_job, variant.variant_id, "../bad", [])


def test_cutout_api_preview_and_validation(design_job):
    from fastapi.testclient import TestClient
    from youtube_ready.web.server import app
    variant = design_job.result.thumbnail_variants.variants[0]
    variant.design = make_design(variant, "cutout_blur")
    jobs.JOBS.put(design_job)
    try:
        client = TestClient(app)
        url = f"/api/jobs/{design_job.id}/thumbnail-variants/{variant.variant_id}/cutout"
        response = client.get(url, params={"source_key": "frame", "original": "true"})
        assert response.status_code == 200
        assert response.headers["content-type"] == "image/png"
        assert client.post(url, json={"source_key": "../frame", "strokes": []}).status_code == 400
        assert client.post(url, json={"source_key": "frame", "strokes": [{"mode": "erase", "x": 2, "y": .5, "radius": .1}]}).status_code == 400
        assert client.post(url, json={"source_key": "frame", "strokes": [{"mode": "erase", "x": .5, "y": .5, "radius": .1}]}).status_code == 200
        result = Image.open(io.BytesIO(client.get(url).content))
        assert result.getpixel((640, 360))[3] == 0
    finally:
        jobs.JOBS.drop(design_job.id)


def test_feathered_brush_has_soft_edge_and_solid_center():
    from youtube_ready.thumbnail_assets import paint_cutout_mask
    mask = Image.new("L", (200, 100), 255)
    paint_cutout_mask(mask, [(.5, .5, .2, "erase", .5)])
    assert mask.getpixel((100, 50)) == 0
    assert 0 < mask.getpixel((130, 50)) < 255
    assert 0 < mask.getpixel((145, 50)) < 255
    assert mask.getpixel((151, 50)) == 255
    paint_cutout_mask(mask, [(.5, .5, .2, "restore", .5)])
    assert mask.getpixel((100, 50)) == 255
    assert 0 < mask.getpixel((130, 50)) < 255


@pytest.mark.parametrize("preset", ["natural", "focus", "editorial"])
def test_optional_cutout_does_not_change_selected_style(design_job, monkeypatch, preset):
    import youtube_ready.thumbnail_design as module
    variant = design_job.result.thumbnail_variants.variants[0]
    variant.design = make_design(variant, preset)
    variant.design.cutout_frame = True
    variant.design.background = "#000000"
    variant.design.background_mode = "solid"
    variant.design.layers = []
    variant.overlay_text = ""
    subject = Image.new("RGBA", (1280, 720), (0, 0, 0, 0))
    ImageDraw.Draw(subject).rectangle((500, 200, 750, 600), fill="red")
    monkeypatch.setattr(module, "prepared_subject", lambda *a, **kw: (subject, "local cutout"))
    output = design_job.result.output_dir / "thumbnails/optional.jpg"
    render_variant(variant, output)
    with Image.open(output) as result:
        assert result.getpixel((600, 400))[0] > 240
        assert sum(result.getpixel((10, 10))) < 20
    assert variant.design.preset == preset
    # The optional cutout became a normal subject layer and survives a template rebuild.
    assert any(layer.layer_id.startswith("subject-") for layer in variant.design.layers)
    rebuilt = make_design(variant, preset)
    own_layers = [layer for layer in rebuilt.layers if not layer.layer_id.startswith("subject-")]
    # Templates with their own image layers (editorial's photo panel) keep those;
    # otherwise the creator's cutout layer is carried over.
    assert own_layers or any(layer.layer_id.startswith("subject-") for layer in rebuilt.layers)


def test_picture_selection_updates_all_option_previews(design_job):
    package = design_job.result.thumbnail_variants
    new_frame = design_job.result.output_dir / "thumbnails/frames-generation/new-frame.png"
    new_frame.parent.mkdir(parents=True)
    Image.new("RGB", (1280, 720), "blue").save(new_frame)
    package.frames.append(ThumbnailFrame(path=str(new_frame), timestamp=10))
    for variant in package.variants:
        variant.overlay_text = ""
        variant.design = make_design(variant, "natural")
    jobs.update_thumbnail_variant(design_job, "v0", {"frame_filename": "frames-generation/new-frame.png", "apply_frame_to_all": True})
    for variant in package.variants:
        assert variant.frame_path == str(new_frame)
        assert variant.frame_timestamp == 10
        with Image.open(variant.rendered_path) as preview:
            assert preview.getpixel((640, 360))[2] > 240
        for width in (320, 168):
            with Image.open(Path(variant.rendered_path).with_name(f"{Path(variant.rendered_path).stem}-{width}.jpg")) as preview:
                assert preview.getpixel((width//2, preview.height//2))[2] > 240


def test_frame_pick_renders_previews_while_waiting_for_first_render(design_job):
    design_job.status = "waiting_for_thumbnail_assets"
    package = design_job.result.thumbnail_variants
    for variant in package.variants:
        variant.design = make_design(variant, "natural")
        assert variant.rendered_path is None
    jobs.update_thumbnail_variant(design_job, "v0", {"frame_filename": Path(package.frames[0].path).name, "apply_frame_to_all": True})
    assert design_job.status == "waiting_for_thumbnail_assets"
    assert all(variant.rendered_path and Path(variant.rendered_path).is_file() for variant in package.variants)


def test_image_adjustments_preserve_alpha_and_sources():
    from youtube_ready.models import ImageAdjustments
    from youtube_ready.thumbnail_design import adjust_image
    source = Image.new("RGBA", (10, 10), (90, 110, 130, 85))
    before = source.tobytes()
    assert adjust_image(source, ImageAdjustments()).tobytes() == before
    result = adjust_image(source, ImageAdjustments(brightness=1.4, contrast=1.2, saturation=.5, warmth=.4, tint=.2, colorize_amount=.3))
    assert result.getchannel("A").tobytes() == source.getchannel("A").tobytes()
    assert result.getpixel((5,5)) != source.getpixel((5,5))
    assert source.tobytes() == before


def test_background_and_cutout_adjustments_are_independent(design_job, monkeypatch):
    from youtube_ready.models import ImageAdjustments
    import youtube_ready.thumbnail_design as module
    variant = design_job.result.thumbnail_variants.variants[0]
    variant.source_assets = {}
    variant.overlay_text = ""
    variant.design = make_design(variant, "cutout_blur")
    variant.design.subject_outline = False
    variant.design.background_brightness = 1
    subject = Image.new("RGBA", (1280,720), (0,0,0,0))
    ImageDraw.Draw(subject).rectangle((500,200,750,600), fill=(150,100,60,255))
    monkeypatch.setattr(module,"prepared_subject",lambda *a,**kw:(subject,"local cutout"))
    path = design_job.result.output_dir / "thumbnails/adjusted.jpg"
    render_variant(variant,path)
    with Image.open(path) as image:
        original_bg, original_subject = image.getpixel((10,10)), image.getpixel((600,400))
    variant.design.background_adjustments = ImageAdjustments(brightness=.3,saturation=0)
    render_variant(variant,path)
    with Image.open(path) as image:
        assert sum(image.getpixel((10,10))) < sum(original_bg)*.5
        assert image.getpixel((600,400)) == original_subject
    variant.design.subject_adjustments = ImageAdjustments(brightness=.5)
    render_variant(variant,path)
    with Image.open(path) as image:
        assert sum(image.getpixel((600,400))) < sum(original_subject)*.6
    assert make_design(variant,"natural").background_adjustments.brightness == .3


def test_original_background_can_return_behind_cutout(design_job, monkeypatch):
    import youtube_ready.thumbnail_design as module
    variant = design_job.result.thumbnail_variants.variants[0]
    variant.design = make_design(variant,"natural")
    variant.design.cutout_frame = True
    variant.overlay_text = ""
    subject = Image.new("RGBA",(1280,720),(0,0,0,0))
    ImageDraw.Draw(subject).rectangle((500,200,750,600),fill="red")
    monkeypatch.setattr(module,"prepared_subject",lambda *a,**kw:(subject,"local cutout"))
    path=design_job.result.output_dir / "thumbnails/returned.jpg"
    render_variant(variant,path)
    with Image.open(path) as image:
        assert sum(image.getpixel((10,10))) > 200
        assert image.getpixel((600,400))[0] > 240


def test_scene_blur_preserves_sidebar_and_subject_alignment(design_job, monkeypatch):
    import youtube_ready.thumbnail_design as module
    variant = design_job.result.thumbnail_variants.variants[0]
    variant.design = make_design(variant,"editorial")
    variant.overlay_text = ""
    variant.design.background = "#102030"
    layer = variant.design.layers[0]
    layer.cutout = True
    layer.source_crop = ThumbnailRegion(x=.1,y=.1,width=.8,height=.8)
    source = Image.new("RGB",(1280,720),(60,90,120))
    ImageDraw.Draw(source).rectangle((640,300,800,500),fill="red")
    source.save(variant.frame_path)
    subject=source.convert("RGBA")
    alpha=Image.new("L",source.size)
    ImageDraw.Draw(alpha).rectangle((640,300,800,500),fill=255)
    subject.putalpha(alpha)
    monkeypatch.setattr(module,"prepared_subject",lambda *a,**kw:(subject,"local cutout"))
    snapshots=[]
    for mode in ("photo","blur"):
        variant.design.background_mode=mode
        path=design_job.result.output_dir / f"thumbnails/aligned-{mode}.jpg"
        render_variant(variant,path)
        with Image.open(path) as image:
            snapshots.append(image.copy())
            assert sum(abs(a-b) for a,b in zip(image.getpixel((50,350)),(16,32,48))) < 12
    # The same source pixel remains at the same destination through blur changes.
    red_boxes=[]
    for image in snapshots:
        mask=image.point(lambda _:0).convert("L")
        mask.putdata([255 if r>180 and g<70 and b<70 else 0 for r,g,b in zip(*[iter(image.tobytes())]*3)])
        red_boxes.append(mask.getbbox())
    assert red_boxes[0] == red_boxes[1]
    assert red_boxes[0] is not None
    assert 100 < red_boxes[0][2] - red_boxes[0][0] < 400
    assert layer.source_crop.x == .1


def test_feather_does_not_accumulate_within_one_stroke():
    from youtube_ready.thumbnail_assets import paint_cutout_mask

    stamp = (.5, .5, .2, "erase", .5, 1)
    once = paint_cutout_mask(Image.new("L", (200, 100), 255), [stamp])
    repeated = paint_cutout_mask(Image.new("L", (200, 100), 255), [stamp] * 20)
    assert repeated.tobytes() == once.tobytes()
    assert 0 < repeated.getpixel((130, 50)) < 255


def test_global_outline_renders_on_manually_edited_scene_layer(design_job):
    variant = design_job.result.thumbnail_variants.variants[0]
    variant.design = make_design(variant, "editorial")
    variant.overlay_text = ""
    variant.design.subject_outline = True
    variant.design.outline_width = 8
    variant.design.layers[0].cutout = True
    assert not variant.design.layers[0].outline
    cache = Path(variant.frame_path).parent / "cutouts"
    cache.mkdir()
    mask = Image.new("L", (1280, 720))
    ImageDraw.Draw(mask).rectangle((500, 200, 750, 600), fill=255)
    mask.save(cache / "manual.png")
    variant.design.cutout_masks[Path(variant.frame_path).name] = "manual.png"
    output = cache.parent / "manual-outline.jpg"
    render_variant(variant, output)
    with Image.open(output) as image:
        assert min(image.getpixel((750, 400))) > 200


def test_full_photo_can_use_layer_refinements(design_job):
    variant = design_job.result.thumbnail_variants.variants[0]
    variant.design = make_design(variant, "focus")
    jobs.refine_thumbnail_design(design_job, variant.variant_id, "edit_main_photo")
    layer = variant.design.layers[0]
    assert layer.source_crop.width == pytest.approx(.76, abs=.001)
    assert variant.design.preset == "focus"
    jobs.refine_thumbnail_design(design_job, variant.variant_id, "smaller", layer.layer_id)
    assert variant.design.layers[0].bounds.width < 1
    jobs.refine_thumbnail_design(design_job, variant.variant_id, "hide", layer.layer_id)
    assert not variant.design.layers[0].visible


def test_custom_text_outline_and_fill_render_in_template(design_job):
    from youtube_ready.thumbnail_design import _draw_design_text

    variant = design_job.result.thumbnail_variants.variants[0]
    variant.design = make_design(variant, "natural")
    variant.overlay_text = "TEST"
    variant.design.text_color = "#00ff00"
    variant.design.text_outline_color = "#ff0000"
    variant.design.text_outline_width = 8
    variant.design.text_accent_first_line = False
    canvas = Image.new("RGB", (1280, 720))
    _draw_design_text(canvas, variant, [], None)
    assert (255, 0, 0) in canvas.getdata()
    assert (0, 255, 0) in canvas.getdata()
    assert make_design(variant, "editorial").text_outline_width == 8


def test_emphasized_words_take_accent_colour(design_job):
    from youtube_ready.thumbnail_design import _draw_design_text

    variant = design_job.result.thumbnail_variants.variants[0]
    variant.design = make_design(variant, "natural")
    variant.overlay_text = "ONLY $99?"
    variant.design.text_color = "#00ff00"
    variant.design.accent = "#0000ff"
    variant.design.text_style = "plain"
    variant.design.text_accent_first_line = True
    canvas = Image.new("RGB", (1280, 720))
    _draw_design_text(canvas, variant, [], None)
    assert (0, 0, 255) in canvas.getdata(), "first-line accent without emphasis"
    variant.design.text_emphasis = ["99"]
    canvas = Image.new("RGB", (1280, 720))
    _draw_design_text(canvas, variant, [], None)
    pixels = set(canvas.getdata())
    assert (0, 0, 255) in pixels and (0, 255, 0) in pixels
    assert make_design(variant, "editorial").text_emphasis == ["99"]


def test_live_atlas_preserves_layer_order_and_separate_pixels(design_job):
    variant = design_job.result.thumbnail_variants.variants[0]
    variant.design = make_design(variant, "editorial")
    output = design_job.result.output_dir / "thumbnails/live.jpg"
    render_variant(variant, output)
    keys = json.loads(output.with_suffix(".layers.json").read_text())
    assert keys == ["background", "scene", "headline", "logo"]
    with Image.open(output.with_suffix(".layers.png")) as atlas:
        assert atlas.size == (1280, 720 * len(keys))
        assert atlas.getpixel((10, 730))[3] == 0
        assert atlas.getpixel((1000, 1000))[3] == 255


def test_smooth_brush_softens_only_the_painted_mask_boundary():
    from youtube_ready.thumbnail_assets import paint_cutout_mask

    mask = Image.new("L", (100, 100))
    ImageDraw.Draw(mask).rectangle((50, 0, 99, 99), fill=255)
    paint_cutout_mask(mask, [(.5, .5, .2, "smooth", .4)])
    assert 0 < mask.getpixel((49, 50)) < mask.getpixel((50, 50)) < 255
    assert 0 < mask.getpixel((45, 50)) < 128
    assert 128 < mask.getpixel((54, 50)) < 255
    assert mask.getpixel((70, 50)) == 255
    assert mask.getpixel((49, 5)) == 0


def test_smoothing_keeps_separate_outline_silhouette(design_job):
    from youtube_ready.thumbnail_assets import cutout_outline_mask

    variant = design_job.result.thumbnail_variants.variants[0]
    variant.design = make_design(variant, "cutout_blur")
    cache = Path(variant.frame_path).parent / "cutouts"
    cache.mkdir()
    mask = Image.new("L", (1280, 720))
    ImageDraw.Draw(mask).rectangle((640, 100, 1000, 620), fill=255)
    mask.save(cache / "before.png")
    source = Path(variant.frame_path).name
    variant.design.cutout_masks[source] = "before.png"
    jobs.edit_thumbnail_cutout(design_job, variant.variant_id, "frame", [
        {"mode": "smooth", "x": .5, "y": .5, "radius": .05, "feather": .4},
    ])
    name = variant.design.cutout_masks[source]
    with Image.open(cache / name) as smoothed:
        assert 0 < smoothed.getpixel((639, 360)) < 255
    assert cutout_outline_mask(cache, name).tobytes() == mask.tobytes()


def test_outline_is_crisp_on_legacy_soft_mask():
    from youtube_ready.thumbnail_design import _paste_outlined_subject

    subject = Image.new("RGBA", (30, 30))
    alpha = Image.new("L", subject.size)
    for x in range(30):
        ImageDraw.Draw(alpha).line((x, 0, x, 29), fill=min(255, x * 12))
    subject.putalpha(alpha)
    canvas = Image.new("RGBA", subject.size)
    _paste_outlined_subject(canvas, subject, (0, 0), (255, 255, 255), 3)
    assert [canvas.getpixel((x, 15))[3] for x in range(7, 12)] == [0, 255, 255, 255, 0]


def test_fresh_concepts_keep_ai_lead_frame_and_template(design_job, monkeypatch):
    from youtube_ready.models import ThumbnailCompositionPlan
    from youtube_ready.thumbnail_design import planned_preset

    package = design_job.result.thumbnail_variants
    seed = package.variants[0]
    seed.composition = ThumbnailCompositionPlan(layout="person_led_with_text_space")
    seed.design = make_design(seed, planned_preset(seed))
    seed.visual_verified = True
    planned_frame = seed.frame_path
    assert seed.design.preset == "big_statement"
    sharper = Path(planned_frame).with_name("sharper.png")
    sharper_image = Image.new("RGB", (1280, 720), "blue")
    ImageDraw.Draw(sharper_image).rectangle((0, 0, 650, 719), fill="white")
    sharper_image.save(sharper)
    package.frames.append(ThumbnailFrame(path=str(sharper), timestamp=10, sharpness=900))
    monkeypatch.setattr("youtube_ready.thumbnails._score_frames", lambda frames: frames)

    result = jobs.create_thumbnail_concepts(design_job, seed.variant_id, keep_planned_lead=True)
    assert result.variants[0].frame_path == planned_frame
    assert result.variants[0].design.preset == "big_statement"
    assert result.variants[0].visual_verified
    assert result.variants[1].frame_path == str(sharper)
    assert not result.variants[1].visual_verified


def test_concept_picker_scores_duplicate_group_before_choosing_representative(design_job, monkeypatch):
    package = design_job.result.thumbnail_variants
    seed = package.variants[0]
    original = package.frames[0]
    original.sharpness = 100
    better_path = Path(original.path).with_name("better.png")
    better_path.write_bytes(Path(original.path).read_bytes())
    package.frames.append(original.model_copy(update={
        "path": str(better_path), "timestamp": 8, "is_duplicate": True,
        "has_face": True, "has_smile": True, "face_take_score": 100,
    }))
    monkeypatch.setattr("youtube_ready.thumbnails._score_frames", lambda frames: frames)
    picked = jobs._choose_concept_frames(design_job, package, seed)
    assert [frame.path for frame in picked] == [str(better_path)] * 3


def test_feature_templates_require_matching_photos_and_result_assets(design_job):
    variant = design_job.result.thumbnail_variants.variants[0]
    assert "feature_closeup" not in available_presets(variant)
    assert "in_use" not in available_presets(variant)
    assert "test_result" not in available_presets(variant)
    variant.visual_layout = "in_use"
    variant.visual_layout_frame = variant.frame_path
    assert make_design(variant, "in_use").layers[0].source_key == "frame"
    variant.visual_layout_frame = "other.jpg"
    assert "in_use" not in available_presets(variant)
    variant.source_assets["uploaded_assets"].extend([
        {"role": "detail", "path": "detail.png"}, {"role": "chart", "path": "measurement.png"}
    ])
    assert make_design(variant, "feature_closeup").layers[0].source_key == "detail.png"
    assert [layer.source_key for layer in make_design(variant, "product_detail").layers] == ["guitar.png", "detail.png"]
    assert make_design(variant, "test_result").layers[0].source_key == "measurement.png"


def test_moving_cutout_keeps_background_plate_fixed(design_job):
    variant = design_job.result.thumbnail_variants.variants[0]
    variant.design = make_design(variant, "editorial")
    layer = variant.design.layers[0]
    layer.bounds = ThumbnailRegion(x=.2, y=.1, width=.6, height=.8)
    layer.cutout = True
    variant.design.background_mode = "blur"
    cache = Path(variant.frame_path).parent / "cutouts"
    cache.mkdir()
    mask = Image.new("L", (1280, 720))
    ImageDraw.Draw(mask).rectangle((400, 150, 800, 650), fill=255)
    mask.save(cache / "manual.png")
    variant.design.cutout_masks[Path(variant.frame_path).name] = "manual.png"
    output = cache.parent / "variant-search.jpg"
    render_variant(variant, output)
    with Image.open(output.with_suffix(".layers.png")) as atlas:
        before = atlas.crop((0, 720, 1280, 1440)).tobytes()
        subject = atlas.crop((0, 1440, 1280, 2160)).tobytes()
    jobs.refine_thumbnail_design(design_job, variant.variant_id, "right", layer.layer_id)
    with Image.open(output.with_suffix(".layers.png")) as atlas:
        assert atlas.crop((0, 720, 1280, 1440)).tobytes() == before
        assert atlas.crop((0, 1440, 1280, 2160)).tobytes() != subject


@pytest.mark.parametrize("kind", ["arrow", "circle", "box", "underline"])
def test_graphic_elements_become_transparent_top_layers(design_job, kind):
    variant = design_job.result.thumbnail_variants.variants[0]
    variant.design = make_design(variant, "natural")
    variant.design.accent = "#00ff00"
    before = len(variant.design.layers)
    jobs.add_thumbnail_element(design_job, variant.variant_id, kind)
    layer = variant.design.layers[-1]
    assert len(variant.design.layers) == before + 1
    assert layer.role == kind and layer.cutout is False
    asset = Path(design_job.result.thumbnail_variants.uploaded_assets[-1].path)
    with Image.open(asset) as image:
        assert image.mode == "RGBA" and image.getpixel((0, 0))[3] == 0
        assert (0, 255, 0, 255) in image.getdata()
    keys = json.loads(Path(variant.rendered_path).with_suffix(".layers.json").read_text())
    assert layer.layer_id in keys


def test_graphic_element_rejects_unknown_kind(design_job):
    variant = design_job.result.thumbnail_variants.variants[0]
    with pytest.raises(ValueError):
        jobs.add_thumbnail_element(design_job, variant.variant_id, "explosion")


def test_auto_emphasis_picks_payload_words():
    from youtube_ready.thumbnail_design import auto_emphasis

    assert auto_emphasis("How smart is this guitar?") == ["is", "this", "guitar"]
    assert auto_emphasis("This looper changed everything") == ["changed", "everything"]
    assert auto_emphasis("Worth it?") == ["it"]
    assert auto_emphasis("") == []


def test_big_statement_renders_subject_layer_gradient_and_effects(design_job):
    from youtube_ready.thumbnail_design import _draw_design_text

    variant = design_job.result.thumbnail_variants.variants[0]
    variant.overlay_text = "How smart is this guitar?"
    variant.design = make_design(variant, "big_statement")
    design = variant.design
    assert design.text_gradient and design.text_shadow and design.text_underline
    assert design.text_emphasis == ["is", "this", "guitar"]
    subject = design.layers[0]
    assert subject.layer_id.startswith("subject-") and subject.cutout and subject.shadow
    output = design_job.result.output_dir / "thumbnails/big.jpg"
    render_variant(variant, output)
    keys = json.loads(output.with_suffix(".layers.json").read_text())
    assert subject.layer_id in keys
    assert not any(key.startswith("backdrop:") for key in keys), "subject layers never get a duplicate backdrop"
    canvas = Image.new("RGB", (1280, 720))
    _draw_design_text(canvas, variant, [], None)
    colours = set(canvas.getdata())
    # The gradient produces intermediate warm tones between #ffd21f and #ff7a00.
    assert any(r == 255 and 122 < g < 210 and b < 40 for r, g, b in colours)


def test_layer_effects_shadow_glow_opacity():
    from youtube_ready.models import ThumbnailLayer
    from youtube_ready.thumbnail_design import apply_layer_effects

    plate = Image.new("RGBA", (200, 200))
    ImageDraw.Draw(plate).rectangle((80, 80, 120, 120), fill=(255, 255, 255, 255))
    plain = ThumbnailLayer(layer_id="a", source_key="frame")
    assert apply_layer_effects(plate, plain, (255, 0, 0)) is plate
    glowing = apply_layer_effects(plate, plain.model_copy(update={"glow": True}), (255, 0, 0))
    assert glowing.getpixel((70, 100))[3] > 0, "glow spreads past the edge"
    faded = apply_layer_effects(plate, plain.model_copy(update={"opacity": .5}), (255, 0, 0))
    assert 120 <= faded.getpixel((100, 100))[3] <= 135


def test_cut_out_subject_becomes_its_own_layer_over_untouched_background(design_job):
    variant = design_job.result.thumbnail_variants.variants[0]
    variant.design = make_design(variant, "natural")
    jobs.refine_thumbnail_design(design_job, variant.variant_id, "cut_out_subject_layer")
    layers = variant.design.layers
    assert len(layers) == 1 and layers[0].layer_id.startswith("subject-") and layers[0].cutout
    assert variant.design.background_mode == "photo"
    jobs.refine_thumbnail_design(design_job, variant.variant_id, "duplicate_as_cutout", layers[0].layer_id)
    assert len(variant.design.layers) == 2 and variant.design.layers[1].cutout


@pytest.mark.parametrize("overlay,title,expected", [
    ("2 weeks later", "A real guitar review", "time_later"),
    ("Worth it?", "Enya vs Fender", "versus"),
    ("How smart is this guitar?", "A real guitar review", "question"),
    ("$59 rig", "A real guitar review", "number"),
    ("I finally tried it", "A real guitar review", "statement"),
])
def test_detect_format(design_job, overlay, title, expected):
    from youtube_ready.thumbnail_design import detect_format

    variant = design_job.result.thumbnail_variants.variants[0]
    variant.overlay_text, variant.title = overlay, title
    assert detect_format(variant) == expected


def test_three_options_get_different_presets(design_job):
    from youtube_ready.thumbnail_design import diversify_presets

    variants = design_job.result.thumbnail_variants.variants
    for variant in variants:
        variant.overlay_text = "How smart is this guitar?"
    presets = diversify_presets(variants)
    assert len(set(presets)) == 3, presets
    assert presets[0] == "big_statement"


@pytest.mark.parametrize("preset,overlay", [("time_later", "2 weeks later"), ("banner_statement", "I finally tried it"),
                                            ("versus", "Which one wins?"), ("diagonal_hero", "Built-in amp?")])
def test_format_templates_render(design_job, preset, overlay):
    variant = design_job.result.thumbnail_variants.variants[0]
    variant.overlay_text = overlay
    if preset == "versus":
        variant.title = "Enya vs a budget guitar"
    variant.design = make_design(variant, preset)
    output = design_job.result.output_dir / f"thumbnails/{preset}.jpg"
    render_variant(variant, output)
    keys = json.loads(output.with_suffix(".layers.json").read_text())
    assert "headline" in keys
    if preset == "versus":
        assert "badge" in keys and len([l for l in variant.design.layers if l.visible]) == 2
    if preset == "diagonal_hero":
        assert variant.design.layers[-1].rotation != 0
    if preset == "time_later":
        assert variant.design.text_emphasis == ["2", "weeks"] and variant.design.text_style == "banner"
    assert not any(key.startswith("backdrop:") for key in keys)


def test_timestamp_check_uses_real_pixels_and_returns_a_clearing_fix():
    from youtube_ready.models import ThumbnailLayer
    from youtube_ready.thumbnail_design import TIMESTAMP_ZONE, timestamp_overlap

    design = make_design.__globals__["ThumbnailDesign"]()
    design.text_bounds = make_design.__globals__["region"](.5, .5, .5, .5)
    design.layers = [ThumbnailLayer(layer_id="subject-1", source_key="frame", bounds=make_design.__globals__["region"](0, 0, 1, 1))]
    empty = Image.new("RGBA", (1280, 720))
    # A big box whose drawn pixels stay clear of the badge is NOT flagged.
    assert timestamp_overlap([("headline", empty), ("subject-1", empty)], design) is None
    # A full-canvas cutout whose pixels reach the badge gets a shrink that clears it.
    subject = Image.new("RGBA", (1280, 720))
    ImageDraw.Draw(subject).rectangle((700, 300, 1220, 719), fill=(255, 255, 255, 255))
    check = timestamp_overlap([("subject-1", subject)], design)
    fix = check["fixes"]["subject-1"]
    assert fix["width"] < 1 and fix["x"] + fix["width"] <= 1 and fix["y"] + fix["height"] <= 1
    # Applying the fix's scale to the drawn pixels really clears the badge.
    k = fix["width"]
    right = fix["x"] * 1280 + 1220 * k
    bottom = fix["y"] * 720 + 719 * k
    assert right < TIMESTAMP_ZONE[0] or bottom < TIMESTAMP_ZONE[1]
    # Text with room to slide just slides.
    text = Image.new("RGBA", (1280, 720))
    ImageDraw.Draw(text).rectangle((1000, 600, 1200, 690), fill=(255, 255, 255, 255))
    slide = timestamp_overlap([("headline", text)], design)["fixes"]["headline"]
    assert slide["width"] == .5 and (slide["x"] < .5 or slide["y"] < .5)


def test_scan_nearby_lists_scored_frames_and_use_switches_only_that_option(design_job, monkeypatch):
    from youtube_ready.models import ThumbnailFrame

    thumbs = design_job.result.output_dir / "thumbnails"
    frames = []
    for i, (offset, face, eyes) in enumerate([(-1.0, 0.0, False), (0.0, 2.0, False), (1.0, 3.0, True)]):
        path = thumbs / "burst" / f"near_{i}.jpg"
        path.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (64, 36), "gray").save(path)
        frames.append(ThumbnailFrame(timestamp=10 + offset, path=str(path), sharpness=50 + i,
                                     has_face=face > 0, face_take_score=face, eyes_visible=eyes, source="nearby"))
    monkeypatch.setattr("youtube_ready.thumbnails.scan_nearby_frames", lambda *a, **k: frames)
    monkeypatch.setattr(jobs, "_source_video_for_job", lambda job: Path("video.mp4"))
    variants = design_job.result.thumbnail_variants.variants
    variants[0].frame_timestamp = 10
    listed = jobs.scan_nearby_for_variant(design_job, variants[0].variant_id)
    assert [item["offset"] for item in listed] == [-1.0, 0.0, 1.0]
    assert [item["best"] for item in listed] == [False, False, True]
    before = [v.frame_path for v in variants[1:]]
    jobs.use_nearby_frame(design_job, variants[0].variant_id, listed[2]["filename"])
    assert variants[0].frame_path == frames[2].path and variants[0].frame_timestamp == 11
    assert [v.frame_path for v in variants[1:]] == before, "only the chosen option changes"
    with pytest.raises(KeyError):
        jobs.use_nearby_frame(design_job, variants[0].variant_id, "burst/unknown.jpg")


def test_every_cutout_route_produces_the_same_layer_model(design_job):
    from youtube_ready.thumbnail_design import normalize_cutouts

    variant = design_job.result.thumbnail_variants.variants[0]
    variant.source_assets = {}
    # Legacy implicit cutout (blur scene, no layers, design-wide outline) ...
    variant.design = make_design(variant, "natural")
    variant.design.background_mode, variant.design.subject_outline = "blur", True
    normalize_cutouts(variant)
    legacy = variant.design.layers
    assert len(legacy) == 1 and legacy[0].layer_id.startswith("subject-") and legacy[0].cutout and legacy[0].outline
    assert not variant.design.subject_outline
    # ... the Cutout-tab action, the old "cut out main photo" action and templates all agree.
    variant.design = make_design(variant, "natural")
    jobs.refine_thumbnail_design(design_job, variant.variant_id, "cut_out_main_photo")
    assert [layer.layer_id.startswith("subject-") for layer in variant.design.layers] == [True]
    template = make_design(variant, "cutout_blur")
    assert all(layer.cutout and layer.outline for layer in template.layers)


def test_template_previews_render_real_copies_without_touching_the_option(design_job):
    variant = design_job.result.thumbnail_variants.variants[0]
    variant.overlay_text = "How smart is this guitar?"
    variant.design = make_design(variant, "natural")
    before = variant.design.model_dump_json()
    previews = jobs.template_previews_for_variant(design_job, variant.variant_id)
    presets = {item["preset"] for item in previews}
    assert {"natural", "big_statement"} <= presets
    for item in previews:
        assert (design_job.result.output_dir / "thumbnails" / item["filename"]).is_file()
    assert variant.design.model_dump_json() == before, "previews never change the option itself"
    again = jobs.template_previews_for_variant(design_job, variant.variant_id)
    assert [item["filename"] for item in again] == [item["filename"] for item in previews], "cached"


def test_hiding_the_only_cutout_layer_saves_and_never_adds_a_layer(design_job):
    variant = design_job.result.thumbnail_variants.variants[0]
    variant.source_assets = {}
    variant.design = make_design(variant, "cutout_blur")
    jobs._rerender(design_job, variant)
    layers = variant.design.model_dump()["layers"]
    assert len(layers) == 1
    for _ in range(2):  # hide, then show again
        layers[0]["visible"] = not layers[0]["visible"]
        jobs.update_thumbnail_variant(design_job, variant.variant_id, {"design": {**variant.design.model_dump(), "layers": layers}})
        assert [layer.layer_id for layer in variant.design.layers] == [layers[0]["layer_id"]]
    # A duplicate id left by an older session is repaired instead of blocking every save.
    dup = {**variant.design.model_dump()}
    dup["layers"] = [layers[0], {**layers[0], "visible": False}]
    jobs.update_thumbnail_variant(design_job, variant.variant_id, {"design": dup})
    ids = [layer.layer_id for layer in variant.design.layers]
    assert len(ids) == 2 and len(set(ids)) == 2


def test_glow_uses_its_own_colour_falling_back_to_accent(design_job, monkeypatch):
    import youtube_ready.thumbnail_design as module

    seen = []
    monkeypatch.setattr(module, "apply_layer_effects", lambda plate, layer, colour: seen.append(colour) or plate)
    variant = design_job.result.thumbnail_variants.variants[0]
    variant.design = make_design(variant, "presenter_product")
    variant.design.accent = "#ff0000"
    render_variant(variant, design_job.result.output_dir / "thumbnails/glow-a.jpg")
    assert seen[-1] == (255, 0, 0)
    variant.design.glow_color = "#00ff00"
    render_variant(variant, design_job.result.output_dir / "thumbnails/glow-b.jpg")
    assert seen[-1] == (0, 255, 0)


def test_background_library_add_use_render_and_delete(design_job, tmp_path, monkeypatch):
    from youtube_ready import background_library

    monkeypatch.setattr(background_library, "_STORE", tmp_path / "library")
    source = tmp_path / "Studio Wall.png"
    Image.new("RGB", (2400, 1350), "#0000ff").save(source)
    item = background_library.add_background_file(source, "Studio Wall.png")
    assert item["name"] == "Studio Wall"
    assert [entry["filename"] for entry in background_library.list_backgrounds()] == [item["filename"]]
    with Image.open(background_library.resolve(item["filename"])) as stored:
        assert stored.width == 1920, "library images are capped at 1920px wide"
    with pytest.raises(FileNotFoundError):
        background_library.resolve("../../etc/passwd")
    with pytest.raises(ValueError):
        bad = tmp_path / "not-an-image.png"
        bad.write_text("nope")
        background_library.add_background_file(bad, "bad.png")

    variant = design_job.result.thumbnail_variants.variants[0]
    variant.overlay_text = ""
    variant.design = make_design(variant, "natural")
    jobs.use_library_background(design_job, variant.variant_id, item["filename"])
    design = variant.design
    assert design.background_mode == "library" and design.background_library == item["filename"]
    assert any(layer.layer_id.startswith("subject-") for layer in design.layers), "presenter is cut out on top"
    assert (design_job.result.output_dir / "thumbnails" / "backgrounds" / item["filename"]).is_file(), "copied into the session"
    with Image.open(variant.rendered_path) as rendered:
        r, g, b = rendered.getpixel((5, 5))
        assert b > 200 and r < 60, "the library image is the backdrop"
    # Deleting from the library never breaks a session that already uses it.
    background_library.delete_background(item["filename"])
    assert background_library.list_backgrounds() == []
    jobs._rerender(design_job, variant)
    assert not any("missing" in check["detail"] for check in variant.design_checks)

    saved = jobs.save_scene_to_library(design_job, variant.variant_id)
    assert background_library.resolve(saved["filename"]).is_file()
    assert background_library.save_background(Image.new("RGB", (10, 10)), "5.8 GHz Wireless 12s")["name"] == "5_8 GHz Wireless 12s"


def test_corrupt_library_background_degrades_instead_of_failing(design_job):
    variant = design_job.result.thumbnail_variants.variants[0]
    variant.design = make_design(variant, "natural")
    folder = design_job.result.output_dir / "thumbnails" / "backgrounds"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "broken.jpg").write_bytes(b"not really a jpeg")
    variant.design.background_mode, variant.design.background_library = "library", "broken.jpg"
    render_variant(variant, design_job.result.output_dir / "thumbnails/broken-bg.jpg")
    assert any("could not be read" in check["detail"] for check in variant.design_checks)


def test_uploads_only_keep_image_extensions():
    assert jobs._image_suffix("photo.PNG") == ".png"
    assert jobs._image_suffix("evil.html") == ".jpg"
    assert jobs._image_suffix(None) == ".jpg"


def test_layer_shadow_does_not_wrap_to_opposite_edge():
    from PIL import Image
    from youtube_ready.thumbnail_design import _shadow_from

    plate = Image.new("RGBA", (200, 100), (0, 0, 0, 0))
    plate.paste((255, 255, 255, 255), (0, 80, 200, 100))  # subject touching the bottom edge
    shadow = _shadow_from(plate).getchannel("A")
    assert shadow.crop((0, 0, 200, 20)).getextrema()[1] == 0


def test_shadow_style_controls_direction_distance_and_colour():
    from PIL import Image

    from youtube_ready.models import ShadowStyle
    from youtube_ready.thumbnail_design import cast_shadow

    plate = Image.new("RGBA", (200, 200))
    plate.paste((255, 255, 255, 255), (90, 90, 110, 110))
    down = cast_shadow(plate, ShadowStyle(distance=40, angle=90, blur=0, opacity=1, color="#ff0000"))
    left = cast_shadow(plate, ShadowStyle(distance=40, angle=180, blur=0, opacity=1))
    assert down.getpixel((100, 140))[3] == 255 and down.getpixel((100, 140))[:3] == (255, 0, 0)
    assert down.getpixel((100, 60))[3] == 0
    assert left.getpixel((60, 100))[3] == 255 and left.getpixel((140, 100))[3] == 0


def test_glow_size_and_strength_widen_the_halo():
    from PIL import Image

    from youtube_ready.models import GlowStyle
    from youtube_ready.thumbnail_design import cast_glow

    plate = Image.new("RGBA", (200, 200))
    plate.paste((255, 255, 255, 255), (90, 90, 110, 110))
    small = cast_glow(plate, GlowStyle(size=4, strength=1), (255, 200, 0))
    large = cast_glow(plate, GlowStyle(size=30, strength=3), (255, 200, 0))
    assert large.getpixel((100, 135))[3] > small.getpixel((100, 135))[3]
    assert large.getpixel((100, 100))[:3] == (255, 200, 0)


def test_concept_set_gives_each_picture_its_own_headline(design_job):
    seed = design_job.result.thumbnail_variants.variants[0]
    seed.overlay_text = "Carbon Fiber"
    seed.overlay_options = ["Worth £500?", "Gig Ready"]
    for other in design_job.result.thumbnail_variants.variants[1:]:
        other.overlay_text = "Carbon Fiber"
    package = jobs.create_thumbnail_concepts(design_job, "v0")
    texts = [v.overlay_text for v in package.variants if v.overlay_text]
    assert len(texts) == len(set(texts)) and texts[0] == "Carbon Fiber"
