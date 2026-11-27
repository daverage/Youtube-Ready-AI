"""Shared word lists for picking keywords out of spoken transcripts."""

from __future__ import annotations

import re

_WORD_RE = re.compile(r"[A-Za-z][A-Za-z0-9']*")

STOPWORDS = {
    "the", "a", "an", "and", "or", "but", "to", "of", "in", "on", "for", "with", "is", "are",
    "this", "that", "it", "you", "your", "we", "i", "so", "as", "at", "be", "by", "from", "my",
    "how", "what", "why", "when", "into", "about", "our", "us", "will", "can", "just", "now",
}

# Conversational filler that's frequent in speech but useless as a search tag or chapter title.
FILLER_WORDS = STOPWORDS | {
    "have", "has", "had", "think", "want", "going", "like", "really", "little", "then", "than",
    "more", "most", "around", "different", "change", "they", "them", "their", "there", "here",
    "these", "those", "some", "very", "also", "actually", "basically", "thing", "things", "stuff",
    "kind", "sort", "lot", "lots", "know", "mean", "said", "says", "say", "make", "made", "get",
    "got", "gets", "getting", "look", "looks", "looking", "play", "switch", "between", "which",
    "would", "could", "should", "been", "being", "were", "was", "does", "doing", "done", "back",
    "well", "yeah", "okay", "right", "pretty", "quite", "much", "many", "only", "even", "still",
    "want", "need", "use", "used", "using", "time", "other", "another", "same", "first", "next",
    "today", "welcome", "hello", "guys", "everyone", "video", "channel", "subscribe", "into",
    "over", "under", "after", "before", "again", "while", "where", "something", "anything",
    "everything", "maybe", "probably", "definitely", "obviously", "come", "comes", "goes", "take",
    "takes", "give", "gives", "put", "puts", "sound", "sounds", "good", "great", "nice", "bit",
    "purposes", "whole", "able", "though", "through", "because", "cause", "if", "not", "dont",
    "all", "one", "two", "three", "four", "five", "who", "its", "im", "ive", "youre", "theyre",
    "youd", "youve", "youll", "thats", "theres", "whats", "itll", "wont", "cant", "didnt",
    "doesnt", "isnt", "wasnt", "arent", "id", "ill", "weve", "were", "lets", "turn", "down",
    "slightly", "pull", "hold", "small", "means", "expect", "itself", "though", "fact", "point",
    "myself", "yourself", "ourselves", "themselves", "comment", "comments", "type", "types",
    "bunch", "couple", "certain", "obvious", "easy", "hard", "better", "best", "worse", "worst",
    "big", "huge", "tiny", "whatever", "anyway", "else", "enough", "every", "each", "either",
    "neither", "both", "seen", "seems", "try", "trying", "tried", "find", "found", "show",
    "showing", "shown", "tell", "told", "talk", "talking", "talked", "bring", "keep", "start",
    "started", "work", "works", "working", "worked", "feel", "feels", "felt", "plus", "least",
    "depending", "depends", "ones", "tweak", "tweaks", "tweaking", "bits", "piece", "pieces", "whereas",
}


def words(text: str) -> list[str]:
    """Lowercased words with apostrophes dropped, so "you're" matches the "youre" filler entry."""
    return [word.replace("'", "").lower() for word in _WORD_RE.findall(text)]


def is_keyword(word: str) -> bool:
    # "-ly" adverbs ("directly", "really") describe how something's said, not what it's about.
    return len(word) >= 4 and word.isalpha() and word not in FILLER_WORDS and not word.endswith("ly")
