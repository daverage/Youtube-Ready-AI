from __future__ import annotations

import json
import re
from collections import Counter
from importlib.util import find_spec
from collections.abc import Callable

from pydantic import BaseModel, Field, ValidationError

from youtube_ready.chapters import (
    MIN_CHAPTER_COUNT,
    MIN_CHAPTER_SECONDS,
    chapter_count_range,
    fallback_chapters,
    format_chapter_time,
    max_chapter_gap,
    normalize_chapters,
)
from youtube_ready.keywords import FILLER_WORDS, STOPWORDS
from youtube_ready.models import Chapter, PackagingBrief, PublishingMetadata, TitleSuggestion, Transcript

MAX_SOURCE_CHARS = 48_000
SUMMARY_CHUNK_CHARS = 18_000
PREFERRED_TITLE_MAX = 70
YOUTUBE_TITLE_MAX = 100
MAX_HASHTAGS = 8
# YouTube's tag box allows 500 characters in total, counting the commas between
# tags and the quotes it adds around any multi-word tag.
YOUTUBE_TAGS_MAX_CHARS = 500
MAX_TAG_CHARS = 100
MIN_MODEL_TAGS = 10

_MLX_MODEL_CACHE: dict[str, tuple] = {}
_MLX_VLM_MODEL_RE = re.compile(r"gemma|llava|bakllava|vision|vlm|qwen.*vl|moondream|minicpm", re.IGNORECASE)


class LLMMetadata(BaseModel):
    titles: list[TitleSuggestion] = Field(default_factory=list)
    description: str = ""
    hashtags: list[str] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)


def _metadata_schema() -> dict:
    """LLMMetadata's schema with the fields the model must actually fill.

    With schema-constrained decoding the model can't return an empty
    description or no titles, which a plain ``""`` default would allow."""
    schema = LLMMetadata.model_json_schema()
    props = schema["properties"]
    props["description"]["minLength"] = 120
    props["titles"]["minItems"] = 3
    props["hashtags"]["minItems"] = 3
    props["tags"]["minItems"] = 8
    schema["required"] = ["titles", "description", "hashtags", "tags"]
    return schema


class LLMChapters(BaseModel):
    chapters: list[Chapter] = Field(default_factory=list)


# Ollama's default context window is only a few thousand tokens and it silently
# drops the *start* of anything longer, so a long transcript prompt would reach
# the model mostly truncated. We size num_ctx to each request, rounded up to a
# few fixed buckets so Ollama doesn't reload the model on every call.
CONTEXT_BUCKETS = (8192, 16384, 32768)
DEFAULT_NUM_PREDICT = 8192
# Keep the model in memory between the 4-6 calls a single run makes.
OLLAMA_KEEP_ALIVE = "15m"


def context_window_for(prompt_chars: int, num_predict: int = DEFAULT_NUM_PREDICT) -> int:
    """Smallest bucket that holds the prompt (~3 chars per token, conservative) plus the reply."""
    needed = prompt_chars // 3 + num_predict + 512
    for bucket in CONTEXT_BUCKETS:
        if needed <= bucket:
            return bucket
    return CONTEXT_BUCKETS[-1]


def ollama_chat(
    model: str,
    messages: list[dict],
    *,
    schema: dict | None = None,
    temperature: float | None = None,
    num_predict: int = DEFAULT_NUM_PREDICT,
) -> str:
    """One place for every Ollama request: right-sized context, schema-constrained
    JSON when a schema is known, thinking disabled (Qwen3.x / Gemma 4 otherwise
    spend the token budget reasoning before the JSON), model kept warm."""
    import ollama

    prompt_chars = sum(len(str(message.get("content", ""))) for message in messages)
    options: dict = {"num_predict": num_predict, "num_ctx": context_window_for(prompt_chars, num_predict)}
    if temperature is not None:
        options["temperature"] = temperature
    kwargs = {
        "model": model,
        "messages": messages,
        "format": schema or "json",
        "options": options,
        "keep_alive": OLLAMA_KEEP_ALIVE,
    }
    try:
        response = ollama.chat(think=False, stream=True, **kwargs)
    except Exception as exc:  # noqa: BLE001 - older servers/models reject the think flag
        if "think" not in str(exc).lower():
            raise
        response = ollama.chat(stream=True, **kwargs)
    if isinstance(response, dict) or hasattr(response, "message"):  # non-streaming client/test double
        return response["message"]["content"]
    return _collect_stream(response)


class RunawayReplyError(ValueError):
    """The model got stuck emitting whitespace instead of finishing its JSON."""


RUNAWAY_WHITESPACE = 120


def _collect_stream(chunks) -> str:
    """Join a streamed reply, stopping early on whitespace runaway.

    Schema-constrained decoding sometimes writes valid JSON and then emits only
    newlines/spaces until the token cap (minutes wasted, unparseable result).
    Stopping as soon as the tail is pure whitespace turns that into a fast,
    retryable failure."""
    parts: list[str] = []
    trailing = 0
    for chunk in chunks:
        piece = chunk["message"]["content"] if isinstance(chunk, dict) else chunk.message.content
        piece = piece or ""
        parts.append(piece)
        trailing = trailing + len(piece) if not piece.strip() else len(piece) - len(piece.rstrip())
        if trailing >= RUNAWAY_WHITESPACE:
            text = "".join(parts).strip()
            # A finished object followed by padding is still a good answer.
            try:
                json.loads(_extract_json_object(text))
                close = getattr(chunks, "close", None)
                if close:
                    close()
                return text
            except (ValueError, json.JSONDecodeError):
                close = getattr(chunks, "close", None)
                if close:
                    close()
                raise RunawayReplyError("model reply degenerated into whitespace") from None
    return "".join(parts)


# Text replies (brief, metadata, chapters, titles) are well under ~1.5k tokens.
# A tight cap matters: constrained decoding occasionally runs away emitting
# whitespace, and at 8192 tokens that burns ~4 minutes before failing.
TEXT_NUM_PREDICT = 3072


def _call_ollama(model: str, prompt: str, *, schema: dict | None = None, temperature: float | None = None,
                 num_predict: int = DEFAULT_NUM_PREDICT) -> dict:
    for attempt in range(3):
        try:
            content = ollama_chat(model, [{"role": "user", "content": prompt}], schema=schema, temperature=temperature,
                                  num_predict=num_predict)
            break
        except RunawayReplyError:
            if attempt == 2:
                raise
    return json.loads(_extract_json_object(content))


def invoke(
    call: Callable[..., dict], model: str, prompt: str, *, schema: type[BaseModel] | dict | None = None,
    temperature: float | None = None,
    num_predict: int | None = None,
) -> dict:
    """Call a backend, passing the response schema/temperature only to callables that
    accept them (test doubles and older callables keep the plain (model, prompt) form)."""
    import inspect

    extra: dict = {}
    try:
        params = inspect.signature(call).parameters
    except (TypeError, ValueError):
        params = {}
    accepts_kwargs = any(p.kind is p.VAR_KEYWORD for p in params.values())
    if schema is not None and (accepts_kwargs or "schema" in params):
        extra["schema"] = schema if isinstance(schema, dict) else schema.model_json_schema()
    if temperature is not None and (accepts_kwargs or "temperature" in params):
        extra["temperature"] = temperature
    if num_predict is not None and (accepts_kwargs or "num_predict" in params):
        extra["num_predict"] = num_predict
    return call(model, prompt, **extra)


_JSON_FENCE_RE = re.compile(r"```(?:json)?\s*\n?(.*?)```", re.DOTALL | re.IGNORECASE)


def _balanced_json_spans(text: str) -> list[str]:
    """Every substring starting at a '{' and ending at its matching '}'."""
    spans = []
    for start, char in enumerate(text):
        if char != "{":
            continue
        depth = 0
        in_string = False
        escaped = False
        for end in range(start, len(text)):
            current = text[end]
            if in_string:
                if escaped:
                    escaped = False
                elif current == "\\":
                    escaped = True
                elif current == '"':
                    in_string = False
                continue
            if current == '"':
                in_string = True
            elif current == "{":
                depth += 1
            elif current == "}":
                depth -= 1
                if depth == 0:
                    spans.append(text[start : end + 1])
                    break
    return spans


def _extract_json_object(text: str) -> str:
    """Extract the largest valid JSON object from model output."""
    text = text.strip()
    best = None
    for source in [*_JSON_FENCE_RE.findall(text), text]:
        for candidate in _balanced_json_spans(source):
            try:
                json.loads(candidate)
            except ValueError:
                continue
            if best is None or len(candidate) > len(best):
                best = candidate
    return best if best is not None else text


def _load_mlx(model: str) -> tuple:
    """Load an MLX model, returning (kind, bundle)."""
    if model in _MLX_MODEL_CACHE:
        return _MLX_MODEL_CACHE[model]

    errors: dict[str, str] = {}
    kinds = ("vlm",) if _MLX_VLM_MODEL_RE.search(model) else ("lm",)
    for kind in kinds:
        package = "mlx_lm" if kind == "lm" else "mlx_vlm"
        if find_spec(package) is None:
            errors[kind] = f"not installed (No module named {package!r})"
            continue
        try:
            if kind == "lm":
                from mlx_lm import load

                bundle = load(model)
            else:
                from mlx_vlm import load as load_vlm

                bundle = load_vlm(model)
        except ModuleNotFoundError as exc:
            errors[kind] = f"not installed ({exc})"
            continue
        except ImportError as exc:
            errors[kind] = str(exc)
            break
        except Exception as exc:  # noqa: BLE001
            errors[kind] = str(exc)
            continue
        _MLX_MODEL_CACHE[model] = (kind, bundle)
        return (kind, bundle)

    detail = "; ".join(f"{kind}: {message}" for kind, message in errors.items())
    loader = "mlx-vlm" if kinds == ("vlm",) else "mlx-lm"
    raise RuntimeError(
        f"could not load {model!r} with {loader} ({detail}). "
        "Install MLX support with `pip install -e '.[mlx]'` and run on an Apple Silicon session with Metal access."
    )


def _generate_mlx_lm(bundle: tuple, prompt: str) -> str:
    from mlx_lm import generate

    mlx_model, tokenizer = bundle
    if getattr(tokenizer, "chat_template", None):
        formatted = tokenizer.apply_chat_template(
            [{"role": "user", "content": prompt}], tokenize=False, add_generation_prompt=True
        )
    else:
        formatted = prompt
    return generate(mlx_model, tokenizer, prompt=formatted, max_tokens=4096, verbose=False)


def _generate_mlx_vlm(bundle: tuple, prompt: str, images: list[str] | None = None) -> str:
    from mlx_vlm import generate
    from mlx_vlm.prompt_utils import apply_chat_template

    mlx_model, processor = bundle
    formatted = apply_chat_template(processor, mlx_model.config, prompt, num_images=len(images or []))
    result = generate(mlx_model, processor, formatted, image=images or None, max_tokens=4096, verbose=False)
    return result.text if hasattr(result, "text") else str(result)


def _call_mlx(model: str, prompt: str, **_ignored) -> dict:
    """Run a local Hugging Face model directly in-process via Apple's MLX framework."""
    kind, bundle = _load_mlx(model)
    text = _generate_mlx_vlm(bundle, prompt) if kind == "vlm" else _generate_mlx_lm(bundle, prompt)
    return json.loads(_extract_json_object(text))


def list_ollama_models() -> list[str]:
    import ollama

    response = ollama.list()
    models = response.get("models", []) if isinstance(response, dict) else response.models
    names = []
    for entry in models:
        name = entry.get("model") or entry.get("name") if isinstance(entry, dict) else getattr(entry, "model", None)
        if name:
            names.append(name)
    return sorted(names)


def list_mlx_models() -> list[str]:
    """List models already downloaded to the local Hugging Face cache."""
    try:
        from huggingface_hub import scan_cache_dir
    except ModuleNotFoundError as exc:
        raise RuntimeError("mlx-lm is not installed; run `pip install -e '.[mlx]'` (Apple Silicon only)") from exc
    cache_info = scan_cache_dir()
    return sorted(repo.repo_id for repo in cache_info.repos if repo.repo_type == "model")


def list_models(backend: str) -> list[str]:
    if backend == "ollama":
        return list_ollama_models()
    if backend == "mlx":
        return list_mlx_models()
    raise ValueError(f"unknown metadata backend {backend!r}; choose from: ollama, mlx")


def _backend_call(backend: str) -> Callable[[str, str], dict]:
    if backend == "ollama":
        return _call_ollama
    if backend == "mlx":
        return _call_mlx
    raise ValueError(f"unknown metadata backend {backend!r}; choose from: ollama, mlx")


def _timed_transcript(transcript: Transcript) -> str:
    return "\n".join(f"[{segment.start:.1f}-{segment.end:.1f}] {segment.text}" for segment in transcript.segments)


def _summarize_long_transcript(source: str, model: str, call: Callable[[str, str], dict]) -> str:
    """Compress long source while preserving both navigation and packaging evidence."""
    summaries: list[str] = []
    for start in range(0, len(source), SUMMARY_CHUNK_CHARS):
        chunk = source[start : start + SUMMARY_CHUNK_CHARS]
        data = call(
            model,
            "You are compressing a timestamped video transcript for later YouTube metadata and chapter generation.\n"
            "Use ONLY information present in the supplied transcript chunk.\n\n"
            "Return exactly one valid JSON object and nothing else.\n"
            "Schema: {\"summary\":\"...\"}\n\n"
            "Preserve compactly:\n"
            "- every meaningful topic transition and its exact timestamp\n"
            "- important names, entities, products, people and terminology\n"
            "- questions asked and problems being solved\n"
            "- claims, comparisons, demonstrations, evidence and examples\n"
            "- surprising or counter-intuitive points\n"
            "- recommendations, results and conclusions\n"
            "- anything that explains why a viewer would care\n"
            "Do not add interpretation that is not supported by the transcript.\n\n"
            f"TRANSCRIPT CHUNK:\n{chunk}",
        )
        summaries.append(str(data.get("summary", "")))
    return "\n".join(summaries)


def _brief_prompt(source: str, context: str | None) -> str:
    return f"""You are extracting a topic-neutral YouTube packaging brief from a video transcript.

The transcript is the factual source of truth. Do not invent anything. Creator context may explain audience/channel context but must not introduce claims about what happens in this video.

Return exactly one valid JSON object and nothing else.

SCHEMA
{{"core_topic":"...","video_type":"review|tutorial|comparison|story|experiment|news|opinion|interview|entertainment|other","viewer_intent":"search|browse|mixed","target_viewer":"...","primary_subjects":["..."],"viewer_problem":"...","viewer_payoff":"...","primary_claim":"...","result_or_conclusion":"...","surprising_points":["..."],"questions_answered":["..."],"stakes":"...","contrasts":["..."],"proof_points":["..."],"search_phrases":["..."],"visual_subjects":["..."],"must_not_imply":["..."]}}

RULES
- Extract the central subject and the strongest truthful viewer payoff.
- Classify video_type by what the video actually does, not by topic.
- viewer_intent is search when the viewer likely arrives with a specific question/task, browse when the appeal is primarily discovery/story/novelty, otherwise mixed.
- search_phrases are natural ways a viewer could describe THIS supported topic. They are terminology suggestions, not claims about actual search volume.
- surprising_points must genuinely be surprising, counter-intuitive or notable in the source; otherwise return [].
- result_or_conclusion must be empty if the source does not reach one.
- stakes should explain why the outcome matters, and may be empty.
- visual_subjects should name concrete people/objects/screens/scenes actually discussed or shown according to the transcript.
- must_not_imply should list tempting but unsupported conclusions or claims a title/thumbnail should avoid.
- Keep fields concise. Prefer empty strings/lists to invented material.

CREATOR CONTEXT
{context or '(none supplied)'}

SOURCE
{source}"""


def build_packaging_brief(
    transcript: Transcript,
    *,
    model: str | None,
    context: str | None = None,
    backend: str = "ollama",
    call: Callable[[str, str], dict] | None = None,
    source: str | None = None,
) -> PackagingBrief:
    """Build a reusable packaging brief. Safe to call independently; existing callers need not change."""
    if not model:
        return PackagingBrief(core_topic=_title_seed(transcript), primary_subjects=[_title_seed(transcript)])
    call = call or _backend_call(backend)
    source = source or _timed_transcript(transcript)
    if len(source) > MAX_SOURCE_CHARS:
        source = _summarize_long_transcript(source, model, call)
    try:
        return PackagingBrief.model_validate(invoke(call, model, _brief_prompt(source, context), schema=PackagingBrief, temperature=0.3, num_predict=TEXT_NUM_PREDICT))
    except (Exception, ValidationError):
        return PackagingBrief(core_topic=_title_seed(transcript), primary_subjects=[_title_seed(transcript)])


def _prompt(
    source: str,
    duration: float,
    context: str | None,
    brief: PackagingBrief | None = None,
    channel_name: str | None = None,
) -> str:
    brief_json = (brief or PackagingBrief()).model_dump_json(indent=2)
    channel_tag_rule = (
        f"\n- Include the channel name as one tag: {channel_name.strip()}."
        if channel_name and channel_name.strip()
        else ""
    )
    channel_hashtag_rule = (
        f"\n- Include one hashtag for the channel itself, derived from this channel name: {channel_name}."
        if channel_name and channel_name.strip()
        else ""
    )
    return f"""You are generating accurate YouTube publishing metadata.

The transcript/source below is the factual source of truth. The packaging brief is only a structured interpretation of that source. Never invent facts, products, specifications, people, claims, recommendations, results or topics.

Return exactly one valid JSON object and nothing else. Do not include markdown, reasoning or commentary.

SCHEMA
{{"titles":[{{"title":"...","reason":"..."}},{{"title":"...","reason":"..."}},{{"title":"...","reason":"..."}}],"description":"...","hashtags":["..."],"tags":["..."]}}

TITLE STRATEGY
Return exactly three meaningfully different title hypotheses:
1. SEARCH-LED: clearest useful subject + explicit payoff/answer. Optimise for a viewer who already wants this information.
2. BROWSE-LED: recognisable subject + honest curiosity/tension. Create an information gap without withholding the subject or using vague clickbait.
3. OUTCOME/STAKES-LED: emphasise the supported result, consequence, transformation, comparison or why-it-matters angle. If no result/stakes exist, use the strongest distinct benefit-led angle instead.

TITLE RULES
- Every title must accurately set expectations for the actual video.
- Prefer roughly 45-65 characters when clarity allows; 70 is a useful soft ceiling, not a target.
- Never exceed {YOUTUBE_TITLE_MAX} characters.
- Put the recognisable subject, entity or viewer value early where natural because titles may be truncated.
- Use concrete nouns and specific outcomes/questions over generic phrases.
- Do not keyword-stuff, repeat synonymous phrases, use ALL CAPS, or add unsupported superlatives.
- Avoid generic clickbait such as "You Won't Believe", "This Changes Everything", "Secret", "Shocking" unless the exact claim is substantively supported and useful.
- Do not completely spoil a browse-led question when genuine curiosity is part of the value, but never hide the topic itself.
- The three titles must test different viewer motivations, not merely reword one sentence.
- Each reason must begin with "Search-led:", "Browse-led:", or "Outcome-led:" respectively and explain the hypothesis in <=15 words.

DESCRIPTION RULES
- Write a unique, natural description of about 3-5 useful sentences.
- The first 1-2 sentences must stand alone in the collapsed preview: state what the video is about and the viewer payoff.
- Mention the primary subject/key phrase naturally near the beginning when supported.
- Then summarise the most useful specific areas, comparisons, demonstrations, results or conclusions actually covered.
- Use relevant terminology and synonyms naturally, never as a keyword list.
- Do not invent links, specifications, claims, recommendations, sponsors or calls to action.

HASHTAG RULES
- Return 5-8 hashtags: a mix of specific and general, never all of one kind.
- Include one hashtag for every specific named product, brand, model, or entity actually mentioned (from the packaging brief's primary_subjects when present) - do not omit these.
- Include 2-3 broader, general-interest tags for the video's overall category/niche (e.g. the wider genre, activity, or field this video belongs to) so viewers browsing that general topic can discover it - these should be genuinely applicable, not invented trends.
- Do not invent trends or claim search popularity.
- Avoid generic filler such as #YouTube, #Video, #Viral, #Trending.
- Each must start with # and contain no spaces or punctuation besides underscores.
- Do not repeat equivalent tags.{channel_hashtag_rule}

TAG RULES (YouTube Studio "Tags" field - separate from hashtags, never shown to viewers)
- Return 15-25 search tags that help YouTube understand and surface this video in search and suggested results.
- Tags are plain keyword phrases: no # symbol, no commas, lowercase is fine, 1-5 words each.
- Start with the most important: the exact primary keyword phrase a viewer would search for this video (usually close to the search-led title subject).
- Then include long-tail variations of how viewers would phrase a search for this content (use the packaging brief's search_phrases and questions_answered when present), e.g. "how to ...", "... review", "... vs ...", "... tutorial", "best ... for ..." only where they genuinely match the video.
- Include every specific named product, brand, model, person, place or entity actually mentioned in the source.
- Include a few broader category/niche tags for the wider topic area.
- Include common alternative names, abbreviations or synonyms for the main subject when real.
- Never include misleading or unrelated tags, competitor names that are not discussed, deliberate misspellings, or trending terms unrelated to the video.
- Do not repeat equivalent tags. Keep the full list under {YOUTUBE_TAGS_MAX_CHARS} characters in total.{channel_tag_rule}

VIDEO CONTEXT
Video duration: {duration:.1f} seconds.
Creator context: {context or '(none supplied)'}
Channel name: {channel_name.strip() if channel_name and channel_name.strip() else '(none supplied)'}

PACKAGING BRIEF
{brief_json}

SOURCE
{source}"""


def _chapters_prompt(source: str, duration: float, context: str | None, brief: PackagingBrief | None) -> str:
    low, high = chapter_count_range(duration)
    subjects = ", ".join((brief.primary_subjects if brief else []) or []) or "(none identified)"
    return f"""You are writing the chapter list (timestamps) for a YouTube video description.

The transcript/source below is the factual source of truth. Each line starts with [start-end] times in seconds.

Return exactly one valid JSON object and nothing else:
{{"chapters":[{{"start":0,"title":"Introduction"}},{{"start":95,"title":"..."}}]}}

TIMESTAMPS
- "start" is a number of seconds, copied from the transcript line where that section begins.
- The first chapter starts at 0. Sort by start time.
- Aim for {low}-{high} chapters for this {format_chapter_time(duration)} video, placed wherever the video genuinely moves to a new topic, step, product, test or segment.
- Cover the whole video: the final chapter should usually begin well into the last part of it, and no chapter should run longer than about {format_chapter_time(max_chapter_gap(duration))} unless the video truly stays on one topic.
- Every chapter must last at least {MIN_CHAPTER_SECONDS:.0f} seconds and the last one must start at least {MIN_CHAPTER_SECONDS:.0f} seconds before the end.

TITLES
Write each title like a heading in a table of contents: it names what that section is about, it is not something the presenter said.
- 2-6 words, Title Case, usually a noun phrase or "-ing" phrase: "Noise Gate Setup", "Wireless vs Wired Tone Test", "Recording Direct", "Battery Life and Charging", "Final Verdict".
- Name the actual subjects, products, steps or questions in that section; use the specific names from the source.
- Never copy or lightly rephrase a spoken sentence. Never start with I, You, We, So, And, Now, Okay, Here or It's, and never use first or second person.
- No trailing punctuation, emoji, numbering or timestamps inside titles. Every title must be different.
- Bad -> good: "So Now I Want to Turn Off" -> "Bypassing the Effects"; "You Can See Straight Away" -> "First Impressions"; "Hello and Welcome to Another" -> "Introduction"; "When I'm Playing Live, If I'm" -> "Using It Live".

VIDEO CONTEXT
Creator context: {context or '(none supplied)'}
Main subjects: {subjects}

SOURCE
{source}"""


def generate_chapters(
    transcript: Transcript,
    *,
    model: str | None,
    context: str | None = None,
    brief: PackagingBrief | None = None,
    backend: str = "ollama",
    call: Callable[[str, str], dict] | None = None,
    source: str | None = None,
) -> list[Chapter]:
    """Chapters get their own model call: folded into the big metadata JSON, they
    come last and smaller models often drop them entirely. Any failure falls back
    to keyword-titled chapters rather than losing the rest of the metadata."""
    if transcript.duration < MIN_CHAPTER_COUNT * MIN_CHAPTER_SECONDS:
        return []
    if not model:
        return fallback_chapters(transcript)
    call = call or _backend_call(backend)
    source = source or _timed_transcript(transcript)
    try:
        if len(source) > MAX_SOURCE_CHARS:
            source = _summarize_long_transcript(source, model, call)
        proposed = LLMChapters.model_validate(invoke(call, model, _chapters_prompt(source, transcript.duration, context, brief), schema=LLMChapters, temperature=0.3, num_predict=TEXT_NUM_PREDICT))
    except (Exception, ValidationError):
        return fallback_chapters(transcript)
    return normalize_chapters(proposed.chapters, transcript)


def _title_seed(transcript: Transcript) -> str:
    text = " ".join(segment.text for segment in transcript.segments[:6])
    text = re.sub(
        r"^(?:okay|right|so|well|hello|hi|hey|welcome)[,.!\s]+",
        "",
        text.strip(),
        flags=re.IGNORECASE,
    )
    sentence = re.split(r"[.!?]", text)[0].strip()
    words = sentence.split()[:10]
    return " ".join(words).strip(" ,.-") or "Untitled Video"


def _hashtag_seed(transcript: Transcript) -> list[str]:
    text = " ".join(segment.text for segment in transcript.segments[:16])
    words = re.findall(r"[A-Za-z][A-Za-z0-9']*", text)
    seen: dict[str, None] = {}
    for word in words:
        cleaned = word.strip("'").lower()
        if len(cleaned) < 4 or cleaned in STOPWORDS or not cleaned.isalpha():
            continue
        seen.setdefault(cleaned, None)
    return [f"#{word.capitalize()}" for word in list(seen)[: MAX_HASHTAGS - 1]]


def _tag_seed(transcript: Transcript, brief: PackagingBrief | None = None) -> list[str]:
    """Keyword-frequency tags for when no model is available: the opening subject
    phrase, then the transcript's most repeated two-word phrases and words."""
    candidates: list[str] = []
    if brief:
        candidates.extend(brief.primary_subjects)
        candidates.extend(brief.search_phrases)
    seed = _title_seed(transcript)
    # The opening line is only a useful tag when it's short enough to be a subject.
    if len(seed.split()) <= 4:
        candidates.append(seed)

    words = [
        word.strip("'").lower()
        for segment in transcript.segments
        for word in re.findall(r"[A-Za-z][A-Za-z0-9']*", segment.text)
    ]
    words = [word.replace("'", "") for word in words]
    keywords = [word for word in words if len(word) >= 4 and word not in FILLER_WORDS and word.isalpha()]
    word_counts = Counter(keywords)
    bigram_counts = Counter(
        f"{first} {second}"
        for first, second in zip(words, words[1:])
        if first in word_counts and second in word_counts and first != second
    )
    candidates.extend(phrase for phrase, count in bigram_counts.most_common(8) if count >= 2)
    candidates.extend(word for word, _count in word_counts.most_common(15))
    return candidates


def _trim_title(title: str, max_chars: int = YOUTUBE_TITLE_MAX) -> str:
    title = " ".join(title.strip().split())
    if len(title) <= max_chars:
        return title
    shortened = title[:max_chars].rsplit(" ", 1)[0].rstrip(" :;,-")
    return shortened or title[:max_chars]


def heuristic_metadata(
    transcript: Transcript, reason: str | None = None, *, channel_name: str | None = None
) -> PublishingMetadata:
    from youtube_ready.titles import generate_titles

    seed = _trim_title(_title_seed(transcript), PREFERRED_TITLE_MAX)
    opener = " ".join(segment.text.strip() for segment in transcript.segments[:4]).strip()
    description = opener[:600].rsplit(" ", 1)[0] if len(opener) > 600 else opener
    # No model: titles come from facts the transcript states (prices, periods,
    # comparisons, verdicts), scored and chosen per viewer motivation.
    titles, ranked = generate_titles(transcript, seed=seed)
    return PublishingMetadata(
        titles=titles,
        title_options=[TitleSuggestion(title=c.title, reason=f"{c.strategy}: {', '.join(c.notes[:2])}") for c in ranked[:9]],
        description=description or "A clear walkthrough of the topic covered in this video.",
        hashtags=_with_channel_hashtag(_hashtag_seed(transcript), channel_name),
        tags=_normalize_tags(_tag_seed(transcript), channel_name=channel_name),
        chapters=fallback_chapters(transcript),
        language=transcript.language,
        source="fallback" if reason else "heuristic",
        fallback_reason=reason,
    )


_HASHTAG_CLEAN_RE = re.compile(r"[^A-Za-z0-9_]")


def _normalize_hashtags(raw: list[str], *, max_tags: int = MAX_HASHTAGS) -> list[str]:
    tags: list[str] = []
    seen: set[str] = set()
    for item in raw:
        cleaned = _HASHTAG_CLEAN_RE.sub("", str(item).strip().lstrip("#"))
        if not cleaned:
            continue
        key = cleaned.lower()
        if key in seen:
            continue
        seen.add(key)
        tags.append(f"#{cleaned}")
        if len(tags) == max_tags:
            break
    return tags


_TAG_CLEAN_RE = re.compile(r"[<>,#\"]")


def _tags_length(tags: list[str]) -> int:
    """Character count as YouTube measures it: commas between tags, plus quotes
    around any tag containing a space."""
    return sum(len(tag) + (2 if " " in tag else 0) for tag in tags) + max(len(tags) - 1, 0)


def _normalize_tags(
    raw: list[str], *, channel_name: str | None = None, max_chars: int = YOUTUBE_TAGS_MAX_CHARS
) -> list[str]:
    """Clean model/heuristic tags into YouTube Studio's format, dropping duplicates
    and anything that would push the list past YouTube's total length limit. The
    channel name is always kept, since it's what ties uploads together in search."""
    channel = " ".join(_TAG_CLEAN_RE.sub(" ", channel_name or "").split())
    tags: list[str] = [channel] if channel else []
    seen: set[str] = {channel.lower()} if channel else set()
    for item in raw:
        cleaned = " ".join(_TAG_CLEAN_RE.sub(" ", str(item)).split())
        if not cleaned or len(cleaned) > MAX_TAG_CHARS:
            continue
        key = cleaned.lower()
        if key in seen:
            continue
        if _tags_length(tags + [cleaned]) > max_chars:
            continue
        seen.add(key)
        tags.append(cleaned)
    # Channel tag goes last so the most relevant topic tags lead the list.
    if channel:
        tags = tags[1:] + [channel]
    return tags


def _channel_hashtag(channel_name: str | None) -> str | None:
    if not channel_name or not channel_name.strip():
        return None
    cleaned = _HASHTAG_CLEAN_RE.sub("", channel_name.strip())
    return f"#{cleaned}" if cleaned else None


def _with_channel_hashtag(hashtags: list[str], channel_name: str | None) -> list[str]:
    """Guarantee the channel's own hashtag is present, since a model may forget it
    even when asked; trims the lowest-priority generated tag rather than the
    channel tag if we're already at the cap."""
    channel_tag = _channel_hashtag(channel_name)
    if not channel_tag or channel_tag.lower() in {tag.lower() for tag in hashtags}:
        return hashtags
    combined = hashtags[: MAX_HASHTAGS - 1] + [channel_tag]
    return combined


def generate_metadata(
    transcript: Transcript,
    *,
    model: str | None,
    context: str | None = None,
    backend: str = "ollama",
    call: Callable[[str, str], dict] | None = None,
    channel_name: str | None = None,
) -> PublishingMetadata:
    call = call or _backend_call(backend)
    if not model:
        metadata = heuristic_metadata(transcript, channel_name=channel_name)
    else:
        try:
            source = _timed_transcript(transcript)
            if len(source) > MAX_SOURCE_CHARS:
                source = _summarize_long_transcript(source, model, call)

            brief = build_packaging_brief(
                transcript,
                model=model,
                context=context,
                backend=backend,
                call=call,
                source=source,
            )
            from youtube_ready.titles import generate_titles

            # Small local models occasionally return a thin or malformed reply;
            # one retry is far cheaper than discarding a whole long video's AI output.
            last_error: Exception | None = None
            for _attempt in range(3):
                try:
                    generated = LLMMetadata.model_validate(
                        invoke(call, model, _prompt(source, transcript.duration, context, brief, channel_name), schema=_metadata_schema(), temperature=0.5, num_predict=TEXT_NUM_PREDICT)
                    )
                    first_pass = [
                        TitleSuggestion(title=_trim_title(item.title), reason=item.reason.strip())
                        for item in generated.titles[:3]
                        if item.title.strip()
                    ]
                    # A dedicated title pass: more candidates grounded in transcript facts,
                    # scored and picked per motivation; the first-pass titles compete too.
                    titles, ranked = generate_titles(
                        transcript, brief=brief, model=model, call=call, source=source, extra=first_pass,
                        seed=_trim_title(_title_seed(transcript), PREFERRED_TITLE_MAX),
                    )
                    if len(titles) < 2:
                        raise ValueError("metadata model returned too little usable content")
                    if not generated.description.strip() and _attempt < 2:
                        raise ValueError("metadata model returned an empty description")
                    break
                except (Exception, ValidationError) as exc:  # noqa: PERF203
                    last_error = exc
            else:
                raise last_error or ValueError("metadata model returned no usable content")
            title_options = [TitleSuggestion(title=c.title, reason=f"{c.strategy}: {', '.join(c.notes[:2])}") for c in ranked[:9]]
            hashtags = _with_channel_hashtag(_normalize_hashtags(generated.hashtags), channel_name)
            # A model that forgets tags (or returns very few) shouldn't sink the whole
            # package: top up from the brief's search phrases and transcript keywords.
            raw_tags = list(generated.tags)
            if len(raw_tags) < MIN_MODEL_TAGS:
                raw_tags += _tag_seed(transcript, brief)
            tags = _normalize_tags(raw_tags, channel_name=channel_name)
            metadata = PublishingMetadata(
                titles=titles,
                title_options=title_options,
                # A still-empty description after the retry costs only that field.
                description=generated.description.strip()
                or heuristic_metadata(transcript, channel_name=channel_name).description,
                hashtags=hashtags,
                tags=tags,
                chapters=generate_chapters(
                    transcript, model=model, context=context, brief=brief, call=call, source=source
                ),
                language=transcript.language,
                source="llm",
                model=model,
                backend=backend,
                packaging_brief=brief,
            )
        except (Exception, ValidationError) as exc:
            metadata = heuristic_metadata(
                transcript, reason=f"Local metadata model unavailable or invalid: {exc}", channel_name=channel_name
            )
            metadata.model = model
            metadata.backend = backend

    if not metadata.chapters:
        metadata.chapters_note = "This video is too short to satisfy YouTube's three-chapter, 10-second minimum rules."
    return metadata
