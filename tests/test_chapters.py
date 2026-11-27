from youtube_ready.chapters import (
    chapters_are_valid,
    fallback_chapters,
    format_chapter_time,
    looks_like_snippet,
    max_chapter_gap,
    normalize_chapters,
)
from youtube_ready.models import Chapter, Transcript, TranscriptSegment


def transcript(duration: float = 620) -> Transcript:
    return Transcript(
        language="en",
        duration=duration,
        segments=[
            TranscriptSegment(start=0, end=20, text="Welcome and overview"),
            TranscriptSegment(start=200, end=230, text="Setting up the project"),
            TranscriptSegment(start=400, end=430, text="Testing the final result"),
        ],
    )


def test_normalize_repairs_invalid_model_chapters():
    proposed = [
        Chapter(start=4, title="Intro"),
        Chapter(start=9, title="Too soon"),
        Chapter(start=205, title="Setup"),
        Chapter(start=615, title="Too late"),
    ]
    result = normalize_chapters(proposed, transcript())
    assert chapters_are_valid(result, 620)
    assert result[0].start == 0


def test_short_video_has_no_invalid_chapters():
    assert fallback_chapters(transcript(29.9)) == []


def test_hour_timestamp_format():
    assert format_chapter_time(3661) == "1:01:01"



def topic_transcript() -> Transcript:
    """A 10-minute video with three clearly different topics."""
    topics = [
        "the noise gate threshold and noise gate release matter here",
        "now the reverb pedal sits in the effects loop with the reverb pedal",
        "battery life and the charging cable for battery life on the road",
    ]
    segments = []
    for index in range(60):
        start = index * 10.0
        segments.append(TranscriptSegment(start=start, end=start + 9, text=topics[index // 20]))
    return Transcript(language="en", duration=600, segments=segments)


def test_snippet_detection():
    assert looks_like_snippet("So Now I Want to Turn Off")
    assert looks_like_snippet("You Can See Straight Away")
    assert looks_like_snippet("When I'm Playing Live, If I'm")
    assert not looks_like_snippet("Noise Gate Setup")
    assert not looks_like_snippet("Wireless vs Wired Tone Test")
    assert not looks_like_snippet("Is It Worth It?")


def test_fallback_titles_are_headings_not_transcript_snippets():
    result = fallback_chapters(topic_transcript())
    assert chapters_are_valid(result, 600)
    assert result[0].title == "Introduction"
    assert not any(looks_like_snippet(chapter.title) for chapter in result)
    titles = " ".join(chapter.title for chapter in result[1:])
    assert "Reverb Pedal" in titles or "Battery Life" in titles


def test_normalize_keeps_good_model_titles_and_retitles_snippets():
    proposed = [
        Chapter(start=0, title="Noise Gate Basics"),
        Chapter(start=200, title="So Now I Want to Turn Off"),
        Chapter(start=400, title="Battery Life and Charging"),
    ]
    result = normalize_chapters(proposed, topic_transcript())
    assert [chapter.title for chapter in result][0] == "Noise Gate Basics"
    assert result[-1].title == "Battery Life and Charging"
    assert result[1].title != "So Now I Want to Turn Off"
    assert not looks_like_snippet(result[1].title)


def test_normalize_keeps_model_chapters_when_only_two_survive():
    proposed = [Chapter(start=0, title="Noise Gate Basics"), Chapter(start=250, title="Reverb Pedal Placement")]
    result = normalize_chapters(proposed, topic_transcript())
    assert chapters_are_valid(result, 600)
    assert result[0].title == "Noise Gate Basics"
    assert "Reverb Pedal Placement" in [chapter.title for chapter in result]


def test_long_gaps_between_model_chapters_are_split():
    long = Transcript(
        language="en",
        duration=1260,
        segments=[TranscriptSegment(start=i * 10.0, end=i * 10.0 + 9, text="amp tone demo") for i in range(126)],
    )
    proposed = [
        Chapter(start=0, title="Introduction"),
        Chapter(start=110, title="Amp Setup"),
        Chapter(start=900, title="Final Verdict"),
    ]
    result = normalize_chapters(proposed, long)
    assert chapters_are_valid(result, 1260)
    assert len(result) > 3
    boundaries = [chapter.start for chapter in result] + [1260]
    assert max(b - a for a, b in zip(boundaries, boundaries[1:])) <= max_chapter_gap(1260)


def test_chapter_start_accepts_clock_time():
    assert Chapter(start="3:05", title="x").start == 185
    assert Chapter(start="1:02:30", title="x").start == 3750
    assert Chapter(start=42, title="x").start == 42
