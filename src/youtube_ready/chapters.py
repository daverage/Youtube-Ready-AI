from __future__ import annotations

import math
import re
from collections import Counter

from youtube_ready.keywords import is_keyword, words
from youtube_ready.models import Chapter, Transcript

MIN_CHAPTER_SECONDS = 10.0
MIN_CHAPTER_COUNT = 3
MAX_CHAPTER_COUNT = 15
# Fallback chapter boundaries move up to this far from an even split to land on
# the clearest pause between transcript segments.
SNAP_WINDOW_SECONDS = 25.0
MAX_TITLE_WORDS = 8
SECOND_PHRASE_RATIO = 0.6
_SPACE_RE = re.compile(r"\s+")

_LOWERCASE_TITLE_WORDS = {
    "a", "an", "the", "and", "but", "or", "nor", "for", "so", "yet",
    "of", "in", "on", "at", "to", "by", "with", "as", "vs",
}


def _title_case(text: str) -> str:
    parts = text.split()
    result = []
    for index, word in enumerate(parts):
        lower = word.lower()
        if 0 < index < len(parts) - 1 and lower in _LOWERCASE_TITLE_WORDS:
            result.append(lower)
        elif word.isupper() and len(word) > 1:
            result.append(word)
        else:
            result.append(lower[:1].upper() + lower[1:] if lower else word)
    return " ".join(result)


def format_chapter_time(seconds: float) -> str:
    total = max(0, int(seconds))
    hours, remainder = divmod(total, 3600)
    minutes, secs = divmod(remainder, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"


def _clean_title(title: str, fallback: str) -> str:
    value = _SPACE_RE.sub(" ", title).strip(" -–—:,.\n\t")
    return (value or fallback)[:100]


def chapters_are_valid(chapters: list[Chapter], duration: float) -> bool:
    if len(chapters) < MIN_CHAPTER_COUNT or duration < MIN_CHAPTER_COUNT * MIN_CHAPTER_SECONDS:
        return False
    if abs(chapters[0].start) > 0.001:
        return False
    starts = [chapter.start for chapter in chapters]
    if starts != sorted(starts) or len(set(starts)) != len(starts):
        return False
    boundaries = starts + [duration]
    return all(
        boundaries[index + 1] - boundaries[index] >= MIN_CHAPTER_SECONDS
        for index in range(len(starts))
    )


def chapter_count_range(duration: float) -> tuple[int, int]:
    """Roughly one chapter per 1.5-4 minutes, within YouTube's 10-second minimum."""
    cap = int(duration // MIN_CHAPTER_SECONDS)
    low = max(MIN_CHAPTER_COUNT, round(duration / 240))
    high = max(low, min(MAX_CHAPTER_COUNT, round(duration / 90)))
    return min(low, cap), min(high, cap)


def max_chapter_gap(duration: float) -> float:
    return max(360.0, duration / 3)


# Openers that mark a title as a lifted spoken sentence rather than a heading.
_SNIPPET_OPENERS = {
    "i", "im", "ive", "id", "ill", "you", "youre", "youve", "youll", "we", "were", "weve",
    "so", "and", "but", "or", "now", "then", "okay", "ok", "well", "um", "uh", "if", "when",
    "because", "its", "thats", "theres", "heres", "lets", "just", "again", "like", "yeah",
    "hello", "hi", "hey", "he", "she", "they", "it", "there",
}
_SNIPPET_ENDINGS = {
    "a", "an", "the", "and", "but", "or", "so", "that", "if", "when", "while", "because",
    "i", "im", "you", "we", "they", "he", "she", "my", "your", "our", "their",
}
_CONCLUSION_RE = re.compile(
    r"\b(?:in conclusion|to sum (?:it )?up|to summari[sz]e|overall|final thoughts|wrap(?:ping)? (?:it |this )?up|"
    r"verdict|thanks for watching|see you (?:in the )?next|that'?s (?:about )?it for)\b",
    re.IGNORECASE,
)


def looks_like_snippet(title: str) -> bool:
    """True when a chapter title reads like a transcript fragment ("So Now I Want
    to Turn Off") rather than a section heading ("Noise Gate Setup")."""
    title_words = words(title)
    if not title_words or len(title.split()) > MAX_TITLE_WORDS:
        return True
    return title_words[0] in _SNIPPET_OPENERS or title_words[-1] in _SNIPPET_ENDINGS


def _segment_words(transcript: Transcript, start: float = 0.0, end: float = math.inf) -> list[list[str]]:
    return [words(segment.text) for segment in transcript.segments if start <= segment.start < end]


def _phrase_counts(segment_words: list[list[str]]) -> Counter:
    counts: Counter = Counter()
    for tokens in segment_words:
        counts.update(token for token in tokens if is_keyword(token))
        counts.update(
            f"{first} {second}"
            for first, second in zip(tokens, tokens[1:])
            if first != second and is_keyword(first) and is_keyword(second)
        )
    return counts


def _keyword_title(
    transcript: Transcript, start: float, end: float, used: set[str], overall: Counter
) -> str | None:
    """Name a stretch of the video after the phrases it repeats that the rest of the
    video doesn't, e.g. "Noise Gate and Reverb Pedal"."""
    window = _phrase_counts(_segment_words(transcript, start, end))
    scores = {
        phrase: count * count / overall[phrase] * (1.5 if " " in phrase else 1.0)
        for phrase, count in window.items()
        if count >= 2
    }
    picked: list[str] = []
    for phrase in sorted(scores, key=lambda item: (-scores[item], item)):
        phrase_words = set(phrase.split())
        if phrase_words <= used:
            continue
        if any(phrase_words & set(chosen.split()) for chosen in picked):
            continue
        if picked:
            # A second phrase only earns its place if it's nearly as distinctive as the
            # first, and is a real two-word term - lone second words read as noise.
            if scores[phrase] < SECOND_PHRASE_RATIO * scores[picked[0]]:
                break
            if " " not in phrase:
                continue
        picked.append(phrase)
        if len(picked) == 2:
            break
    if not picked:
        return None
    for phrase in picked:
        used.update(phrase.split())
    return " and ".join(_title_case(phrase) for phrase in picked)


def _section_title(
    transcript: Transcript, start: float, end: float, index: int, count: int, used: set[str], overall: Counter
) -> str:
    if index == 0:
        return "Introduction"
    if index == count - 1:
        closing = " ".join(segment.text for segment in transcript.segments if start <= segment.start < end)
        if _CONCLUSION_RE.search(closing):
            return "Final Thoughts"
    return _keyword_title(transcript, start, end, used, overall) or f"Part {index + 1}"


def _retitle_snippets(chapters: list[Chapter], transcript: Transcript) -> list[Chapter]:
    """Keep proposed titles that read like headings; rename transcript fragments
    from the keywords of the stretch of video they cover."""
    overall = _phrase_counts(_segment_words(transcript))
    used = {word for chapter in chapters if not looks_like_snippet(chapter.title) for word in words(chapter.title)}
    ends = [chapter.start for chapter in chapters[1:]] + [transcript.duration]
    seen_titles: set[str] = set()
    result = []
    for index, (chapter, end) in enumerate(zip(chapters, ends)):
        title = chapter.title
        if looks_like_snippet(title) or title.lower() in seen_titles:
            title = _section_title(transcript, chapter.start, end, index, len(chapters), used, overall)
        seen_titles.add(title.lower())
        result.append(Chapter(start=chapter.start, title=title))
    return result


def _snap_to_pause(transcript: Transcript, target: float, lower: float, upper: float) -> float:
    """Move a boundary to the nearby segment start with the longest silence before it,
    so fallback chapters begin at a sentence instead of mid-word."""
    best: tuple[float, float] | None = None
    best_start = target
    for previous, segment in zip(transcript.segments, transcript.segments[1:]):
        if not (lower <= segment.start <= upper) or abs(segment.start - target) > SNAP_WINDOW_SECONDS:
            continue
        key = (segment.start - previous.end, -abs(segment.start - target))
        if best is None or key > best:
            best, best_start = key, segment.start
    return float(int(min(max(best_start, lower), upper)))


def _split(chapter: Chapter, end: float, pieces: int, transcript: Transcript) -> list[Chapter]:
    result = [chapter]
    step = (end - chapter.start) / pieces
    for piece in range(1, pieces):
        start = _snap_to_pause(
            transcript, chapter.start + piece * step, result[-1].start + MIN_CHAPTER_SECONDS, end - MIN_CHAPTER_SECONDS
        )
        if start - result[-1].start >= MIN_CHAPTER_SECONDS and end - start >= MIN_CHAPTER_SECONDS:
            # Placeholder title; _retitle_snippets names it from its keywords.
            result.append(Chapter(start=start, title=""))
    return result


def _fill_long_gaps(chapters: list[Chapter], transcript: Transcript) -> list[Chapter]:
    """Split any chapter that runs far longer than the rest of the video warrants,
    so a model that only marks three moments in a 20-minute video still produces
    useful navigation. Also splits the longest chapter when the model found fewer
    than YouTube's three-chapter minimum, rather than discarding its real topic changes."""
    duration = transcript.duration
    max_gap = max_chapter_gap(duration)
    result: list[Chapter] = []
    ends = [chapter.start for chapter in chapters[1:]] + [duration]
    for chapter, end in zip(chapters, ends):
        result.extend(_split(chapter, end, math.ceil((end - chapter.start) / max_gap), transcript))
    while len(result) < MIN_CHAPTER_COUNT:
        ends = [chapter.start for chapter in result[1:]] + [duration]
        longest = max(range(len(result)), key=lambda index: ends[index] - result[index].start)
        pieces = _split(result[longest], ends[longest], 2, transcript)
        if len(pieces) == 1:
            break
        result[longest : longest + 1] = pieces
    return result


def normalize_chapters(proposed: list[Chapter], transcript: Transcript) -> list[Chapter]:
    duration = transcript.duration
    if duration < MIN_CHAPTER_COUNT * MIN_CHAPTER_SECONDS:
        return []
    ordered = sorted(proposed, key=lambda chapter: chapter.start)
    result: list[Chapter] = []
    first_title = ordered[0].title if ordered and ordered[0].start < MIN_CHAPTER_SECONDS else "Introduction"
    result.append(Chapter(start=0.0, title=_clean_title(first_title, "Introduction")))
    for chapter in ordered:
        start = max(0.0, float(int(chapter.start)))
        if start < MIN_CHAPTER_SECONDS or start - result[-1].start < MIN_CHAPTER_SECONDS:
            continue
        if duration - start < MIN_CHAPTER_SECONDS:
            continue
        result.append(Chapter(start=start, title=_clean_title(chapter.title, "")))
    # Two real topic changes from the model are worth more than evenly spaced
    # guesses; only start over when it gave us almost nothing usable.
    if len(result) < 2:
        return fallback_chapters(transcript)
    result = _retitle_snippets(_fill_long_gaps(result, transcript), transcript)
    if chapters_are_valid(result, duration):
        return result
    return fallback_chapters(transcript)


def _even_starts(transcript: Transcript, count: int) -> list[float]:
    duration = transcript.duration
    interval = duration / count
    starts = [0.0]
    for index in range(1, count):
        starts.append(
            _snap_to_pause(
                transcript, index * interval, starts[-1] + MIN_CHAPTER_SECONDS, duration - MIN_CHAPTER_SECONDS
            )
        )
    return starts


def _titled(transcript: Transcript, starts: list[float]) -> list[Chapter]:
    overall = _phrase_counts(_segment_words(transcript))
    used: set[str] = set()
    ends = starts[1:] + [transcript.duration]
    return [
        Chapter(start=start, title=_section_title(transcript, start, end, index, len(starts), used, overall))
        for index, (start, end) in enumerate(zip(starts, ends))
    ]


def fallback_chapters(transcript: Transcript) -> list[Chapter]:
    duration = transcript.duration
    if duration < MIN_CHAPTER_COUNT * MIN_CHAPTER_SECONDS:
        return []
    maximum = int(duration // MIN_CHAPTER_SECONDS)
    count = min(10, maximum, max(MIN_CHAPTER_COUNT, round(duration / 180)))
    chapters = _titled(transcript, _even_starts(transcript, count))
    if not chapters_are_valid(chapters, duration):
        count = min(maximum, MIN_CHAPTER_COUNT)
        interval = duration / count
        chapters = _titled(transcript, [float(math.floor(index * interval)) for index in range(count)])
    return chapters if chapters_are_valid(chapters, duration) else []


def render_chapters(chapters: list[Chapter]) -> str:
    return "\n".join(f"{format_chapter_time(chapter.start)} {chapter.title}" for chapter in chapters) + (
        "\n" if chapters else ""
    )

