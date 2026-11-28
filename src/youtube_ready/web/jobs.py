from __future__ import annotations

import dataclasses
import json
import queue
import shutil
import tempfile
import threading
import time
import uuid
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass, field
from functools import wraps
from pathlib import Path

from youtube_ready.ai_runtime import ensure_ai_runtime
from youtube_ready.branding import load_branding_profile
from youtube_ready.models import (
    CropBox,
    PublishingMetadata,
    TextLayout,
    ThumbnailPackage,
    ThumbnailVariant,
    ThumbnailVariantPackage,
    ThumbnailDesign,
    ThumbnailLayer,
    ThumbnailRegion,
    UploadedThumbnailAsset,
    TitleSuggestion,
    Transcript,
)
from youtube_ready.pipeline import PipelineResult, _render_package, run_pipeline
from youtube_ready.render import compute_crop_box, render_variant, resolve_frame_path
from youtube_ready.thumbnail_design import available_presets, make_design, planned_preset, validate_design_sources
from youtube_ready.thumbnails import (
    classify_thumbnail_asset,
    extract_candidate_frames,
    find_better_take,
    generate_thumbnail_variants,
    migrate_legacy_package,
    recheck_rendered_thumbnail,
    refresh_thumbnail_assistant_fields,
    render_thumbnail_ideas,
    select_top_frames,
    suggest_overlay_ideas,
    validate_variant,
    variants_to_legacy_package,
)

UPLOAD_DIR = Path(tempfile.gettempdir()) / "youtube-ready-uploads"

# faster-whisper and Ollama are both heavy on CPU/GPU; run one video at a time
# so a second upload queues instead of starving the first.
_EXECUTOR = ThreadPoolExecutor(max_workers=1, thread_name_prefix="youtube-ready-job")


@dataclass
class Job:
    id: str
    status: str = "queued"
    error: str | None = None
    result: PipelineResult | None = None
    video_path: Path | None = None
    ai_runtime_status: dict | None = None
    _messages: list[str] = field(default_factory=list)
    _subscribers: list["queue.Queue[str]"] = field(default_factory=list)
    _lock: threading.Lock = field(default_factory=threading.Lock)
    _studio_lock: threading.RLock = field(default_factory=threading.RLock, repr=False)
    _thumbnail_continue: threading.Event = field(default_factory=threading.Event)
    _thumbnail_plan_mode: str | None = None
    # What a long-running thumbnail-studio request (generate/regenerate/recheck/
    # render/...) is doing right now. These run as plain blocking POSTs after the
    # main pipeline has finished, so they can't use the SSE stream (which already
    # ended with "done"); the frontend polls `activity_dict()` instead.
    _activity: str | None = None
    _activity_started: float | None = None
    _activity_step_started: float | None = None

    @contextmanager
    def activity(self, message: str) -> Iterator[None]:
        """Mark a studio operation as in progress for the duration of the block."""
        now = time.monotonic()
        self._activity, self._activity_started, self._activity_step_started = message, now, now
        try:
            yield
        finally:
            self._activity = self._activity_started = self._activity_step_started = None

    def set_activity_step(self, message: str) -> None:
        """Update the current step of an in-progress `activity` (no-op outside one)."""
        if self._activity_started is None:
            return
        self._activity = message
        self._activity_step_started = time.monotonic()

    def activity_dict(self) -> dict:
        now = time.monotonic()
        return {
            "active": self._activity_started is not None,
            "message": self._activity,
            "elapsed": round(now - self._activity_started, 1) if self._activity_started else 0.0,
            "step_elapsed": round(now - self._activity_step_started, 1) if self._activity_step_started else 0.0,
        }

    def emit(self, event: dict) -> None:
        message = json.dumps(event)
        with self._lock:
            self._messages.append(message)
            for subscriber in self._subscribers:
                subscriber.put(message)

    def subscribe(self) -> "queue.Queue[str]":
        subscriber: "queue.Queue[str]" = queue.Queue()
        with self._lock:
            for message in self._messages:
                subscriber.put(message)
            self._subscribers.append(subscriber)
        return subscriber

    def unsubscribe(self, subscriber: "queue.Queue[str]") -> None:
        with self._lock:
            if subscriber in self._subscribers:
                self._subscribers.remove(subscriber)

    def as_dict(self) -> dict:
        files = []
        output_dir = None
        thumbnails = None
        thumbnail_variants = None
        if self.result is not None:
            output_dir = str(self.result.output_dir)
            files = sorted(
                p.name
                for p in self.result.output_dir.iterdir()
                if p.is_file() and p != self.video_path
            )
            if self.result.thumbnails is not None:
                thumbnails = {
                    "source": self.result.thumbnails.source,
                    "fallback_reason": self.result.thumbnails.fallback_reason,
                    "ideas": [
                        {
                            "concept": idea.concept,
                            "overlay_text": idea.overlay_text,
                            "visual_description": idea.visual_description,
                            "image_prompt": idea.image_prompt,
                            "frame_filename": _thumbnail_relative_path(idea.frame_path, self.result.output_dir),
                        }
                        for idea in self.result.thumbnails.ideas
                    ],
                }
            if self.result.thumbnail_variants is not None:
                thumbnail_variants = _variant_package_dict(self.result.thumbnail_variants, self.result.output_dir)
        return {
            "id": self.id,
            "status": self.status,
            "error": self.error,
            "output_dir": output_dir,
            "files": files,
            "thumbnails": thumbnails,
            "thumbnail_variants": thumbnail_variants,
            "ai_runtime": self.ai_runtime_status,
        }


class JobStore:
    def __init__(self) -> None:
        self._jobs: dict[str, Job] = {}
        self._lock = threading.Lock()

    def create(self) -> Job:
        job = Job(id=uuid.uuid4().hex[:12])
        with self._lock:
            self._jobs[job.id] = job
        return job

    def get(self, job_id: str) -> Job | None:
        with self._lock:
            return self._jobs.get(job_id)

    def put(self, job: Job) -> None:
        with self._lock:
            self._jobs[job.id] = job

    def drop(self, job_id: str) -> None:
        with self._lock:
            self._jobs.pop(job_id, None)


JOBS = JobStore()


# --- Session management (past runs on disk) --------------------------------
#
# A "session" is just a previous run's output directory — its name (e.g.
# my-video-20260914-131826) doubles as the job id once loaded, so the existing
# /api/jobs/{id}/... endpoints work unmodified for a reloaded session.

_DONE_MARKER = "youtube_metadata.json"


def _is_session_dir(path: Path) -> bool:
    return path.is_dir() and (path / _DONE_MARKER).is_file()


def _resolve_session_dir(root: str | Path, name: str) -> Path:
    """Resolve `name` to a session directory that is a direct child of `root`,
    rejecting anything that would escape it (e.g. `../..`, an absolute path)."""
    root_resolved = Path(root).expanduser().resolve()
    candidate = (root_resolved / Path(name).name).resolve()
    if candidate.parent != root_resolved or not _is_session_dir(candidate):
        raise FileNotFoundError(f"unknown session {name!r}")
    return candidate


def list_sessions(root: str | Path) -> list[dict]:
    root_path = Path(root).expanduser()
    if not root_path.is_dir():
        return []
    sessions = []
    for entry in root_path.iterdir():
        if not _is_session_dir(entry):
            continue
        title = entry.name
        try:
            metadata = json.loads((entry / _DONE_MARKER).read_text(encoding="utf-8"))
            titles = metadata.get("titles") or []
            if titles and titles[0].get("title"):
                title = titles[0]["title"]
        except (OSError, ValueError):
            pass
        sessions.append(
            {
                "name": entry.name,
                "title": title,
                "created": entry.stat().st_mtime,
                "has_video": any(entry.glob("source.*")),
            }
        )
    sessions.sort(key=lambda item: item["created"], reverse=True)
    return sessions


def load_session(root: str | Path, name: str) -> Job:
    """Reconstruct a Job from a previous run's output directory so it can be
    browsed again through the normal job endpoints."""
    session_dir = _resolve_session_dir(root, name)
    existing = JOBS.get(session_dir.name)
    if existing is not None and existing.result is not None:
        return existing

    try:
        transcript = Transcript.model_validate_json((session_dir / "transcript.json").read_text(encoding="utf-8"))
        metadata = PublishingMetadata.model_validate_json((session_dir / _DONE_MARKER).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise FileNotFoundError(f"session {name!r} is missing or has corrupt output files") from exc
    ai_runtime_status = None
    if metadata.backend and metadata.model:
        ai_runtime_status = ensure_ai_runtime(metadata.backend, metadata.model, start=True).as_dict()

    thumbnails = None
    thumbnails_path = session_dir / "thumbnail_ideas.json"
    if thumbnails_path.is_file():
        try:
            thumbnails = ThumbnailPackage.model_validate_json(thumbnails_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            thumbnails = None

    thumbnail_variants = None
    variants_path = session_dir / "thumbnail_variants.json"
    if variants_path.is_file():
        try:
            thumbnail_variants = ThumbnailVariantPackage.model_validate_json(variants_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            thumbnail_variants = None
    elif thumbnails is not None and thumbnails.ideas:
        # Session predates the versioned variant schema: migrate on the fly so the
        # Thumbnail Studio tab still shows up, and persist it so this only happens once.
        thumbnail_variants = migrate_legacy_package(thumbnails, metadata.titles)
        try:
            variants_path.write_text(thumbnail_variants.model_dump_json(indent=2), encoding="utf-8")
        except OSError:
            pass

    if thumbnail_variants is not None:
        _relocate_thumbnail_paths(thumbnail_variants, session_dir)
        refresh_thumbnail_assistant_fields(thumbnail_variants, transcript, metadata.packaging_brief)
        thumbnails = variants_to_legacy_package(thumbnail_variants)
        try:
            variants_path.write_text(thumbnail_variants.model_dump_json(indent=2), encoding="utf-8")
            thumbnails_path.write_text(thumbnails.model_dump_json(indent=2), encoding="utf-8")
            (session_dir / "thumbnail_ideas.txt").write_text(render_thumbnail_ideas(thumbnails), encoding="utf-8")
        except OSError:
            pass

    video_path = next(session_dir.glob("source.*"), None)

    job = Job(id=session_dir.name, status="done")
    # Plans generated but never rendered (e.g. the server restarted, or the page
    # was reloaded before clicking "Render thumbnails") must reopen in the same
    # waiting state, otherwise /continue rejects them and the UI has no way to
    # render them at all.
    if thumbnail_variants is not None and any(not v.rendered_path for v in thumbnail_variants.variants):
        job.status = "waiting_for_thumbnail_assets"
        job._thumbnail_plan_mode = "manual"
    job.ai_runtime_status = ai_runtime_status
    job.result = PipelineResult(
        output_dir=session_dir,
        transcript=transcript,
        metadata=metadata,
        thumbnails=thumbnails,
        thumbnail_variants=thumbnail_variants,
    )
    job.video_path = video_path
    JOBS.put(job)
    return job


def delete_session(root: str | Path, name: str) -> None:
    session_dir = _resolve_session_dir(root, name)
    shutil.rmtree(session_dir)
    JOBS.drop(session_dir.name)


# --- Thumbnail Studio: editing, regenerating and rendering variants --------


def _thumbnail_relative_path(path: str | None, output_dir: Path) -> str | None:
    if not path:
        return None
    thumbnails_dir = (output_dir / "thumbnails").resolve()
    try:
        resolved = Path(path).resolve()
        if resolved.is_relative_to(thumbnails_dir):
            return resolved.relative_to(thumbnails_dir).as_posix()  # URL path, also on Windows
    except (OSError, ValueError):
        pass
    return Path(path).name


def _variant_package_dict(package: ThumbnailVariantPackage, output_dir: Path) -> dict:
    return {
        "schema_version": package.schema_version,
        "source": package.source,
        "model": package.model,
        "backend": package.backend,
        "fallback_reason": package.fallback_reason,
        "style_intent": package.style_intent,
        "experiment_mode": package.experiment_mode,
        "experiment_results": package.experiment_results,
        "uploaded_assets": [asset.model_dump() for asset in package.uploaded_assets],
        "frames": [
            {
                "timestamp": frame.timestamp,
                "filename": _thumbnail_relative_path(frame.path, output_dir),
                "preview_filename": _thumbnail_relative_path(frame.preview_path, output_dir),
                "is_duplicate": frame.is_duplicate,
                "has_face": frame.has_face,
                "eyes_visible": frame.eyes_visible,
                "has_smile": frame.has_smile,
                "source": frame.source,
            }
            for frame in package.frames
        ],
        "variants": [_variant_dict(v, output_dir) for v in package.variants],
    }


def _variant_dict(variant: ThumbnailVariant, output_dir: Path) -> dict:
    return {
        "variant_id": variant.variant_id,
        "strategy": variant.strategy,
        "style_intent": variant.style_intent,
        "title": variant.title,
        "overlay_text": variant.overlay_text,
        "overlay_options": variant.overlay_options,
        "visual_rationale": variant.visual_rationale,
        "audience_promise": variant.audience_promise,
        "frame_timestamp": variant.frame_timestamp,
        "frame_filename": _thumbnail_relative_path(variant.frame_path, output_dir),
        "crop": variant.crop.model_dump(),
        "focal_x": variant.focal_x,
        "focal_y": variant.focal_y,
        "text": variant.text.model_dump(),
        "rendered_filename": _thumbnail_relative_path(variant.rendered_path, output_dir),
        "visual_verified": variant.visual_verified,
        "source": variant.source,
        "model": variant.model,
        "backend": variant.backend,
        "fallback_reason": variant.fallback_reason,
        "warnings": variant.warnings,
        "assessment": variant.assessment.model_dump() if variant.assessment else None,
        "composition": variant.composition.model_dump() if variant.composition else None,
        "advice": variant.advice.model_dump() if variant.advice else None,
        "recheck": variant.recheck.model_dump() if variant.recheck else None,
        "source_assets": variant.source_assets,
        "edit_prompt": variant.edit_prompt,
        "fallback_plan": variant.fallback_plan,
        "design": variant.design.model_dump() if variant.design else None,
        "design_checks": variant.design_checks,
        "history": [{"label": item.get("label"), "index": index} for index, item in enumerate(variant.history)],
        "available_presets": available_presets(variant),
        "recommended_preset": planned_preset(variant),
    }


def _require_variants(job: Job) -> ThumbnailVariantPackage:
    if job.result is None or job.result.thumbnail_variants is None:
        raise ValueError("this job has no thumbnail variants (thumbnails may have been disabled for this run)")
    return job.result.thumbnail_variants


def _find_variant(package: ThumbnailVariantPackage, variant_id: str) -> ThumbnailVariant:
    for variant in package.variants:
        if variant.variant_id == variant_id:
            return variant
    raise KeyError(f"unknown thumbnail variant {variant_id!r}")


def _persist_variant_package(job: Job, package: ThumbnailVariantPackage) -> None:
    assert job.result is not None
    output_dir = job.result.output_dir
    (output_dir / "thumbnail_variants.json").write_text(package.model_dump_json(indent=2), encoding="utf-8")
    legacy = variants_to_legacy_package(package)
    (output_dir / "thumbnail_ideas.json").write_text(legacy.model_dump_json(indent=2), encoding="utf-8")
    (output_dir / "thumbnail_ideas.txt").write_text(render_thumbnail_ideas(legacy), encoding="utf-8")
    job.result = dataclasses.replace(job.result, thumbnails=legacy, thumbnail_variants=package)
    chapters_text = (output_dir / "chapters.txt").read_text(encoding="utf-8") if (output_dir / "chapters.txt").is_file() else ""
    thumbnails_text = render_thumbnail_ideas(legacy)
    (output_dir / "youtube_package.md").write_text(
        _render_package(job.result.metadata, chapters_text, thumbnails_text),
        encoding="utf-8",
    )


def _source_video_for_job(job: Job) -> Path:
    assert job.result is not None
    if job.video_path and job.video_path.is_file():
        return job.video_path
    for candidate in job.result.output_dir.glob("source.*"):
        if candidate.is_file():
            return candidate
    raise FileNotFoundError("source video is not available for thumbnail extraction")


def _serial_studio_edit(function):
    """Keep concurrent slider/upload requests from losing each other's edits."""
    @wraps(function)
    def wrapped(job: Job, *args, **kwargs):
        with job._studio_lock:
            return function(job, *args, **kwargs)
    return wrapped


@_serial_studio_edit
def generate_thumbnail_plan_for_job(job: Job, *, style_intent: str = "balanced", fixed_title: str | None = None) -> ThumbnailVariantPackage:
    """Extract frames and create thumbnail plans only when explicitly requested."""
    if job.result is None:
        raise ValueError("this job has no completed publishing pack")
    if job.status not in {"done", "waiting_for_thumbnail_assets"}:
        raise ValueError("thumbnail generation is only available after transcription and metadata finish")

    with job.activity("Preparing thumbnail generation"):
        if fixed_title:
            return _generate_thumbnail_plan(job, style_intent=style_intent, fixed_title=fixed_title)
        return _generate_thumbnail_plan(job, style_intent=style_intent)


def _generate_thumbnail_plan(job: Job, *, style_intent: str, fixed_title: str | None = None) -> ThumbnailVariantPackage:
    assert job.result is not None
    metadata = job.result.metadata
    if metadata.backend and metadata.model:
        job.set_activity_step(f"Starting the local AI runtime ({metadata.backend}: {metadata.model})")
        status = ensure_ai_runtime(metadata.backend, metadata.model, start=True)
        job.ai_runtime_status = status.as_dict()

    source_video = _source_video_for_job(job)
    output_dir = job.result.output_dir
    previous = job.result.thumbnail_variants
    frame_dir = output_dir / "thumbnails"
    if previous is not None:
        # Never overwrite frames referenced by older plans or creator edits.
        frame_dir /= f"frames-{uuid.uuid4().hex[:10]}"
    job.set_activity_step("Extracting candidate frames from the video with ffmpeg")
    candidate_frames = extract_candidate_frames(
        source_video,
        frame_dir,
        chapter_timestamps=[chapter.start for chapter in metadata.chapters],
    )
    job.set_activity_step(f"Scoring {len(candidate_frames)} candidate frames for sharpness and faces")
    top_frames = select_top_frames(candidate_frames)
    branding = load_branding_profile()
    uploaded_assets = job.result.thumbnail_variants.uploaded_assets if job.result.thumbnail_variants else []
    package = generate_thumbnail_variants(
        job.result.transcript,
        top_frames,
        model=metadata.model,
        backend=metadata.backend or "ollama",
        titles=[TitleSuggestion(title=fixed_title, reason="Creator-selected title")] * 3 if fixed_title else metadata.titles,
        brief=metadata.packaging_brief,
        prohibited_phrases=branding.prohibited_phrases,
        style_intent=style_intent,
        uploaded_assets=uploaded_assets,
        on_progress=job.set_activity_step,
    )
    for variant in package.variants:
        if variant.design is None:
            variant.design = make_design(variant, "natural")
    if previous is not None:
        archive = output_dir / "thumbnails" / "versions"
        archive.mkdir(parents=True, exist_ok=True)
        generation_id = uuid.uuid4().hex[:10]
        archived = previous.model_copy(deep=True)
        for variant in archived.variants:
            if not variant.rendered_path or not Path(variant.rendered_path).is_file():
                continue
            old_render = Path(variant.rendered_path)
            snapshot = archive / f"renders-{generation_id}"
            snapshot.mkdir(exist_ok=True)
            target = snapshot / old_render.name
            shutil.copy2(old_render, target)
            variant.rendered_path = str(target)
            for width in (320, 168):
                preview = old_render.with_name(f"{old_render.stem}-{width}.jpg")
                if preview.is_file():
                    shutil.copy2(preview, snapshot / preview.name)
        (archive / f"plan-{generation_id}.json").write_text(archived.model_dump_json(indent=2), encoding="utf-8")
        package.experiment_results = list(previous.experiment_results)
    # Deliberately not rendered yet: while `waiting_for_thumbnail_assets`, edits
    # and uploads are refreshed without rendering (see `_refresh_and_persist_
    # without_render`) so the client's "Render thumbnails" button — the only
    # trigger for `_render_thumbnail_package`/`continue_thumbnail_render` — stays
    # visible (it keys off `rendered_filename` being absent) until the user is
    # done adjusting things and explicitly asks for the rendered result.
    _persist_variant_package(job, package)
    job.status = "waiting_for_thumbnail_assets"
    job._thumbnail_plan_mode = "manual"
    return package


def _render_variants_in_place(job: Job, package: ThumbnailVariantPackage) -> None:
    assert job.result is not None
    branding = load_branding_profile()
    total = len(package.variants)
    for index, variant in enumerate(package.variants, start=1):
        job.set_activity_step(f"Rendering the {variant.strategy} thumbnail ({index}/{total})")
        output_path = job.result.output_dir / "thumbnails" / f"variant-{variant.strategy}.jpg"
        variant.rendered_path = render_variant(variant, output_path, branding=branding)
        variant.warnings = validate_variant(
            variant,
            job.result.metadata.packaging_brief,
            transcript=job.result.transcript,
            prohibited_phrases=branding.prohibited_phrases,
        )
        variant.recheck = None  # stale once the composition it was checked against changes
    _persist_variant_package(job, package)


def _render_thumbnail_package(job: Job) -> ThumbnailVariantPackage:
    assert job.result is not None and job.result.thumbnail_variants is not None
    package = job.result.thumbnail_variants
    refresh_thumbnail_assistant_fields(package, job.result.transcript, job.result.metadata.packaging_brief)
    _render_variants_in_place(job, package)
    return package


def _refresh_and_persist_without_render(job: Job, package: ThumbnailVariantPackage) -> None:
    assert job.result is not None
    refresh_thumbnail_assistant_fields(package, job.result.transcript, job.result.metadata.packaging_brief)
    _persist_variant_package(job, package)


def _rerender(job: Job, variant: ThumbnailVariant) -> None:
    assert job.result is not None
    branding = load_branding_profile()
    if job.result.thumbnail_variants:
        refresh_thumbnail_assistant_fields(
            job.result.thumbnail_variants,
            job.result.transcript,
            job.result.metadata.packaging_brief,
        )
    output_path = job.result.output_dir / "thumbnails" / f"variant-{variant.strategy}.jpg"
    variant.rendered_path = render_variant(variant, output_path, branding=branding)
    variant.warnings = validate_variant(
        variant,
        job.result.metadata.packaging_brief,
        transcript=job.result.transcript,
        prohibited_phrases=branding.prohibited_phrases,
    )
    variant.recheck = None  # stale once the composition it was checked against changes


def _persist_after_variant_change(job: Job, package: ThumbnailVariantPackage, variant: ThumbnailVariant) -> None:
    """Shared tail end of every edit/upload entry point (update_thumbnail_variant,
    upload_thumbnail_frame, upload_thumbnail_asset): while a manual plan is still
    `waiting_for_thumbnail_assets`, changes are refreshed but deliberately not
    rendered (batched — see `generate_thumbnail_plan_for_job`'s comment); once the
    plan has been rendered at least once (status moves past that), every further
    edit re-renders immediately. Kept as one function specifically so the two
    branches can't drift out of sync between call sites the way they did before."""
    assert job.result is not None
    if job.status == "waiting_for_thumbnail_assets" and not variant.rendered_path:
        _refresh_and_persist_without_render(job, package)
    else:
        _rerender(job, variant)
        _persist_variant_package(job, package)


@_serial_studio_edit
def update_thumbnail_variant(job: Job, variant_id: str, updates: dict) -> ThumbnailVariant:
    """Apply creator edits (title, overlay, frame, crop/focal point, text layout),
    re-render deterministically, and persist. Any subset of fields may be supplied."""
    package = _require_variants(job)
    original = _find_variant(package, variant_id)
    variant = original.model_copy(deep=True)
    proposed_design = None
    if "design" in updates:
        proposed_design = ThumbnailDesign.model_validate(updates["design"])
        proposed = variant.model_copy(update={"design": proposed_design})
        from youtube_ready.thumbnail_design import normalize_cutouts
        normalize_cutouts(proposed)  # also repairs duplicate layer ids from older sessions
        proposed_design = proposed.design
        validate_design_sources(proposed)
    if "preset" in updates:
        proposed_design = make_design(variant, str(updates["preset"]))
    _remember_variant(variant, "Before edit")
    if proposed_design is not None:
        variant.design = proposed_design
    frames_by_name = {Path(f.path).name: f for f in package.frames if f.path}
    # API filenames include generation subfolders; prefer those exact keys.
    frames_by_name.update({_thumbnail_relative_path(f.path, job.result.output_dir): f
                           for f in package.frames if f.path})

    if "title" in updates:
        variant.title = str(updates["title"])
    if "overlay_text" in updates:
        variant.overlay_text = str(updates["overlay_text"])
    if "visual_rationale" in updates:
        variant.visual_rationale = str(updates["visual_rationale"])
    if "audience_promise" in updates:
        variant.audience_promise = str(updates["audience_promise"])
    if "style_intent" in updates:
        style_intent = str(updates["style_intent"])
        if style_intent in {"clear", "balanced", "bold"}:
            variant.style_intent = style_intent
    if "frame_filename" in updates:
        chosen = frames_by_name.get(updates["frame_filename"])
        if chosen is None:
            raise KeyError(f"unknown candidate frame {updates['frame_filename']!r}")
        if variant.frame_path != chosen.path:
            variant.visual_verified = False
        variant.frame_path = chosen.path
        variant.frame_timestamp = chosen.timestamp
        variant.crop = CropBox()
    if "text" in updates and isinstance(updates["text"], dict):
        variant.text = TextLayout.model_validate({**variant.text.model_dump(), **updates["text"]})
        variant.text_position_edited = True

    focal_x = updates.get("focal_x", variant.focal_x)
    focal_y = updates.get("focal_y", variant.focal_y)
    zoom = updates.get("zoom")
    if "focal_x" in updates or "focal_y" in updates or zoom is not None:
        variant.focal_x, variant.focal_y = float(focal_x), float(focal_y)
        output_path = job.result.output_dir / "thumbnails" / f"variant-{variant.strategy}.jpg"
        resolved_frame_path = resolve_frame_path(variant.frame_path, output_path)
        if zoom is not None and resolved_frame_path and resolved_frame_path.is_file():
            from PIL import Image

            with Image.open(resolved_frame_path) as image:
                variant.crop = compute_crop_box(image.size, variant.focal_x, variant.focal_y, float(zoom))
        else:
            variant.crop = CropBox()

    # Validate first, then commit: an invalid crop/source must not partially
    # change a title, experiment mode or the version history in memory.
    variant = ThumbnailVariant.model_validate(variant.model_dump())
    for name in ThumbnailVariant.model_fields:
        setattr(original, name, getattr(variant, name))
    if "style_intent" in updates:
        package.style_intent = original.style_intent
    if package.experiment_mode == "thumbnail_only" and len({v.title for v in package.variants}) > 1:
        package.experiment_mode = "paired"
    if any(key in updates for key in ("frame_filename", "design", "preset")) and job.status == "waiting_for_thumbnail_assets":
        _rerender(job, original)
        _persist_variant_package(job, package)
    else:
        _persist_after_variant_change(job, package, original)
    if "frame_filename" in updates and updates.get("apply_frame_to_all") is True:
        for sibling in package.variants:
            if sibling.variant_id != variant_id:
                update_thumbnail_variant(job, sibling.variant_id, {"frame_filename": updates["frame_filename"]})
    return original


@_serial_studio_edit
def regenerate_thumbnail_variant(job: Job, variant_id: str) -> ThumbnailVariant:
    """Re-run generation for every strategy using the same frames/titles/brief, but
    only replace the requested variant's textual content (frame, overlay, rationale,
    promise) so a creator's edits to the other two packages are left untouched."""
    assert job.result is not None
    package = _require_variants(job)
    target = _find_variant(package, variant_id)
    _remember_variant(target, "Before regenerating")
    branding = load_branding_profile()

    with job.activity(f"Regenerating the {target.strategy} thumbnail"):
        _regenerate_into(job, package, target, branding)
    return target


def _regenerate_into(
    job: Job, package: ThumbnailVariantPackage, target: ThumbnailVariant, branding
) -> None:
    assert job.result is not None
    metadata = job.result.metadata
    fresh = generate_thumbnail_variants(
        job.result.transcript,
        package.frames,
        # Always retry with whichever model was configured for this run, even if that
        # earlier attempt fell back to heuristic (e.g. Ollama wasn't running yet) —
        # otherwise "Regenerate" can never use AI once a run has fallen back once.
        model=metadata.model,
        backend=metadata.backend or "ollama",
        titles=metadata.titles,
        brief=metadata.packaging_brief,
        prohibited_phrases=branding.prohibited_phrases,
        style_intent=target.style_intent,
        uploaded_assets=package.uploaded_assets,
        on_progress=job.set_activity_step,
    )
    replacement = next((v for v in fresh.variants if v.strategy == target.strategy), None)
    if replacement is None:
        raise ValueError(f"could not regenerate a '{target.strategy}' variant")

    target.overlay_text = replacement.overlay_text
    target.visual_rationale = replacement.visual_rationale
    target.audience_promise = replacement.audience_promise
    target.frame_path = replacement.frame_path
    target.frame_timestamp = replacement.frame_timestamp
    target.crop = CropBox()
    target.source = replacement.source
    target.model = replacement.model
    target.backend = replacement.backend
    target.fallback_reason = replacement.fallback_reason
    target.assessment = replacement.assessment
    target.composition = replacement.composition
    target.visual_layout = replacement.visual_layout
    target.visual_layout_frame = replacement.visual_layout_frame
    target.visual_verified = replacement.visual_verified
    if target.design and target.design.preset not in available_presets(target):
        from youtube_ready.thumbnail_design import planned_preset
        target.design = make_design(target, planned_preset(target))
    target.advice = replacement.advice
    target.source_assets = replacement.source_assets
    target.edit_prompt = replacement.edit_prompt
    target.fallback_plan = replacement.fallback_plan

    job.set_activity_step(f"Rendering the {target.strategy} thumbnail")
    _rerender(job, target)
    _persist_variant_package(job, package)


@_serial_studio_edit
def recheck_thumbnail_variant(job: Job, variant_id: str) -> ThumbnailVariant:
    """Vision-assess the actual rendered thumbnail (not the raw source frame/assets)
    so a creator can check whether the finished composition is actually strong
    after adjusting crop, text, style, or supporting assets and rendering."""
    assert job.result is not None
    package = _require_variants(job)
    variant = _find_variant(package, variant_id)
    metadata = job.result.metadata
    with job.activity(f"Asking {metadata.model} to look at the rendered {variant.strategy} thumbnail"):
        variant.recheck = recheck_rendered_thumbnail(
            metadata.model, metadata.backend or "ollama", variant, metadata.packaging_brief
        )
    _persist_variant_package(job, package)
    return variant


@_serial_studio_edit
def find_better_take_for_variant(job: Job, variant_id: str) -> ThumbnailVariant:
    """Look a couple of seconds either side of the current frame for one with
    a stronger on-camera take (facing the camera, smiling, sharper/bigger
    face) and swap to it if one is clearly better. Raises ValueError with a
    specific reason when it can't help (no face in the current frame, ffmpeg/
    OpenCV missing, or nothing nearby scores meaningfully better)."""
    assert job.result is not None
    package = _require_variants(job)
    variant = _find_variant(package, variant_id)
    if not variant.frame_path or variant.frame_timestamp is None:
        raise ValueError("this package has no extracted video frame to search near (it uses an uploaded photo instead)")

    source_video = _source_video_for_job(job)
    with job.activity("Scanning nearby frames for a stronger on-camera take"):
        better = find_better_take(
            source_video, variant.frame_path, variant.frame_timestamp, job.result.output_dir / "thumbnails"
        )
    package.frames.append(better)
    variant.frame_path = better.path
    variant.frame_timestamp = better.timestamp
    variant.crop = CropBox()
    variant.focal_x, variant.focal_y = 0.5, 0.5
    _persist_after_variant_change(job, package, variant)
    return variant


def template_previews_for_variant(job: Job, variant_id: str) -> list[dict]:
    """Small real renders of this option in every template it supports, using
    the creator's own picture and headline, so the template gallery shows
    actual results instead of diagrams. Rendered on a copy (the option itself is
    untouched) and cached on disk by everything that affects the result."""
    import hashlib

    from youtube_ready.thumbnail_design import PRESET_LABELS

    assert job.result is not None
    package = _require_variants(job)
    variant = _find_variant(package, variant_id)
    folder = job.result.output_dir / "thumbnails" / "template-previews"
    folder.mkdir(parents=True, exist_ok=True)
    branding = load_branding_profile()
    previews = []
    with job.activity("Rendering template previews with your picture"):
        for preset in available_presets(variant):
            copy = variant.model_copy(deep=True)
            try:
                copy.design = make_design(copy, preset)
            except ValueError:
                continue
            frame_stamp = Path(copy.frame_path).stat().st_mtime_ns if copy.frame_path and Path(copy.frame_path).is_file() else 0
            # Layer ids are random per build and don't affect pixels; keep them out of the key.
            shape = copy.design.model_dump(mode="json")
            for layer in shape["layers"]:
                layer.pop("layer_id", None)
            digest = hashlib.sha256((json.dumps(shape, sort_keys=True) + copy.overlay_text + str(copy.frame_path)
                                     + str(frame_stamp) + branding.model_dump_json()).encode()).hexdigest()[:12]
            output = folder / f"{variant_id}-{preset}-{digest}.jpg"
            small = output.with_name(f"{output.stem}-320.jpg")
            if not small.is_file():
                try:
                    render_variant(copy, output, branding=branding)
                except (OSError, ValueError):
                    continue
            previews.append({"preset": preset, "label": PRESET_LABELS.get(preset, preset),
                             "filename": _thumbnail_relative_path(str(small), job.result.output_dir)})
    return previews


@_serial_studio_edit
def use_library_background(job: Job, variant_id: str, filename: str) -> ThumbnailVariant:
    """Put a library background behind this option (copied into the session so
    it stays self-contained). The presenter becomes/stays a cutout layer on top."""
    from youtube_ready import background_library

    assert job.result is not None
    package = _require_variants(job)
    variant = _find_variant(package, variant_id)
    copied = background_library.copy_into_session(filename, job.result.output_dir / "thumbnails")
    design = (variant.design or make_design(variant, "natural")).model_copy(deep=True)
    design.background_mode = "library"
    design.background_library = copied.name
    return update_thumbnail_variant(job, variant_id, {"design": design.model_dump()})


def save_scene_to_library(job: Job, variant_id: str) -> dict:
    """Add this option's current picture (as framed) to the background library."""
    from PIL import Image, ImageOps

    from youtube_ready import background_library
    from youtube_ready.render import _pixel_box

    assert job.result is not None
    variant = _find_variant(_require_variants(job), variant_id)
    if not variant.frame_path or not Path(variant.frame_path).is_file():
        raise ValueError("This option has no picture to save.")
    with Image.open(variant.frame_path) as source:
        image = ImageOps.exif_transpose(source).convert("RGB")
        crop = variant.crop
        if crop.width < 1 or crop.height < 1:
            image = image.crop(_pixel_box(image.size, crop))
        title = (job.result.metadata.titles[0].title if job.result.metadata.titles else "") or "scene"
        return background_library.save_background(image, f"{title[:24]} {variant.frame_timestamp or 0:.0f}s")


# Scanned nearby frames, kept in memory until the creator picks one, so the
# main frame picker isn't flooded with every burst frame.
_NEARBY_FRAMES: dict[tuple[str, str], list] = {}


def scan_nearby_for_variant(job: Job, variant_id: str) -> list[dict]:
    """Frames from 2s before to 2s after the current frame, scored, for the
    creator to choose from. Read-only: nothing changes until one is used."""
    from youtube_ready.thumbnails import nearby_frame_score, scan_nearby_frames

    assert job.result is not None
    package = _require_variants(job)
    variant = _find_variant(package, variant_id)
    if not variant.frame_path or variant.frame_timestamp is None:
        raise ValueError("this option uses an uploaded photo, so there are no video frames around it to scan")
    output_dir = job.result.output_dir
    with job.activity("Scanning 2 seconds either side of this frame"):
        frames = scan_nearby_frames(_source_video_for_job(job), variant.frame_timestamp, output_dir / "thumbnails")
    _NEARBY_FRAMES[(job.id, variant_id)] = frames
    sharpest = max((frame.sharpness for frame in frames), default=0)
    best_face = max((frame.face_take_score for frame in frames), default=0)
    scores = [nearby_frame_score(frame, sharpest, best_face) for frame in frames]
    best = max(range(len(frames)), key=scores.__getitem__)
    return [{
        "timestamp": frame.timestamp,
        "offset": round(frame.timestamp - variant.frame_timestamp, 2),
        "filename": _thumbnail_relative_path(frame.path, output_dir),
        "preview_filename": _thumbnail_relative_path(frame.preview_path, output_dir),
        "has_face": frame.has_face, "eyes_visible": frame.eyes_visible, "has_smile": frame.has_smile,
        "score": score, "best": index == best,
    } for index, (frame, score) in enumerate(zip(frames, scores))]


@_serial_studio_edit
def use_nearby_frame(job: Job, variant_id: str, filename: str) -> ThumbnailVariant:
    """Switch this option to one of its scanned nearby frames."""
    assert job.result is not None
    package = _require_variants(job)
    output_dir = job.result.output_dir
    frame = next((item for item in _NEARBY_FRAMES.get((job.id, variant_id), [])
                  if _thumbnail_relative_path(item.path, output_dir) == filename), None)
    if frame is None:
        raise KeyError("scan this frame's neighbourhood again; that frame is no longer available")
    if not any(existing.path == frame.path for existing in package.frames):
        package.frames.append(frame)
    return update_thumbnail_variant(job, variant_id, {"frame_filename": filename})  # the studio lock is re-entrant


_IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp", ".tif", ".tiff"}


def _image_suffix(filename: str | None) -> str:
    """Stored uploads keep only an image extension, so a renamed file can never
    be served back as HTML/JS from the thumbnails route."""
    suffix = Path(filename or "").suffix.lower()
    return suffix if suffix in _IMAGE_SUFFIXES else ".jpg"


def _write_thumbnail_upload(upload, dest: Path) -> None:
    from PIL import Image

    try:
        with Image.open(upload.file) as image:
            image.verify()
        upload.file.seek(0)
    except Exception as exc:
        raise ValueError("Choose a readable photograph or PNG image.") from exc
    with dest.open("wb") as handle:
        shutil.copyfileobj(upload.file, handle)


@_serial_studio_edit
def upload_thumbnail_frame(job: Job, variant_id: str, upload) -> ThumbnailVariant:
    """Let a creator use a dedicated thumbnail photograph instead of an extracted frame."""
    assert job.result is not None
    package = _require_variants(job)
    variant = _find_variant(package, variant_id)

    uploads_dir = job.result.output_dir / "thumbnails" / "uploads"
    uploads_dir.mkdir(parents=True, exist_ok=True)
    suffix = _image_suffix(upload.filename)
    dest = uploads_dir / f"{variant_id}{suffix}"
    if dest.exists():
        dest = uploads_dir / f"{variant_id}-{uuid.uuid4().hex[:8]}{suffix}"
    _write_thumbnail_upload(upload, dest)
    _remember_variant(variant, "Before replacing photo")

    if variant.frame_timestamp is not None:
        variant.replaced_frame_path = variant.frame_path
        variant.replaced_frame_timestamp = variant.frame_timestamp
    variant.frame_path = str(dest)
    variant.frame_timestamp = None
    variant.crop = CropBox()
    variant.focal_x, variant.focal_y = 0.5, 0.5
    with job.activity("Classifying the uploaded image"):
        asset = classify_thumbnail_asset(
            dest,
            upload.filename,
            model=job.result.metadata.model,
            backend=job.result.metadata.backend or "ollama",
        )
    package.uploaded_assets = [existing for existing in package.uploaded_assets if existing.path != str(dest)]
    package.uploaded_assets.append(asset)
    variant.source_assets = {
        "frame": variant.frame_path,
        "uploaded_assets": [item.model_dump() for item in package.uploaded_assets],
    }

    _persist_after_variant_change(job, package, variant)
    return variant


@_serial_studio_edit
def upload_thumbnail_asset(job: Job, variant_id: str, upload) -> ThumbnailVariant:
    """Add a supporting image for the assistant to classify and optionally composite."""
    assert job.result is not None
    package = _require_variants(job)
    variant = _find_variant(package, variant_id)

    assets_dir = job.result.output_dir / "thumbnails" / "assets"
    assets_dir.mkdir(parents=True, exist_ok=True)
    suffix = _image_suffix(upload.filename)
    dest = assets_dir / f"{variant_id}-{uuid.uuid4().hex[:8]}{suffix}"
    _write_thumbnail_upload(upload, dest)

    with job.activity("Classifying the uploaded image"):
        asset = classify_thumbnail_asset(
            dest,
            upload.filename,
            model=job.result.metadata.model,
            backend=job.result.metadata.backend or "ollama",
        )
    package.uploaded_assets.append(asset)
    _persist_after_variant_change(job, package, variant)
    return variant


@_serial_studio_edit
def add_thumbnail_element(job: Job, variant_id: str, kind: str, color: str | None = None) -> ThumbnailVariant:
    """Draw a graphic element (arrow/circle/box/underline) and add it as a new
    top layer. Elements are ordinary image layers, so all layer tools apply."""
    from youtube_ready.thumbnail_elements import ELEMENT_BOUNDS, draw_element

    assert job.result is not None
    package = _require_variants(job)
    variant = _find_variant(package, variant_id)
    if variant.design is None:
        variant.design = make_design(variant, "natural")
    if len(variant.design.layers) >= 8:
        raise ValueError("a thumbnail can hold at most 8 image layers; hide or remove one first")
    dest = job.result.output_dir / "thumbnails" / "assets" / f"element-{kind}-{uuid.uuid4().hex[:8]}.png"
    draw_element(kind, color or variant.design.accent or "#ffdb45", dest)
    package.uploaded_assets.append(UploadedThumbnailAsset(
        path=str(dest), role="element", original_filename=f"{kind}.png", reason=f"Added {kind} element"))
    for item in package.variants:
        item.source_assets = {"frame": item.frame_path, "uploaded_assets": [a.model_dump() for a in package.uploaded_assets]}
    x, y, w, h = ELEMENT_BOUNDS[kind]
    variant.design.layers.append(ThumbnailLayer(
        layer_id=f"{kind}-{uuid.uuid4().hex[:6]}", source_key=dest.name, role=kind,
        bounds=ThumbnailRegion(x=x, y=y, width=w, height=h), fit="contain", cutout=False))
    _persist_after_variant_change(job, package, variant)
    return variant


@_serial_studio_edit
def suggest_overlay_ideas_for_variant(job: Job, variant_id: str) -> ThumbnailVariant:
    """Replace a variant's offered overlay alternatives with a fresh set. Only the
    suggestions change — the overlay itself is untouched until the creator picks one."""
    assert job.result is not None
    package = _require_variants(job)
    variant = _find_variant(package, variant_id)
    metadata = job.result.metadata
    label = f"Asking {metadata.model} for new thumbnail text ideas" if metadata.model else "Finding new thumbnail text ideas"
    with job.activity(label):
        variant.overlay_options = suggest_overlay_ideas(
            job.result.transcript,
            variant,
            brief=metadata.packaging_brief,
            model=metadata.model,
            backend=metadata.backend or "ollama",
        )
    _persist_variant_package(job, package)
    return variant


def _restore_extracted_frame(variant: ThumbnailVariant, package: ThumbnailVariantPackage) -> None:
    """Put a variant back on a video frame after its uploaded photo is removed:
    the frame that photo replaced if known, else the package's first candidate."""
    if variant.replaced_frame_path:
        variant.frame_path = variant.replaced_frame_path
        variant.frame_timestamp = variant.replaced_frame_timestamp
    else:
        frame = next((f for f in package.frames if f.timestamp is not None), None)
        variant.frame_path = frame.path if frame else None
        variant.frame_timestamp = frame.timestamp if frame else None
    variant.replaced_frame_path = None
    variant.replaced_frame_timestamp = None
    variant.crop = CropBox()
    variant.focal_x, variant.focal_y = 0.5, 0.5


@_serial_studio_edit
def remove_thumbnail_asset(job: Job, variant_id: str, filename: str) -> ThumbnailVariant:
    """Remove an uploaded image — a variant's own photo (via "Upload image") or a
    supporting/product image — and delete its file. Uploaded assets are shared by
    every variant in the package, so any variant using the image as its photo
    goes back to a video frame, and every already-rendered variant is re-rendered
    so none of them keep showing the removed image."""
    assert job.result is not None
    package = _require_variants(job)
    variant = _find_variant(package, variant_id)
    asset = next((a for a in package.uploaded_assets if Path(a.path).name == filename), None)
    # An uploaded photo is normally also in `uploaded_assets`, but older sessions
    # may only reference it as a variant's frame.
    photo_users = [v for v in package.variants if v.frame_timestamp is None and v.frame_path and Path(v.frame_path).name == filename]
    if asset is None and not photo_users:
        raise KeyError(f"unknown uploaded image {filename!r}")

    removed_path = Path(asset.path) if asset else Path(photo_users[0].frame_path)
    package.uploaded_assets = [a for a in package.uploaded_assets if Path(a.path).name != filename]
    for user in photo_users:
        _restore_extracted_frame(user, package)

    for item in package.variants:
        item.source_assets = {"frame": item.frame_path, "uploaded_assets": [a.model_dump() for a in package.uploaded_assets]}
        if item.design:
            item.design.layers = [layer for layer in item.design.layers if layer.source_key != filename]
            if item.design.reference_key == filename:
                item.design.reference_key = None
            if item.design.preset not in available_presets(item):
                item.design = make_design(item, "natural")

    thumbnails_dir = (job.result.output_dir / "thumbnails").resolve()
    candidate = removed_path if removed_path.is_file() else thumbnails_dir / removed_path.parent.name / filename
    if candidate.resolve().is_relative_to(thumbnails_dir):
        candidate.unlink(missing_ok=True)

    if job.status == "waiting_for_thumbnail_assets":
        _refresh_and_persist_without_render(job, package)
    else:
        for rendered in [v for v in package.variants if v.rendered_path]:
            _rerender(job, rendered)
        _persist_variant_package(job, package)
    return variant


def _run_job(job: Job, video_path: Path, options: dict) -> None:
    job.status = "running"
    thumbnail_review = bool(options.pop("thumbnail_review", False))

    def progress(message: str) -> None:
        job.emit({"type": "progress", "message": message})

    backend = options.get("metadata_backend")
    model = options.get("metadata_model")
    if backend and model:
        status = ensure_ai_runtime(str(backend), str(model), start=True)
        job.ai_runtime_status = status.as_dict()
        job.emit({"type": "ai_status", "runtime": status.as_dict()})

    def thumbnail_plan_ready(partial: PipelineResult) -> None:
        job.result = partial
        job.status = "waiting_for_thumbnail_assets"
        job._thumbnail_plan_mode = "pipeline"
        info = job.as_dict()
        job.emit(
            {
                "type": "thumbnail_plan",
                "output_dir": str(partial.output_dir),
                "files": info["files"],
                "thumbnails": info["thumbnails"],
                "thumbnail_variants": info["thumbnail_variants"],
                "ai_runtime": info["ai_runtime"],
            }
        )
        job._thumbnail_continue.wait()
        job.status = "running"

    try:
        result = run_pipeline(
            video_path,
            on_progress=progress,
            on_thumbnail_plan=thumbnail_plan_ready if thumbnail_review and options.get("thumbnails") else None,
            **options,
        )
    except Exception as exc:  # noqa: BLE001 - surface any failure to the client
        job.status = "error"
        job.error = str(exc)
        job.emit({"type": "error", "message": str(exc)})
        video_path.unlink(missing_ok=True)
    else:
        # Keep the source video alongside the outputs so the web UI can offer a
        # live preview; it is not deleted on success (only on failure, above).
        preview_path = result.output_dir / f"source{video_path.suffix}"
        video_path.replace(preview_path)
        job.video_path = preview_path
        job.result = result
        job.status = "done"
        info = job.as_dict()
        job.emit(
            {
                "type": "done",
                "output_dir": str(result.output_dir),
                "files": info["files"],
                "thumbnails": info["thumbnails"],
                "thumbnail_variants": info["thumbnail_variants"],
                "ai_runtime": info["ai_runtime"],
            }
        )


@_serial_studio_edit
def continue_thumbnail_render(job: Job) -> None:
    if job.status != "waiting_for_thumbnail_assets":
        raise ValueError("this job is not waiting for thumbnail assets")
    if job._thumbnail_plan_mode == "manual":
        with job.activity("Rendering thumbnails"):
            _render_thumbnail_package(job)
        job.status = "done"
        job._thumbnail_plan_mode = None
        return
    job._thumbnail_continue.set()


def submit_job(
    upload,
    *,
    output_root: str,
    quality: str,
    language: str | None,
    translate: bool,
    metadata_model: str | None,
    metadata_backend: str,
    context: str | None,
    thumbnails: bool = False,
    thumbnail_review: bool = False,
    thumbnail_style_intent: str = "balanced",
) -> Job:
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    job = JOBS.create()
    suffix = Path(upload.filename or "video").suffix or ".mp4"
    video_path = UPLOAD_DIR / f"{job.id}{suffix}"
    with video_path.open("wb") as handle:
        shutil.copyfileobj(upload.file, handle)

    options = dict(
        output_root=output_root,
        quality=quality,
        language=language,
        translate=translate,
        metadata_model=metadata_model,
        metadata_backend=metadata_backend,
        context=context,
        thumbnails=thumbnails,
        thumbnail_review=thumbnail_review,
        thumbnail_style_intent=thumbnail_style_intent,
    )
    _EXECUTOR.submit(_run_job, job, video_path, options)
    return job


# Composition operations deliberately use the same persistence/rendering tail as
# existing studio edits, so reopening and source preservation work identically.
def _remember_variant(variant: ThumbnailVariant, label: str) -> None:
    snapshot = variant.model_dump(exclude={"history", "rendered_path", "recheck", "design_checks"})
    variant.history = (variant.history + [{"label": label, "snapshot": snapshot}])[-20:]


@_serial_studio_edit
def create_thumbnail_concepts(job: Job, variant_id: str, *, keep_planned_lead: bool = False) -> ThumbnailVariantPackage:
    """Compare visual hypotheses with a fixed title, using only available assets."""
    assert job.result is not None
    package = _require_variants(job)
    seed = _find_variant(package, variant_id).model_copy(deep=True)
    choices = available_presets(seed)
    inspected = {}
    if keep_planned_lead:
        for option in package.variants:
            if (option.visual_layout in {"feature_closeup", "in_use"} and option.frame_path
                and option.visual_layout_frame == option.frame_path and Path(option.frame_path).is_file()):
                inspected.setdefault(option.visual_layout, option.model_copy(deep=True))
        choices = set(choices) | inspected.keys()
    planned = seed.design.preset if keep_planned_lead and seed.design else None
    preference = [planned, "feature_closeup", "in_use", "product_detail", "test_result",
                  "comparison", "evidence", "presenter_product", "product_hero",
                  "cutout_blur", "natural", "editorial", "focus"]
    chosen = list(dict.fromkeys(preset for preset in preference if preset in choices))[:3]
    from youtube_ready.thumbnails import _safe_overlay

    title = seed.title
    same_title_copy = [v.overlay_text for v in package.variants if v.title == title and v.overlay_text.strip()]
    overlay = next((text.strip() for text in [seed.overlay_text, *same_title_copy, *seed.overlay_options] if text.strip()), "")
    overlay = overlay or _safe_overlay(title)
    # Each picture gets its own headline from the plan's alternatives, so the
    # three options read as three ideas rather than one headline three times.
    def _key(text: str) -> str:
        return " ".join("".join(ch if ch.isalnum() else " " for ch in text.lower()).split())
    pool: list[str] = []
    for text in [overlay, *seed.overlay_options,
                 *(t for v in package.variants for t in [v.overlay_text, *v.overlay_options])]:
        if text.strip() and _key(text) not in {_key(t) for t in pool}:
            pool.append(text.strip())
    concept_frames = _choose_concept_frames(job, package, seed, keep_planned_lead=keep_planned_lead)
    replacement = []
    for index, preset in enumerate(chosen):
        slot = package.variants[index] if index < len(package.variants) else seed.model_copy(deep=True)
        _remember_variant(slot, "Before visual concept set")
        headline = pool[index] if index < len(pool) else overlay
        slot.title, slot.overlay_text = title, "" if preset == "natural" else headline
        slot.overlay_options = [text for text in pool if text != headline][:3]
        frame = concept_frames[index] if index < len(concept_frames) else None
        slot.frame_path, slot.frame_timestamp = (frame.path, frame.timestamp) if frame else (seed.frame_path, seed.frame_timestamp)
        slot.crop = CropBox()
        slot.focal_x, slot.focal_y = seed.focal_x, seed.focal_y
        slot.source_assets = seed.source_assets.copy()
        plan_source = seed.model_copy(update={"frame_path": slot.frame_path})
        if preset not in available_presets(plan_source):
            # A vision-backed template belongs to the frame that was inspected.
            confirmed = inspected.get(preset, seed)
            slot.frame_path, slot.frame_timestamp = confirmed.frame_path, confirmed.frame_timestamp
            plan_source = seed.model_copy(update={"frame_path": confirmed.frame_path,
                "visual_layout": confirmed.visual_layout, "visual_layout_frame": confirmed.visual_layout_frame})
        design = make_design(plan_source, preset)
        slot.visual_layout = plan_source.visual_layout if slot.frame_path == plan_source.visual_layout_frame else ""
        slot.visual_layout_frame = plan_source.visual_layout_frame if slot.visual_layout else None
        slot.design = design
        slot.visual_verified = index == 0 and keep_planned_lead and seed.visual_verified and slot.frame_path == seed.frame_path
        slot.rendered_path = None
        slot.visual_rationale = design.hypothesis
        slot.recheck = None
        if index >= len(package.variants):
            slot.variant_id = uuid.uuid4().hex[:10]
            slot.strategy = ("search", "browse", "outcome")[index]
        replacement.append(slot)
    package.variants = replacement
    package.experiment_mode = "thumbnail_only"
    job.status = "waiting_for_thumbnail_assets"
    job._thumbnail_plan_mode = "manual"
    _persist_variant_package(job, package)
    return package


@_serial_studio_edit
def refine_thumbnail_design(job: Job, variant_id: str, action: str, layer_id: str | None = None) -> ThumbnailVariant:
    package = _require_variants(job)
    variant = _find_variant(package, variant_id)
    design = variant.design.model_copy(deep=True) if variant.design else make_design(variant, "natural")
    if action == "cut_out_main_photo":
        action = "cut_out_subject_layer"  # one way to cut out the subject
    if action == "cut_out_subject_layer":
        # Like "duplicate layer + mask" in a photo editor: the background photo
        # stays exactly as it is and the subject becomes its own top layer.
        from youtube_ready.thumbnail_design import subject_layer

        if not variant.frame_path:
            raise ValueError("Choose a photo before cutting out its subject.")
        if any(layer.visible and layer.cutout and layer.layer_id.startswith("subject-") for layer in design.layers):
            return variant  # already its own layer: never stack a duplicate subject
        if len(design.layers) >= 8:
            raise ValueError("A thumbnail can hold at most 8 image layers; hide or remove one first.")
        if design.background_mode == "solid":
            design.background_mode = "photo"
        design.layers = [layer for layer in design.layers if layer.layer_id != "main-photo"]
        design.layers.append(subject_layer(variant, shadow=True))
        return update_thumbnail_variant(job, variant_id, {"design": design.model_dump()})
    if action == "duplicate_as_cutout":
        import uuid as _uuid

        layer = next((item for item in design.layers if item.layer_id == layer_id), None)
        if layer is None:
            raise ValueError("Choose a layer to cut out.")
        if len(design.layers) >= 8:
            raise ValueError("A thumbnail can hold at most 8 image layers; hide or remove one first.")
        copy = layer.model_copy(deep=True, update={"layer_id": f"{layer.layer_id.split('-copy')[0]}-copy-{_uuid.uuid4().hex[:4]}",
                                                   "cutout": True, "backdrop_bounds": None})
        design.layers.insert(design.layers.index(layer) + 1, copy)
        return update_thumbnail_variant(job, variant_id, {"design": design.model_dump()})
    if action in {"edit_main_photo", "cut_out_main_photo"}:
        from PIL import Image, ImageOps
        from youtube_ready.models import ThumbnailLayer, ThumbnailRegion

        if design.layers:
            raise ValueError("This layout already has editable image layers.")
        output = job.result.output_dir / "thumbnails" / f"variant-{variant.strategy}.jpg"
        source = resolve_frame_path(variant.frame_path, output)
        if not source or not source.is_file():
            raise ValueError("Choose a photo before editing its layer.")
        crop = variant.crop
        if crop.width == 1 and crop.height == 1:
            with Image.open(source) as image:
                crop = compute_crop_box(ImageOps.exif_transpose(image).size, variant.focal_x, variant.focal_y,
                                        .76 if design.preset == "focus" else 1)
        cutout = action == "cut_out_main_photo" or design.cutout_frame or design.background_mode == "blur"
        if action == "cut_out_main_photo" and design.background_mode == "photo":
            design.background_mode = "blur"
        design.layers.append(ThumbnailLayer(
            layer_id="main-photo", source_key="frame", role="scene", fit="cover",
            source_crop=ThumbnailRegion.model_validate(crop.model_dump()),
            cutout=cutout,
        ))
        design.cutout_frame = False
        if not cutout:
            design.layers[0].adjustments = design.background_adjustments.model_copy()
        return update_thumbnail_variant(job, variant_id, {"design": design.model_dump()})
    allowed = {"larger", "smaller", "left", "right", "up", "down", "cutout", "photo", "outline", "hide", "show", "front", "back", "cover", "contain",
               "text_left", "text_right", "text_top", "text_bottom", "text_larger", "text_smaller", "background_blur", "background_photo", "background_solid"}
    if action not in allowed:
        raise ValueError("Choose a supported refinement.")
    if action.startswith("text_"):
        from youtube_ready.thumbnail_design import region
        if action == "text_larger":
            design.text_scale = min(1.5, design.text_scale + .1)
        elif action == "text_smaller":
            design.text_scale = max(.6, design.text_scale - .1)
        else:
            design.auto_text_placement = False
            design.text_bounds = {"text_left": region(.045, .1, .34, .65), "text_right": region(.62, .1, .34, .65),
                                  "text_top": region(.05, .05, .85, .23), "text_bottom": region(.05, .62, .65, .23)}[action]
    elif action.startswith("background_"):
        design.background_mode = action.removeprefix("background_")
    else:
        layer = next((item for item in design.layers if item.layer_id == layer_id), None)
        if layer is None:
            raise ValueError("Choose a layer to refine.")
        if layer.cutout and layer.backdrop_bounds is None and action in {"larger", "smaller", "left", "right", "up", "down"}:
            layer.backdrop_bounds = layer.bounds.model_copy()
        if action in {"larger", "smaller"}:
            factor = 1.1 if action == "larger" else 1 / 1.1
            b = layer.bounds
            w, h = min(1, b.width * factor), min(1, b.height * factor)
            layer.bounds = type(b)(x=max(0, min(1 - w, b.x + (b.width - w) / 2)),
                                   y=max(0, min(1 - h, b.y + (b.height - h) / 2)), width=w, height=h)
        elif action in {"left", "right", "up", "down"}:
            b = layer.bounds
            dx, dy = {"left": (-.03, 0), "right": (.03, 0), "up": (0, -.03), "down": (0, .03)}[action]
            layer.bounds = type(b)(x=max(0, min(1 - b.width, b.x + dx)), y=max(0, min(1 - b.height, b.y + dy)),
                                   width=b.width, height=b.height)
        elif action in {"cutout", "photo"}:
            layer.cutout = action == "cutout"
        elif action == "outline":
            layer.outline = not layer.outline
        elif action in {"front", "back"}:
            design.layers.remove(layer)
            design.layers.insert(len(design.layers) if action == "front" else 0, layer)
        elif action in {"cover", "contain"}:
            layer.fit = action
        else:
            layer.visible = action == "show"
    return update_thumbnail_variant(job, variant_id, {"design": design.model_dump()})


@_serial_studio_edit
def restore_thumbnail_version(job: Job, variant_id: str, index: int) -> ThumbnailVariant:
    package = _require_variants(job)
    variant = _find_variant(package, variant_id)
    if index < 0 or index >= len(variant.history):
        raise ValueError("This saved version is unavailable.")
    restored = ThumbnailVariant.model_validate(variant.history[index]["snapshot"])
    restored.source_assets = {"frame": restored.frame_path, "uploaded_assets": [a.model_dump() for a in package.uploaded_assets]}
    validate_design_sources(restored)
    if restored.frame_path and not Path(restored.frame_path).is_file():
        raise ValueError("This version's source photograph is unavailable.")
    _remember_variant(variant, "Before restoring a version")
    history = variant.history
    for name in ThumbnailVariant.model_fields:
        if name not in {"variant_id", "strategy", "history", "rendered_path"}:
            setattr(variant, name, getattr(restored, name))
    variant.history = history
    if package.experiment_mode == "thumbnail_only" and any(v.title != variant.title for v in package.variants):
        package.experiment_mode = "paired"
    _persist_after_variant_change(job, package, variant)
    return variant


@_serial_studio_edit
def upload_thumbnail_reference(job: Job, variant_id: str, upload) -> ThumbnailVariant:
    from PIL import Image, ImageOps

    assert job.result is not None
    package = _require_variants(job)
    variant = _find_variant(package, variant_id)
    dest = job.result.output_dir / "thumbnails" / "references" / f"reference-{uuid.uuid4().hex[:10]}.png"
    dest.parent.mkdir(parents=True, exist_ok=True)
    try:
        with Image.open(upload.file) as image:
            image = ImageOps.exif_transpose(image).convert("RGB")
            image.thumbnail((1920, 1080))
            image.save(dest)
    except Exception as exc:
        raise ValueError("Choose a readable PNG or JPEG reference image.") from exc
    _remember_variant(variant, "Before reference colours")
    package.uploaded_assets.append(UploadedThumbnailAsset(path=str(dest), role="reference", original_filename=upload.filename or "Reference"))
    from youtube_ready.thumbnail_assets import inspect_reference_style
    from youtube_ready.thumbnail_design import region

    with job.activity("Reading reference colours, layout and typography locally"):
        style = inspect_reference_style(dest, job.result.metadata.model, job.result.metadata.backend or "ollama")
    preset = style.get("preset")
    if preset not in available_presets(variant):
        preset = variant.design.preset if variant.design and variant.design.preset in available_presets(variant) else "natural"
    variant.design = make_design(variant, preset, reference=dest)
    variant.design.reference_style = style
    from youtube_ready.thumbnail_design import apply_reference_style
    apply_reference_style(variant.design, style)
    _persist_after_variant_change(job, package, variant)
    return variant


@_serial_studio_edit
def set_thumbnail_asset_role(job: Job, variant_id: str, filename: str, role: str) -> ThumbnailVariant:
    package = _require_variants(job)
    variant = _find_variant(package, variant_id)
    if role not in {"person", "product", "detail", "demo", "result", "screenshot", "chart", "logo", "other"}:
        raise ValueError("Choose a supported asset role.")
    asset = next((a for a in package.uploaded_assets if Path(a.path).name == filename and a.role != "reference"), None)
    if asset is None:
        raise ValueError("Unknown session image.")
    asset.role = role
    _persist_after_variant_change(job, package, variant)
    return variant


def thumbnail_test_manifest(package: ThumbnailVariantPackage) -> dict:
    fixed = len({v.title for v in package.variants}) == 1
    return {"version": 1, "mode": "thumbnail_only" if fixed else "paired",
            "instructions": "Upload these options in YouTube Studio A/B Testing. Record watch-time results, including inconclusive outcomes. This file contains design hypotheses, not performance predictions.",
            "options": [{"variant_id": v.variant_id, "file": f"variant-{v.strategy}.jpg", "title": v.title,
                         "concept": v.design.concept if v.design else v.strategy,
                         "hypothesis": v.design.hypothesis if v.design else v.visual_rationale,
                         "checks": v.design_checks} for v in package.variants if v.rendered_path],
            "results": package.experiment_results}


def thumbnail_contact_sheet(package: ThumbnailVariantPackage) -> bytes:
    import io
    from PIL import Image, ImageDraw
    from youtube_ready.render import _load_font

    sheet = Image.new("RGB", (960, 290 * max(1, (len(package.variants) + 1) // 2)), "#151923")
    draw = ImageDraw.Draw(sheet)
    font = _load_font(18)
    for index, variant in enumerate(package.variants):
        x, y = (index % 2) * 480 + 12, (index // 2) * 290 + 12
        if variant.rendered_path and Path(variant.rendered_path).is_file():
            with Image.open(variant.rendered_path) as image:
                sheet.paste(image.convert("RGB").resize((456, 256)), (x, y))
        label = variant.design.concept if variant.design else variant.strategy
        draw.text((x, y + 258), label, font=font, fill="white")
    buffer = io.BytesIO()
    sheet.save(buffer, "JPEG", quality=92)
    return buffer.getvalue()


@_serial_studio_edit
def record_thumbnail_test(job: Job, payload: dict) -> ThumbnailVariantPackage:
    package = _require_variants(job)
    result = str(payload.get("result", ""))
    if result not in {"winner", "performed_same", "inconclusive"}:
        raise ValueError("Choose winner, performed same, or inconclusive.")
    winner = payload.get("variant_id")
    if result == "winner":
        _find_variant(package, winner)
    package.experiment_results.append({"result": result, "variant_id": winner if result == "winner" else None,
                                       "notes": str(payload.get("notes", ""))[:2000], "recorded_at": time.time(),
                                       "options": thumbnail_test_manifest(package)["options"]})
    _persist_variant_package(job, package)
    return package


def _relocate_thumbnail_paths(package: ThumbnailVariantPackage, session_dir: Path) -> None:
    """Prefer assets inside the reopened pack if the output folder was moved."""
    def local_path(value):
        if not value:
            return value
        path = Path(value)
        parts = path.parts
        if "thumbnails" in parts:
            index = len(parts) - 1 - list(reversed(parts)).index("thumbnails")
            candidate = session_dir / "thumbnails" / Path(*parts[index + 1:])
        else:
            candidate = session_dir / "thumbnails" / path.name
        return str(candidate) if candidate.is_file() else value

    for frame in package.frames:
        frame.path, frame.preview_path = local_path(frame.path), local_path(frame.preview_path)
    for asset in package.uploaded_assets:
        asset.path = local_path(asset.path)
    for variant in package.variants:
        for field in ("frame_path", "rendered_path", "replaced_frame_path", "visual_layout_frame"):
            setattr(variant, field, local_path(getattr(variant, field)))
        for entry in variant.history:
            for field in ("frame_path", "replaced_frame_path"):
                if field in entry.get("snapshot", {}):
                    entry["snapshot"][field] = local_path(entry["snapshot"][field])


def _choose_concept_frames(job: Job, package: ThumbnailVariantPackage, seed: ThumbnailVariant, *, keep_planned_lead=False):
    """Keep relevant alternatives; do not turn a three-picture test into one shot."""
    import re
    from youtube_ready.thumbnails import _BLUR_SHARPNESS_MIN, _context_near_timestamp, _flag_duplicates, _frame_rank, _score_frames

    if seed.frame_timestamp is None or not package.frames:
        return []  # Respect a creator's dedicated uploaded photograph.
    frames = _score_frames([frame for frame in package.frames if frame.path and Path(frame.path).is_file()])
    if not frames:
        return []
    # Treat a specification such as "5.8 GHz" as one fact, not three separate
    # keyword matches that drown out useful presenter/product alternatives.
    token_pattern = r"\d+(?:\.\d+)?(?:\s*(?:ghz|mhz|hz|gb|tb|ft|mm))?|[a-z][a-z0-9]+"
    words = set(re.findall(token_pattern, seed.title.lower())) - {
        "the", "a", "an", "to", "of", "and", "in", "is", "it", "my", "this", "how", "i", "for", "with",
    }
    def relevance(frame):
        nearby = set(re.findall(token_pattern, _context_near_timestamp(job.result.transcript, frame.timestamp).lower()))
        return len(words & nearby) / max(len(words), 1)
    sharp = [frame for frame in frames if not frame.sharpness or frame.sharpness >= _BLUR_SHARPNESS_MIN]
    usable_frames = sharp or frames
    best_relevance = max(map(relevance, usable_frames))
    usable = [frame for frame in usable_frames if relevance(frame) >= best_relevance - .2]
    ranked = sorted(usable, key=lambda frame: relevance(frame) * 450 + _frame_rank(frame), reverse=True)
    planned = next((frame for frame in package.frames if frame.path == seed.frame_path), None)
    chosen = [planned] if keep_planned_lead and planned and Path(planned.path).is_file() else []
    # Let the best-scoring shot represent each near-identical group. Seed the
    # comparison with the planned lead when it is already in the set.
    ordered = [*chosen, *(frame for frame in ranked if all(frame.path != lead.path for lead in chosen))]
    unique = _flag_duplicates([frame.model_copy() for frame in ordered])
    for frame in unique:
        if frame.is_duplicate:
            continue
        if any(abs(frame.timestamp - other.timestamp) < 2 for other in chosen):
            continue
        chosen.append(frame)
        if len(chosen) == 3:
            break
    # Reuse a strong shot when there is no suitable alternative. Temporal
    # diversity is a preference, never permission to choose unrelated content.
    while len(chosen) < 3:
        chosen.append(chosen[0] if chosen else ranked[0])
    return chosen


@_serial_studio_edit
def edit_thumbnail_cutout(job: Job, variant_id: str, source_key: str, strokes: list, *, reset=False):
    from youtube_ready.thumbnail_design import source_paths
    from youtube_ready.thumbnail_assets import corrected_subject
    import math
    package = _require_variants(job)
    variant = _find_variant(package, variant_id)
    path = source_paths(variant).get(source_key)
    if path is None or not path.is_file() or variant.design is None:
        raise ValueError("Choose an image from this design.")
    if not isinstance(strokes, list) or len(strokes) > 20000:
        raise ValueError("Too many brush marks; save this pass first.")
    validated = []
    for stroke in strokes:
        try:
            x, y, radius = (float(stroke[k]) for k in ("x", "y", "radius"))
            mode = stroke["mode"]
            if not all(math.isfinite(v) for v in (x, y, radius)) or not (0 <= x <= 1 and 0 <= y <= 1 and .001 <= radius <= .25) or mode not in {"restore", "erase", "smooth"}:
                raise ValueError()
            feather = float(stroke.get("feather", 0))
            if not math.isfinite(feather) or not 0 <= feather <= 1:
                raise ValueError()
            validated.append((x, y, radius, mode, feather, int(stroke.get("stroke_id", len(validated)))))
        except (KeyError, TypeError, ValueError):
            raise ValueError("Invalid brush mark.") from None
    cache = job.result.output_dir / "thumbnails" / "cutouts"
    image, _ = corrected_subject(path, cache, None if reset else variant.design.cutout_masks.get(path.name))
    from youtube_ready.thumbnail_assets import cutout_outline_mask, paint_cutout_mask

    mask = image.getchannel("A")
    previous = None if reset else variant.design.cutout_masks.get(path.name)
    outline = cutout_outline_mask(cache, previous)
    if outline is not None or any(stamp[3] == "smooth" for stamp in validated):
        outline = mask.copy() if outline is None else outline.resize(mask.size)
        paint_cutout_mask(outline, [stamp for stamp in validated if stamp[3] != "smooth"])
    paint_cutout_mask(mask, validated)
    cache.mkdir(parents=True, exist_ok=True)
    name = f"edited-{uuid.uuid4().hex}.png"
    mask.save(cache / name)
    if outline is not None:
        outline.save(cache / (Path(name).stem + "-outline.png"))
    _remember_variant(variant, "Before cutout correction")
    variant.design.cutout_masks[path.name] = name
    _persist_after_variant_change(job, package, variant)
    return variant
