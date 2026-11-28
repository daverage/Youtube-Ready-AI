import pytest

from youtube_ready import hardware, tools, transcribe
from youtube_ready.hardware import Hardware


def hw(*, ram=16, apple=False, vram=0.0, gpu=None):
    return Hardware(os="x", machine="arm64" if apple else "x86_64", ram_gb=ram, apple_silicon=apple, gpu_name=gpu, vram_gb=vram)


@pytest.mark.parametrize(
    "machine, expected",
    [
        (hw(ram=8, apple=True), "gemma4:e4b-mlx"),
        (hw(ram=16, apple=True), "gemma4:12b-mlx"),
        (hw(ram=24, apple=True), "gemma4:12b-mlx"),
        (hw(ram=36, apple=True), "gemma4:26b-mlx"),
        (hw(ram=128, apple=True), "gemma4:31b-mlx"),
        (hw(ram=32, vram=8, gpu="RTX 4060"), "gemma4:e4b-it-qat"),
        (hw(ram=32, vram=12, gpu="RTX 4070"), "gemma4:12b-it-qat"),
        (hw(ram=64, vram=24, gpu="RTX 4090"), "gemma4:26b-a4b-it-qat"),
        (hw(ram=64, vram=32, gpu="RTX 5090"), "gemma4:31b-it-qat"),
        (hw(ram=8), "gemma4:e4b-it-qat"),
        (hw(ram=32), "gemma4:26b-a4b-it-qat"),  # CPU only: MoE is faster than dense 12B
    ],
)
def test_recommendation_per_machine(machine, expected):
    assert hardware.recommendation("ollama", machine)["model"] == expected


def test_mlx_backend_recommends_qat_mlx_repo():
    assert hardware.recommendation("mlx", hw(ram=24, apple=True))["model"] == "mlx-community/gemma-4-12B-it-qat-4bit"


def test_resolve_model_prefers_recommended_then_largest_fitting_gemma():
    mac = hw(ram=24, apple=True)
    assert hardware.resolve_model("auto", "ollama", ["llama3.2:3b", "gemma4:12b-mlx"], mac) == "gemma4:12b-mlx"
    # 31B would not fit; fall back to the biggest Gemma 4 that does, preferring MLX builds.
    assert hardware.resolve_model("auto", "ollama", ["gemma4:31b", "gemma4:e4b", "gemma4:e4b-mlx"], mac) == "gemma4:e4b-mlx"
    assert hardware.resolve_model("auto", "ollama", ["llama3.2:3b"], mac) == "llama3.2:3b"
    assert hardware.resolve_model("auto", "ollama", [], mac) is None
    assert hardware.resolve_model("my-model", "ollama", [], mac) == "my-model"


def test_detect_hardware_runs_on_this_os():
    info = hardware.detect_hardware()
    assert info.ram_gb > 0


def test_select_engine(monkeypatch):
    monkeypatch.setattr(transcribe, "_mlx_whisper_available", lambda: False)
    monkeypatch.setattr(transcribe, "_cuda_available", lambda: False)
    assert transcribe.select_engine("accurate") == ("faster-whisper", "medium", "cpu", "int8")
    monkeypatch.setattr(transcribe, "_cuda_available", lambda: True)
    assert transcribe.select_engine("accurate") == ("faster-whisper", "large-v3-turbo", "cuda", "float16")
    monkeypatch.setattr(transcribe, "_mlx_whisper_available", lambda: True)
    assert transcribe.select_engine("balanced")[:2] == ("mlx", "small")
    # An explicit model (possibly a local CT2 path) always uses faster-whisper.
    assert transcribe.select_engine("balanced", "/models/ct2")[0] == "faster-whisper"


def test_ffmpeg_falls_back_to_bundled_binary(monkeypatch, tmp_path):
    fake = tmp_path / "ffmpeg-bundled"
    fake.write_text("")
    tools.ffmpeg_path.cache_clear()
    monkeypatch.setattr(tools.shutil, "which", lambda _name: None)
    import imageio_ffmpeg

    monkeypatch.setattr(imageio_ffmpeg, "get_ffmpeg_exe", lambda: str(fake))
    try:
        assert tools.ffmpeg_status() == {"available": True, "path": str(fake), "source": "bundled"}
    finally:
        tools.ffmpeg_path.cache_clear()


def test_probe_duration_unreadable_file_is_zero(tmp_path):
    bad = tmp_path / "x.mp4"
    bad.write_bytes(b"not a video")
    assert tools.probe_duration(bad) == 0.0


def test_hallucination_filter_drops_repetition_and_non_speech():
    assert transcribe.looks_hallucinated({"text": "Oh, oh, oh, oh, oh, oh, oh, oh, oh, oh"})
    assert transcribe.looks_hallucinated({"text": "CWB", "no_speech_prob": 0.9, "avg_logprob": -1.4})
    assert not transcribe.looks_hallucinated({"text": "This is the Enya Inspire Pro AL.", "no_speech_prob": 0.1, "avg_logprob": -0.3})


def test_short_rejects_clauses_cut_inside_a_noun_phrase():
    from youtube_ready.titles import _short

    assert _short("The guitar is a solid, high-quality instrument with a smooth neck.") == ""
    assert _short("Great for rehearsal, less so for gigs") == "Great for rehearsal"
