"""Evidence-led YouTube title generation.

Pipeline: extract concrete facts from the transcript (subjects, prices, periods
of use, specs, comparisons, verdicts, questions) -> gather many candidates (a
dedicated local-model call, fact templates, any titles from the main metadata
call) -> score each candidate with transparent rules -> pick the best distinct
title for each viewer motivation (search, browse, outcome).

The rules follow YouTube's own guidance (put the most important words first as
titles get truncated; be accurate; limit ALL CAPS/emoji; choose "searchable" vs
"intriguing" by audience) plus thumbnail-pairing practice (add specifics the
thumbnail text doesn't repeat). Scores rank candidates; they do not predict CTR.
Everything degrades to deterministic templates when no model is available.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field

from pydantic import BaseModel, Field, ValidationError

from youtube_ready.models import PackagingBrief, TitleSuggestion, Transcript

STRATEGIES = ("search", "browse", "outcome")
STRATEGY_LABEL = {"search": "Search-led", "browse": "Browse-led", "outcome": "Outcome-led"}
TITLE_MAX = 100
IDEAL = (40, 65)

CLICKBAIT = ("you won't believe", "shocking", "secret", "this changes everything", "game changer", "insane",
             "mind blowing", "mind-blowing", "gone wrong", "must see", "unbelievable", "jaw dropping")
_STOP = {"the", "a", "an", "and", "or", "of", "to", "in", "on", "for", "with", "is", "are", "was", "it", "this",
         "that", "my", "your", "i", "you", "we", "be", "how", "why", "what", "which", "after", "vs", "versus",
         "review", "worth", "really", "about", "from", "into", "does", "do", "can", "should", "will", "than",
         # framing words titles legitimately add; they make no factual claim
         "honest", "verdict", "explained", "learned", "tested", "better", "best", "like", "look", "guide", "test"}
_SENTENCE_START_NOISE = {"I", "The", "So", "And", "But", "Now", "Okay", "Ok", "Well", "This", "That", "It", "We", "You",
                         "If", "When", "What", "There", "Here", "Yeah", "Yes", "No", "Right", "Hi", "Hello", "Hey", "Just",
                         "They", "He", "She", "Them", "These", "Those", "My", "Your", "Our", "Its", "Then", "Also", "Because"}


def canonical_casing(text: str) -> dict[str, str]:
    """Most common written form of every token that has capitals (GHz, XVIVE,
    iPhone), so titles keep brand/unit casing instead of 'Ghz'."""
    forms: dict[str, Counter] = {}
    for token in re.findall(r"[A-Za-z][A-Za-z0-9+.-]*", text):
        if any(ch.isupper() for ch in token[1:]):
            forms.setdefault(token.lower(), Counter())[token] += 1
    return {lower: counter.most_common(1)[0][0] for lower, counter in forms.items()}


def _apply_casing(title: str, canon: dict[str, str]) -> str:
    return re.sub(r"[A-Za-z][A-Za-z0-9+.-]*", lambda m: canon.get(m.group(0).lower(), m.group(0)), title)


def _short(text: str, max_words: int = 7) -> str:
    """A title-sized clause from a brief sentence: up to the first clause break,
    capped in words; '' when nothing short and meaningful remains."""
    clause = re.split(r"[,;:(—–]| - ", text.strip())[0].strip(" .")
    words = clause.split()
    if len(words) < 2:
        return ""
    # "The guitar is a solid, high-quality instrument" splits mid noun phrase:
    # a clause ending in an article, or "a/an/the + one word" before a comma,
    # is unfinished, so it can't become a title.
    lowered = [w.lower() for w in words]
    cut_mid_phrase = len(clause) < len(text.strip().strip(" .")) and len(lowered) >= 2 and lowered[-2] in {"a", "an", "the"}
    if lowered[-1] in {"a", "an", "the", "is", "are", "of", "and", "with", "to"} or cut_mid_phrase:
        return ""
    return " ".join(words[:max_words]) if len(words) <= max_words + 2 else ""
_NUMBER_WORDS = {"a": "1", "an": "1", "one": "1", "two": "2", "three": "3", "four": "4", "five": "5", "six": "6",
                 "seven": "7", "eight": "8", "nine": "9", "ten": "10", "twelve": "12"}
_PRICE = re.compile(r"[$£€]\s?\d{1,3}(?:,\d{3})*(?:\.\d\d)?(?![\d])|[$£€]\s?\d+(?:\.\d\d)?")
_PERIOD = re.compile(r"\b(?:after|for|been using (?:it|this) for|spent|over)\s+(?:about\s+|over\s+|nearly\s+|a\s+few\s+)?"
                     r"(\d+|a|an|one|two|three|four|five|six|seven|eight|nine|ten|twelve)\s+(day|week|month|year)s?\b", re.I)
_SPEC = re.compile(r"\b(\d+(?:\.\d+)?)\s?(frets|amps?|watts?|ghz|mhz|mm|inch(?:es)?|presets|effects|models|"
                   r"songs|tracks|mph|percent|%|gb|tb|fps)\b", re.I)
_VERSUS = re.compile(r"\b([A-Z0-9][\w.-]*(?:\s+[A-Z0-9][\w.-]*){0,2})\s+(?:vs\.?|versus|compared (?:to|with))\s+"
                     r"([A-Z0-9][\w.-]*(?:\s+[A-Z0-9][\w.-]*){0,2})")
_VERDICT_CUES = ("worth it", "worth the", "not worth", "the best", "better than", "my favourite", "my favorite",
                 "i didn't expect", "i did not expect", "surprised", "the problem", "the biggest", "honestly",
                 "i love", "i wouldn't", "i would not", "winner", "disappoint", "impressed")


@dataclass
class TitleFacts:
    subjects: list[str] = field(default_factory=list)
    prices: list[str] = field(default_factory=list)
    periods: list[str] = field(default_factory=list)
    specs: list[str] = field(default_factory=list)
    comparisons: list[tuple[str, str]] = field(default_factory=list)
    verdicts: list[str] = field(default_factory=list)
    questions: list[str] = field(default_factory=list)

    def as_lines(self) -> str:
        rows = [("Subjects", self.subjects), ("Prices said", self.prices), ("Periods of use said", self.periods),
                ("Specs/numbers said", self.specs), ("Comparisons", [f"{a} vs {b}" for a, b in self.comparisons]),
                ("Verdict lines said", self.verdicts), ("Questions raised", self.questions)]
        return "\n".join(f"- {label}: {'; '.join(values[:5]) if values else '(none)'}" for label, values in rows)


def _sentences(transcript: Transcript) -> list[str]:
    text = " ".join(segment.text.strip() for segment in transcript.segments)
    return [part.strip() for part in re.split(r"(?<=[.!?])\s+", text) if part.strip()]


def _title_case(text: str) -> str:
    small = {"a", "an", "the", "and", "or", "of", "to", "in", "on", "for", "vs", "at", "by"}
    words = text.split()
    out = []
    for index, word in enumerate(words):
        if any(ch.isupper() for ch in word[1:]) or any(ch.isdigit() for ch in word):
            out.append(word)  # keep model names / numbers as written
        elif index and word.lower() in small:
            out.append(word.lower())
        else:
            out.append(word[:1].upper() + word[1:])
    return " ".join(out)


def extract_title_facts(transcript: Transcript, brief: PackagingBrief | None = None) -> TitleFacts:
    brief = brief or PackagingBrief()
    sentences = _sentences(transcript)
    text = " ".join(sentences)
    facts = TitleFacts()
    # Subjects: the brief's named subjects first, then repeated capitalised phrases.
    subjects = [subject.strip() for subject in brief.primary_subjects if subject.strip() and len(subject.split()) <= 6]
    phrases = Counter()
    for match in re.finditer(r"\b([A-Z][A-Za-z0-9.+-]*(?:\s+[A-Z0-9][A-Za-z0-9.+-]*){0,3})(?![A-Za-z0-9'’])", text):
        phrase = match.group(1).strip(" .")
        first = phrase.split()[0]
        if first in _SENTENCE_START_NOISE and len(phrase.split()) == 1:
            continue
        if first in _SENTENCE_START_NOISE:
            phrase = " ".join(phrase.split()[1:])
        if len(phrase) >= 3 and not (len(phrase.split()) == 1 and (phrase in _SENTENCE_START_NOISE or len(phrase) < 4)):
            phrases[phrase] += 1
    subjects += [phrase for phrase, count in phrases.most_common(6) if count >= 2]
    facts.subjects = [s for s in dict.fromkeys(subjects) if s not in _SENTENCE_START_NOISE][:5]
    facts.prices = list(dict.fromkeys(match.group(0).replace(" ", "") for match in _PRICE.finditer(text)))[:4]
    for match in _PERIOD.finditer(text):
        amount = _NUMBER_WORDS.get(match.group(1).lower(), match.group(1))
        unit = match.group(2).lower()
        facts.periods.append(f"{amount} {unit.title()}{'' if amount == '1' else 's'}")
    facts.periods = list(dict.fromkeys(facts.periods))[:3]
    canon = canonical_casing(text + " " + " ".join(brief.primary_subjects))
    facts.specs = list(dict.fromkeys(f"{m.group(1)} {canon.get(m.group(2).lower(), m.group(2))}"
                                     for m in _SPEC.finditer(text)))[:5]
    facts.comparisons = [(a.strip(), b.strip()) for a, b in _VERSUS.findall(text)][:3]
    for contrast in brief.contrasts:
        parts = re.split(r"\s+(?:vs\.?|versus)\s+", contrast, flags=re.I)
        if len(parts) == 2:
            facts.comparisons.append((parts[0].strip(), parts[1].strip()))
    facts.verdicts = [s.rstrip(".!") for s in sentences
                      if any(cue in s.lower() for cue in _VERDICT_CUES) and 4 <= len(s.split()) <= 14][:5]
    facts.questions = [q.strip() for q in brief.questions_answered if q.strip()][:3] + \
        [s for s in sentences if s.endswith("?") and 4 <= len(s.split()) <= 12][:3]
    return facts


@dataclass
class Candidate:
    title: str
    strategy: str
    source: str  # model | facts | metadata
    evidence: str = ""
    score: float = 0.0
    notes: list[str] = field(default_factory=list)


def fact_candidates(facts: TitleFacts, brief: PackagingBrief | None, seed: str) -> list[Candidate]:
    """Deterministic candidates built only from what the transcript says."""
    brief = brief or PackagingBrief()
    subject = facts.subjects[0] if facts.subjects else (brief.core_topic or seed)
    out: list[Candidate] = []
    canon = canonical_casing(" ".join([*facts.subjects, *facts.specs, *brief.primary_subjects, *brief.search_phrases]))
    def add(title, strategy, evidence):
        if title and title.strip(" :—"):
            out.append(Candidate(_apply_casing(_title_case(" ".join(title.split())), canon), strategy, "facts", evidence))
    review = brief.video_type in {"review", "comparison"}
    # Search: the subject plus what a searcher wants to know.
    if _short(brief.viewer_payoff):
        add(f"{subject}: {_short(brief.viewer_payoff)}", "search", "brief payoff")
    if review:
        # Just the subject: appending other numbers heard in the video can
        # misstate what was tested (e.g. "X Review — 2.4 GHz Tested").
        add(f"{subject} Review", "search", "subject review")
    if brief.video_type == "tutorial" and brief.viewer_problem:
        add(f"How to {brief.viewer_problem.rstrip('.')}", "search", "viewer problem")
    for question in facts.questions[:2]:
        if len(question.split()) <= 10:
            add(f"{question.rstrip('?')}?", "browse", "question raised")
    for phrase in brief.search_phrases[:1]:
        add(phrase, "search", "search phrase")
    # Browse: honest tension with a specific stake.
    for price in facts.prices[:1]:
        add(f"Is the {subject} Worth {price}?", "browse", f"price said: {price}")
    for period in facts.periods[:1]:
        add(f"{subject} After {period}", "browse", f"period said: {period}")
    for a, b in facts.comparisons[:1]:
        add(f"{a} vs {b}: Which Is Better?", "browse", "comparison said")
    if brief.surprising_points and _short(brief.surprising_points[0]):
        add(f"{subject}: {_short(brief.surprising_points[0])}", "browse", "surprising point")
    # Outcome: the verdict or result the video reaches.
    if _short(brief.result_or_conclusion):
        add(f"{subject}: {_short(brief.result_or_conclusion)}", "outcome", "result/conclusion")
    for verdict in facts.verdicts[:2]:
        add(f"{subject} — “{verdict}”" if len(verdict) < 45 else f"{subject}: {verdict}", "outcome", "verdict said")
    if len(facts.prices) >= 2:
        add(f"{facts.prices[0]} vs {facts.prices[1]}: Is {subject} Worth It?", "outcome", "prices said")
    # Last-resort filler per strategy - only around a short, name-like subject
    # (gluing "Explained" onto a whole opening sentence reads badly).
    name_like = len(subject.split()) <= 4 and subject.split()[0].lower() not in {"how", "why", "what", "when", "i", "so"}
    if name_like:
        add(f"{subject} Explained", "search", "filler")
        add(f"What Is {subject} Really Like?", "browse", "filler")
        add(f"{subject}: The Honest Verdict" if review else f"{subject}: What I Learned", "outcome", "filler")
    else:
        add(subject, "search", "filler")
    return out


def _words(text: str) -> list[str]:
    return [w for w in re.findall(r"[a-z0-9£$€.]+", text.lower()) if len(w) >= 4 and w not in _STOP]


def score_candidate(candidate: Candidate, facts: TitleFacts, source_text: str, brief: PackagingBrief | None,
                    avoid: list[str]) -> Candidate:
    title, notes, score = candidate.title, [], 0.0
    length = len(title)
    if IDEAL[0] <= length <= IDEAL[1]:
        score += 2; notes.append("ideal length")
    elif length <= 70:
        score += 1
    elif length > 80:
        score -= 2; notes.append("may be cut off")
    if length < 22:
        score -= 1
    lower = title.lower()
    subjects = [s.lower() for s in facts.subjects] + ([brief.core_topic.lower()] if brief and brief.core_topic else [])
    if any(s and s in lower[:40] for s in subjects):
        score += 2; notes.append("subject first")
    elif any(s and s in lower for s in subjects):
        score += 1
    if re.search(r"\d|[$£€]", title):
        score += 1.5; notes.append("specific number")
    # Grounding: content words must come from the video (or its brief).
    words = _words(title)
    known = set(_words(source_text))
    if brief:
        known |= set(_words(brief.model_dump_json()))
    if words:
        grounded = sum(w in known for w in words) / len(words)
        if grounded < .6:
            score -= 3; notes.append("may not be supported by the video")
        elif grounded >= .9:
            score += 1; notes.append("grounded in the transcript")
    if any(bait in lower for bait in CLICKBAIT):
        score -= 3; notes.append("clickbait phrase")
    if sum(1 for w in title.split() if len(w) > 3 and w.isupper() and not any(c.isdigit() for c in w)) > 1:
        score -= 1; notes.append("too much ALL CAPS")
    if re.search(r"[\U0001F300-\U0001FAFF]", title) or "!!" in title or "??" in title:
        score -= 1
    # Strategy fit.
    if candidate.strategy == "browse" and re.search(r"\?|\bvs\b|\bafter\b|\bworth\b|\bwhy\b|\bi tried\b", lower):
        score += 1; notes.append("honest curiosity")
    if candidate.strategy == "outcome" and re.search(r"worth|best|better|winner|verdict|after|result|finally|learned|honest", lower):
        score += 1; notes.append("states the payoff")
    if candidate.strategy == "search" and brief and any(p.lower() in lower for p in brief.search_phrases):
        score += 1; notes.append("matches how people search")
    if any(a and a.lower().strip() == lower.strip() for a in avoid):
        score -= 2
    if candidate.source == "model":
        score += .5  # the model read the whole transcript
    if candidate.evidence == "filler":
        score -= 1.5; notes.append("generic fallback")
    candidate.score, candidate.notes = score, notes
    return candidate


def _similar(a: str, b: str) -> bool:
    wa, wb = set(_words(a)), set(_words(b))
    return bool(wa and wb) and len(wa & wb) / len(wa | wb) > .6


def choose_titles(candidates: list[Candidate]) -> list[TitleSuggestion]:
    chosen: list[Candidate] = []
    # Never pick a title whose wording the video doesn't support while grounded
    # alternatives exist; then prefer titles that won't be cut off.
    grounded = [c for c in candidates if "may not be supported by the video" not in c.notes]
    candidates = grounded if len(grounded) >= 3 else candidates
    fitting = [c for c in candidates if len(c.title) <= 75]
    candidates = fitting if len(fitting) >= 3 else candidates
    for strategy in STRATEGIES:
        pool = sorted((c for c in candidates if c.strategy == strategy), key=lambda c: -c.score)
        pool += sorted((c for c in candidates if c.strategy != strategy), key=lambda c: -c.score)
        pick = next((c for c in pool if c not in chosen and not any(_similar(c.title, o.title) for o in chosen)), None)
        if pick is None:  # small pools: accept the best remaining title that isn't identical
            pick = next((c for c in pool if c not in chosen), None)
        if pick:
            chosen.append(pick)
    suggestions = []
    for strategy, candidate in zip(STRATEGIES, chosen):
        why = ", ".join(candidate.notes[:3]) or "best supported option"
        suggestions.append(TitleSuggestion(title=candidate.title[:TITLE_MAX], reason=f"{STRATEGY_LABEL[strategy]}: {why}."))
    return suggestions


class _ModelTitle(BaseModel):
    strategy: str = "search"
    title: str
    evidence: str = ""


class _ModelTitles(BaseModel):
    titles: list[_ModelTitle] = Field(default_factory=list)


def _titles_prompt(source: str, brief: PackagingBrief | None, facts: TitleFacts) -> str:
    brief_json = (brief or PackagingBrief()).model_dump_json(indent=2)
    return f"""Write YouTube title candidates for THIS video. The transcript is the only source of truth.

Return exactly one JSON object and nothing else:
{{"titles":[{{"strategy":"search|browse|outcome","title":"...","evidence":"the transcript fact this uses"}}]}}

Write 9 candidates: 3 search, 3 browse, 3 outcome.
- search: says clearly what the video is and the answer/payoff a searcher wants (YouTube: "searchable titles clearly outline what to expect").
- browse: honest curiosity with a SPECIFIC stake - a price, period of use, comparison or surprising detail. Never vague ("This Changed Everything").
- outcome: the verdict, result or transformation the video actually reaches.

RULES (from YouTube's guidance and what performs in practice)
- Put the most important words first: titles get cut off on phones; ideally 40-65 characters, never over 100.
- Use the concrete facts below - real names, prices, numbers, periods of use, comparisons and verdict lines the creator actually said. Specific beats generic.
- Be accurate: never promise something the video does not deliver; respect must_not_imply.
- No clickbait phrases, no ALL CAPS words except model names, no emoji.
- Each candidate must be genuinely different, not a reworded twin.
- "evidence" names the fact or quote the title relies on.

FACTS FOUND IN THE TRANSCRIPT
{facts.as_lines()}

PACKAGING BRIEF
{brief_json}

TRANSCRIPT
{source}"""


def generate_titles(
    transcript: Transcript,
    *,
    brief: PackagingBrief | None = None,
    model: str | None = None,
    call: Callable[[str, str], dict] | None = None,
    source: str | None = None,
    extra: list[TitleSuggestion] | None = None,
    avoid: list[str] | None = None,
    seed: str = "",
) -> tuple[list[TitleSuggestion], list[Candidate]]:
    """Return (three chosen titles, every scored candidate). Never raises."""
    facts = extract_title_facts(transcript, brief)
    source_text = " ".join(segment.text for segment in transcript.segments)
    candidates = fact_candidates(facts, brief, seed or (facts.subjects[0] if facts.subjects else "This Video"))
    for index, item in enumerate(extra or []):
        if item.title.strip():
            candidates.append(Candidate(item.title.strip(), STRATEGIES[min(index, 2)], "metadata"))
    if model and call:
        try:
            from youtube_ready.metadata import invoke

            raw = invoke(call, model, _titles_prompt(source or source_text, brief, facts), temperature=0.8, num_predict=2048)
            for item in _ModelTitles.model_validate(raw).titles:
                strategy = item.strategy.lower() if item.strategy.lower() in STRATEGIES else "search"
                if item.title.strip():
                    candidates.append(Candidate(" ".join(item.title.split()), strategy, "model", item.evidence))
        except (Exception, ValidationError):
            pass  # templates + metadata titles still give a full set
    unique: dict[str, Candidate] = {}
    for candidate in candidates:
        key = candidate.title.lower().strip(" .")
        if key and key not in unique:
            unique[key] = score_candidate(candidate, facts, source_text, brief, avoid or [])
    ranked = sorted(unique.values(), key=lambda c: -c.score)
    return choose_titles(ranked), ranked
