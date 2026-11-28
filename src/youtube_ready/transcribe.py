from __future__ import annotations

from pathlib import Path
from typing import Callable, NamedTuple

from youtube_ready.models import Transcript, TranscriptSegment, Word

try:
    from faster_whisper import WhisperModel
except ModuleNotFoundError:
    WhisperModel = None  # type: ignore[assignment]


class QualityPreset(NamedTuple):
    model: str
    beam_size: int


QUALITY_PRESETS = {
    "fast": QualityPreset("tiny", 1),
    "balanced": QualityPreset("small", 5),
    "accurate": QualityPreset("medium", 5),
}

# With a GPU (CUDA or Apple Silicon via MLX), "accurate" uses large-v3-turbo:
# more accurate than medium and still quick. On CPU it would be too slow.
ACCELERATED_ACCURATE_MODEL = "large-v3-turbo"

MLX_WHISPER_REPOS = {
    "tiny": "mlx-community/whisper-tiny-mlx",
    "small": "mlx-community/whisper-small-mlx",
    "medium": "mlx-community/whisper-medium-mlx",
    "large-v3-turbo": "mlx-community/whisper-large-v3-turbo",
}


def _cuda_available() -> bool:
    try:
        import ctranslate2

        return ctranslate2.get_cuda_device_count() > 0
    except Exception:  # noqa: BLE001
        return False


def _mlx_whisper_available() -> bool:
    import platform
    import sys
    from importlib.util import find_spec

    return sys.platform == "darwin" and platform.machine() == "arm64" and find_spec("mlx_whisper") is not None


def select_engine(quality: str, model_name: str | None = None) -> tuple[str, str, str, str]:
    """Return (engine, model, device, compute_type) for this machine.

    engine is "mlx" (Apple Silicon GPU via mlx-whisper) or "faster-whisper"
    (CUDA float16 when an NVIDIA GPU is present, else CPU int8). An explicit
    model_name always uses faster-whisper, since it may be a local CT2 path.
    """
    preset = QUALITY_PRESETS[quality]
    if model_name:
        device, compute = ("cuda", "float16") if _cuda_available() else ("cpu", "int8")
        return "faster-whisper", model_name, device, compute
    if _mlx_whisper_available():
        model = ACCELERATED_ACCURATE_MODEL if quality == "accurate" else preset.model
        return "mlx", model, "metal", "float16"
    if _cuda_available():
        model = ACCELERATED_ACCURATE_MODEL if quality == "accurate" else preset.model
        return "faster-whisper", model, "cuda", "float16"
    return "faster-whisper", preset.model, "cpu", "int8"


def _speech_clips(audio) -> list[float] | None:
    """Speech ranges as [start, end, start, end, ...] seconds; None if VAD is unavailable."""
    try:
        from faster_whisper.vad import VadOptions, get_speech_timestamps

        spans = get_speech_timestamps(audio, VadOptions(min_silence_duration_ms=500, speech_pad_ms=400))
    except Exception:  # noqa: BLE001 - fall back to transcribing everything
        return None
    clips: list[float] = []
    for span in spans:
        clips += [span["start"] / 16000, span["end"] / 16000]
    return clips


def looks_hallucinated(segment: dict) -> bool:
    """Whisper's tell-tale failure modes: one token repeated, or near-certain non-speech."""
    words = str(segment.get("text", "")).lower().replace(",", " ").split()
    if len(words) >= 6 and len(set(words)) / len(words) < 0.25:
        return True
    if (segment.get("compression_ratio") or 0) > 2.4:
        return True
    return (segment.get("no_speech_prob") or 0) > 0.6 and (segment.get("avg_logprob") or 0) < -1.0


def _transcribe_mlx(video_path: Path, model: str, *, beam_size: int, language: str | None, translate: bool) -> Transcript:
    import mlx_whisper
    from faster_whisper import decode_audio

    # Decode with PyAV (bundled with faster-whisper) rather than letting
    # mlx-whisper shell out to an `ffmpeg` that may not be on PATH.
    audio = decode_audio(str(video_path), sampling_rate=16000)
    # Only transcribe where someone is talking. Without this, Whisper invents
    # text over music and silence ("Oh, oh, oh…" through a guitar solo).
    # faster-whisper's own Silero VAD gives the same behaviour as the CPU path.
    clips = _speech_clips(audio)
    if clips == []:
        return Transcript(language=language, duration=len(audio) / 16000, segments=[])
    result = mlx_whisper.transcribe(
        audio,
        path_or_hf_repo=MLX_WHISPER_REPOS.get(model, model),
        word_timestamps=True,
        language=language,
        task="translate" if translate else "transcribe",
        condition_on_previous_text=False,
        hallucination_silence_threshold=2.0,
        clip_timestamps=clips if clips is not None else "0",
        verbose=None,
    )
    segments: list[TranscriptSegment] = []
    for item in result.get("segments", []):
        text = str(item.get("text", "")).strip()
        if not text or looks_hallucinated(item):
            continue
        words = [
            Word(start=float(w["start"]), end=float(w["end"]), text=w["word"])
            for w in item.get("words") or []
            if w.get("start") is not None and w.get("end") is not None and w["end"] > w["start"]
        ]
        segments.append(TranscriptSegment(start=float(item["start"]), end=float(item["end"]), text=text, words=words))
    duration = max(len(audio) / 16000, max((seg.end for seg in segments), default=0.0))
    return Transcript(language=result.get("language") or language, duration=duration, segments=segments)


def transcribe_video(
    video_path: str | Path,
    *,
    quality: str = "balanced",
    model_name: str | None = None,
    language: str | None = None,
    translate: bool = False,
    on_progress: Callable[[str], None] | None = None,
) -> Transcript:
    if quality not in QUALITY_PRESETS:
        raise ValueError(f"unknown quality {quality!r}; choose from: {', '.join(QUALITY_PRESETS)}")
    if WhisperModel is None:
        raise RuntimeError("faster-whisper is not installed; run `pip install -e .`")

    progress = on_progress or (lambda _message: None)
    preset = QUALITY_PRESETS[quality]
    engine, selected_model, device, compute_type = select_engine(quality, model_name)
    if engine == "mlx":
        progress(f"Transcribing on the Apple Silicon GPU with Whisper {selected_model} (MLX)")
        try:
            return _transcribe_mlx(
                Path(video_path), selected_model, beam_size=preset.beam_size, language=language, translate=translate
            )
        except Exception as exc:  # noqa: BLE001 - fall back to the CPU engine rather than fail the run
            progress(f"MLX Whisper failed ({exc}); falling back to faster-whisper on the CPU")
            selected_model, device, compute_type = preset.model, "cpu", "int8"
    progress(f"Loading local Whisper model: {selected_model} ({device})")
    try:
        return _transcribe_faster_whisper(
            video_path, selected_model, device, compute_type, preset.beam_size, language, translate, progress
        )
    except _MediaError:
        raise
    except Exception as exc:  # noqa: BLE001 - e.g. CUDA present but cuDNN/cuBLAS missing
        if device == "cpu":
            raise
        progress(f"GPU Whisper unavailable ({exc}); using the CPU instead")
        return _transcribe_faster_whisper(
            video_path, model_name or preset.model, "cpu", "int8", preset.beam_size, language, translate, progress
        )


class _MediaError(RuntimeError):
    pass


def _transcribe_faster_whisper(
    video_path: str | Path,
    selected_model: str,
    device: str,
    compute_type: str,
    beam_size: int,
    language: str | None,
    translate: bool,
    progress: Callable[[str], None],
) -> Transcript:
    model = WhisperModel(selected_model, device=device, compute_type=compute_type)
    progress("Transcribing the complete video locally")
    try:
        segment_stream, info = model.transcribe(
            str(video_path),
            beam_size=beam_size,
            word_timestamps=True,
            vad_filter=True,
            language=language,
            task="translate" if translate else "transcribe",
        )
    except Exception as exc:  # noqa: BLE001 - surface a clear, actionable message instead of a raw decoder errno
        raise _MediaError(
            f"Could not read '{video_path}' as audio/video ({exc}). "
            "Check that the file is a valid, non-empty media file."
        ) from exc

    segments: list[TranscriptSegment] = []
    for item in segment_stream:
        text = item.text.strip()
        if not text:
            continue
        words = [
            Word(start=float(word.start), end=float(word.end), text=word.word)
            for word in (item.words or [])
            if word.start is not None and word.end is not None and word.end > word.start
        ]
        segments.append(
            TranscriptSegment(start=float(item.start), end=float(item.end), text=text, words=words)
        )

    duration = max(
        float(getattr(info, "duration", 0.0) or 0.0),
        max((segment.end for segment in segments), default=0.0),
    )
    return Transcript(language=getattr(info, "language", language), duration=duration, segments=segments)
