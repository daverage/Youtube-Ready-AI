from pathlib import Path

from youtube_ready.models import ThumbnailFrame, Transcript, TranscriptSegment
from youtube_ready.thumbnails import (
    _attach_dimensions_and_previews,
    _flag_duplicates,
    generate_thumbnail_ideas,
    heuristic_thumbnail_ideas,
    render_thumbnail_ideas,
    select_top_frames,
)


def sample_transcript() -> Transcript:
    return Transcript(
        language="en",
        duration=120,
        segments=[
            TranscriptSegment(start=0, end=20, text="How to record better guitar audio."),
            TranscriptSegment(start=40, end=60, text="First set the input gain."),
        ],
    )


def sample_frames() -> list[ThumbnailFrame]:
    return [
        ThumbnailFrame(timestamp=0.0, path="frame_000.jpg", sharpness=10.0, has_face=False),
        ThumbnailFrame(timestamp=5.0, path="frame_001.jpg", sharpness=50.0, has_face=True),
        ThumbnailFrame(timestamp=10.0, path="frame_002.jpg", sharpness=5.0, has_face=False),
        ThumbnailFrame(timestamp=40.0, path="frame_003.jpg", sharpness=20.0, has_face=False),
    ]


def test_select_top_frames_prefers_faces_and_sharpness_with_spacing():
    top = select_top_frames(sample_frames(), count=2, min_gap_seconds=3.0)
    assert len(top) == 2
    assert any(frame.has_face for frame in top)
    # sorted by timestamp ascending
    assert top[0].timestamp < top[1].timestamp


def test_heuristic_thumbnail_ideas_without_model():
    package = heuristic_thumbnail_ideas(sample_frames(), sample_transcript())
    assert package.source == "heuristic"
    assert len(package.ideas) == 3
    assert all(idea.concept for idea in package.ideas)
    # one heuristic variant ("Clean Visual") intentionally omits overlay text
    assert any(idea.overlay_text for idea in package.ideas)
    assert render_thumbnail_ideas(package)


def test_generate_thumbnail_ideas_with_llm():
    def fake_call(_model: str, _prompt: str) -> dict:
        return {
            "ideas": [
                {
                    "concept": "Close-up reaction",
                    "overlay_text": "Wait For It",
                    "visual_description": "Close-up of surprised expression",
                    "frame_timestamp": 5.0,
                    "image_prompt": "close up shot, dramatic lighting",
                },
                {
                    "concept": "Gear shot",
                    "overlay_text": "Set It Right",
                    "visual_description": "Hands adjusting a gain knob",
                    "frame_timestamp": 0.0,
                    "image_prompt": "product shot, studio lighting",
                },
            ]
        }

    package = generate_thumbnail_ideas(
        sample_transcript(), sample_frames(), model="local-model", call=fake_call
    )
    assert package.source == "llm"
    assert len(package.ideas) == 2
    assert package.ideas[0].frame_path == "frame_001.jpg"


def test_generate_thumbnail_ideas_falls_back_if_model_fails():
    def fail(_model: str, _prompt: str) -> dict:
        raise ConnectionError("offline")

    package = generate_thumbnail_ideas(
        sample_transcript(), sample_frames(), model="local-model", call=fail
    )
    assert package.source == "fallback"
    assert package.fallback_reason


def test_generate_thumbnail_ideas_without_frames():
    package = generate_thumbnail_ideas(sample_transcript(), [], model="local-model", call=lambda *_: {})
    assert package.source == "fallback"
    assert package.fallback_reason


def test_flag_duplicates_marks_near_identical_frames(tmp_path: Path):
    from PIL import Image

    def half_split(color_left, color_right):
        image = Image.new("RGB", (64, 64), color_right)
        image.paste(Image.new("RGB", (32, 64), color_left), (0, 0))
        return image

    solid_a = tmp_path / "a.jpg"
    solid_b = tmp_path / "b.jpg"
    different = tmp_path / "c.jpg"
    half_split((200, 50, 50), (10, 10, 10)).save(solid_a)
    half_split((200, 50, 50), (10, 10, 10)).save(solid_b)
    half_split((10, 10, 10), (200, 50, 50)).save(different)

    frames = [
        ThumbnailFrame(timestamp=0.0, path=str(solid_a)),
        ThumbnailFrame(timestamp=1.0, path=str(solid_b)),
        ThumbnailFrame(timestamp=2.0, path=str(different)),
    ]
    flagged = _flag_duplicates(frames)
    assert flagged[0].is_duplicate is False
    assert flagged[1].is_duplicate is True
    assert flagged[2].is_duplicate is False


def test_attach_dimensions_and_previews(tmp_path: Path):
    from PIL import Image

    master = tmp_path / "master_000.jpg"
    Image.new("RGB", (1280, 720), (0, 0, 0)).save(master)
    frames = [ThumbnailFrame(timestamp=0.0, path=str(master))]
    _attach_dimensions_and_previews(frames, tmp_path)
    assert frames[0].width == 1280
    assert frames[0].height == 720
    assert frames[0].preview_path is not None
    assert Path(frames[0].preview_path).is_file()


def test_select_top_frames_excludes_duplicates_and_blurry(tmp_path: Path):
    frames = [
        ThumbnailFrame(timestamp=0.0, path="a.jpg", sharpness=50.0, is_duplicate=True),
        ThumbnailFrame(timestamp=5.0, path="b.jpg", sharpness=2.0, is_duplicate=False),
        ThumbnailFrame(timestamp=10.0, path="c.jpg", sharpness=50.0, is_duplicate=False),
    ]
    top = select_top_frames(frames, count=3, min_gap_seconds=1.0)
    paths = {f.path for f in top}
    assert "a.jpg" not in paths
    assert "c.jpg" in paths


def test_shortlist_keeps_smiling_take_before_duplicate_suppression(tmp_path, monkeypatch):
    from PIL import Image
    from youtube_ready import thumbnails

    frames = []
    for name, score, smile in [("blink", 70, False), ("smile", 210, True)]:
        path = tmp_path / f"{name}.jpg"
        Image.new("RGB", (128, 72), "gray").save(path)
        frames.append(ThumbnailFrame(
            timestamp=len(frames) * 5, path=str(path), sharpness=50,
            has_face=True, face_take_score=score, eyes_visible=smile,
            has_smile=smile, is_duplicate=smile,
        ))
    monkeypatch.setattr(thumbnails, "_score_frames", lambda frames: frames)
    selected = select_top_frames(frames, count=1)
    assert selected[0].path.endswith("smile.jpg")
    assert not selected[0].is_duplicate


def test_face_signals_require_separated_eyes_and_lower_face_smile(monkeypatch):
    import numpy as np
    from types import SimpleNamespace
    from youtube_ready import thumbnails

    class Cascade:
        def __init__(self, boxes):
            self.boxes = boxes

        def detectMultiScale(self, *_args, **_kwargs):
            return self.boxes

    monkeypatch.setattr(thumbnails, "_FACE_CASCADE", Cascade([(0, 0, 100, 100)]))
    eyes = Cascade([(15, 20, 15, 10), (17, 21, 15, 10)])
    smiles = Cascade([(25, 15, 40, 20)])
    monkeypatch.setattr(thumbnails, "_EYE_CASCADE", eyes)
    monkeypatch.setattr(thumbnails, "_SMILE_CASCADE", smiles)
    cv2 = SimpleNamespace(CV_64F=0, Laplacian=lambda *_: np.array([1., 10.]))
    gray = np.zeros((200, 200))
    weak = thumbnails._face_take_features(cv2, gray)
    assert weak[1:] == (False, False)
    eyes.boxes = [(15, 20, 15, 10), (65, 20, 15, 10)]
    smiles.boxes = [(25, 65, 40, 20)]
    strong = thumbnails._face_take_features(cv2, gray)
    assert strong[1:] == (True, True)
    assert strong[0] > weak[0]


def test_automatic_presenter_refinement_is_bounded_and_handles_unavailable_search(tmp_path, monkeypatch):
    from youtube_ready import thumbnails

    frames = [ThumbnailFrame(timestamp=i * 10, path=f"{i}.jpg", has_face=True) for i in range(8)]
    monkeypatch.setattr(thumbnails, "_score_frames", lambda frames: frames)
    calls = []

    def better(_video, path, timestamp, _output):
        calls.append(path)
        if len(calls) == 1:
            return ThumbnailFrame(timestamp=timestamp + 0.5, path="better.jpg")
        raise ValueError("No stronger take")

    monkeypatch.setattr(thumbnails, "find_better_take", better)
    refined = thumbnails._refine_presenter_frames(Path("video.mp4"), frames, tmp_path)
    assert len(calls) == 4
    assert len(refined) == len(frames)
    assert refined[0].path == "better.jpg"
    assert refined[-1].path == frames[-1].path


def test_fallback_chooses_relevant_frame_instead_of_list_position():
    from youtube_ready.models import PackagingBrief, TitleSuggestion
    from youtube_ready.thumbnails import heuristic_thumbnail_variants

    frames = [ThumbnailFrame(timestamp=0, path="intro.jpg"), ThumbnailFrame(timestamp=50, path="gain.jpg")]
    transcript = Transcript(language="en", duration=70, segments=[
        TranscriptSegment(start=0, end=5, text="Hello and welcome back everyone"),
        TranscriptSegment(start=45, end=60, text="Set input gain for clean guitar audio"),
    ])
    package = heuristic_thumbnail_variants(frames, transcript,
        [TitleSuggestion(title="Set input gain", reason="search")],
        brief=PackagingBrief(core_topic="input gain", result_or_conclusion="Clean guitar audio"))
    assert package.variants[0].frame_path == "gain.jpg"
    assert package.variants[1].overlay_text != "What Happens Next"
    assert package.variants[2].overlay_text == "Clean guitar audio"


def test_format_overlay_ideas_come_only_from_what_was_said():
    from youtube_ready.models import Transcript, TranscriptSegment
    from youtube_ready.thumbnails import format_overlay_ideas

    said = Transcript(duration=60, segments=[TranscriptSegment(start=0, end=5, text="I've been using it for three months now."),
                                             TranscriptSegment(start=5, end=9, text="The boutique one is $660 and this is $59.")])
    assert format_overlay_ideas(said) == ["Three Months Later", "$660 vs $59"]
    assert format_overlay_ideas(Transcript(duration=5, segments=[TranscriptSegment(start=0, end=5, text="Hello there.")])) == []
