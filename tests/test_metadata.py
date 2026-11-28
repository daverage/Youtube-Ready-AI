import sys
import types

from youtube_ready.chapters import chapters_are_valid
from youtube_ready import metadata
from youtube_ready.metadata import generate_metadata, heuristic_metadata
from youtube_ready.models import Transcript, TranscriptSegment


def sample_transcript() -> Transcript:
    return Transcript(
        language="en",
        duration=120,
        segments=[
            TranscriptSegment(start=0, end=20, text="How to record better guitar audio."),
            TranscriptSegment(start=40, end=60, text="First set the input gain."),
            TranscriptSegment(start=80, end=110, text="Now compare the final recording."),
        ],
    )


def test_llm_metadata_is_validated_and_normalized():
    def fake_call(_model: str, _prompt: str) -> dict:
        return {
            "titles": [
                {"title": "Better Guitar Audio", "reason": "Clear benefit"},
                {"title": "Set Guitar Gain Correctly", "reason": "Specific"},
                {"title": "Record Cleaner Guitar", "reason": "Accurate"},
            ],
            "description": "Learn how to set gain and record cleaner guitar audio.",
            "hashtags": ["#GuitarRecording", "#guitar recording!", "#GuitarRecording", "Gain"],
            "chapters": [
                {"start": 0, "title": "Overview"},
                {"start": 40, "title": "Set input gain"},
                {"start": 80, "title": "Final comparison"},
            ],
        }

    result = generate_metadata(sample_transcript(), model="local-model", call=fake_call)
    assert result.source == "llm"
    assert len(result.titles) == 3
    assert chapters_are_valid(result.chapters, 120)
    # duplicates (case/punctuation-insensitive) are collapsed and tags are normalized to '#Word' form
    assert result.hashtags == ["#GuitarRecording", "#Gain"]
    # the packaging brief built alongside metadata is persisted for thumbnail generation to reuse
    assert result.packaging_brief is not None


def test_heuristic_metadata_includes_hashtags():
    result = heuristic_metadata(sample_transcript())
    assert result.hashtags
    assert all(tag.startswith("#") for tag in result.hashtags)


def test_metadata_falls_back_if_local_model_fails():
    def fail(_model: str, _prompt: str) -> dict:
        raise ConnectionError("offline")

    result = generate_metadata(sample_transcript(), model="local-model", call=fail)
    assert result.source == "fallback"
    assert result.fallback_reason
    assert chapters_are_valid(result.chapters, 120)


def test_mlx_loader_routes_gemma_model_to_vlm_without_importing_lm(monkeypatch):
    metadata._MLX_MODEL_CACHE.clear()
    used = []
    vlm_module = types.ModuleType("mlx_vlm")
    vlm_module.load = lambda model: used.append(model) or ("model", "processor")

    def fake_find_spec(name):
        if name == "mlx_vlm":
            return object()
        if name == "mlx_lm":
            raise AssertionError("mlx_lm should not be checked for a Gemma VLM model")
        return None

    monkeypatch.setattr(metadata, "find_spec", fake_find_spec)
    monkeypatch.setitem(sys.modules, "mlx_vlm", vlm_module)

    kind, bundle = metadata._load_mlx("mlx-community/gemma-4-e4b-it-4bit")

    assert kind == "vlm"
    assert bundle == ("model", "processor")
    assert used == ["mlx-community/gemma-4-e4b-it-4bit"]


def test_mlx_loader_reports_missing_selected_loader(monkeypatch):
    metadata._MLX_MODEL_CACHE.clear()
    monkeypatch.setattr(metadata, "find_spec", lambda _name: None)

    try:
        metadata._load_mlx("mlx-community/gemma-4-e4b-it-4bit")
    except RuntimeError as exc:
        message = str(exc)
    else:
        raise AssertionError("expected missing mlx-vlm to raise")

    assert "with mlx-vlm" in message
    assert "pip install -e '.[mlx]'" in message


def test_call_ollama_extracts_json_wrapped_in_prose_or_fences(monkeypatch):
    # Some local models wrap the JSON in markdown fences or a little commentary
    # even when asked for format="json" — _call_ollama used to hand the raw
    # text straight to json.loads and blow up on this instead of extracting
    # the actual object, forcing an unnecessary heuristic fallback.
    captured_options = {}

    class FakeOllama:
        @staticmethod
        def chat(*, model, messages, format, options=None, **_kwargs):
            captured_options.update(options or {})
            return {"message": {"content": "Sure, here you go:\n```json\n{\"titles\": []}\n```\nHope that helps!"}}

    monkeypatch.setitem(sys.modules, "ollama", FakeOllama)

    result = metadata._call_ollama("local-model", "prompt")

    assert result == {"titles": []}
    # Also guards against truncated-JSON failures by asking for enough tokens.
    assert captured_options.get("num_predict", 0) >= 2048


def test_ollama_chat_sizes_context_disables_thinking_and_passes_schema(monkeypatch):
    calls = []

    class FakeOllama:
        @staticmethod
        def chat(**kwargs):
            calls.append(kwargs)
            return {"message": {"content": '{"chapters": []}'}}

    monkeypatch.setitem(sys.modules, "ollama", FakeOllama)
    long_prompt = "x" * 40_000  # ~13k tokens: far past Ollama's small default window
    metadata.invoke(metadata._call_ollama, "m", long_prompt, schema=metadata.LLMChapters, temperature=0.3)

    sent = calls[0]
    assert sent["think"] is False
    assert sent["options"]["num_ctx"] >= 40_000 // 3 + sent["options"]["num_predict"]
    assert sent["options"]["temperature"] == 0.3
    assert sent["format"]["title"] == "LLMChapters"
    assert sent["keep_alive"]


def test_ollama_chat_retries_without_think_for_servers_that_reject_it(monkeypatch):
    calls = []

    class FakeOllama:
        @staticmethod
        def chat(**kwargs):
            calls.append(kwargs)
            if "think" in kwargs:
                raise RuntimeError('"m" does not support thinking')
            return {"message": {"content": "{}"}}

    monkeypatch.setitem(sys.modules, "ollama", FakeOllama)
    assert metadata.ollama_chat("m", [{"role": "user", "content": "hi"}]) == "{}"
    assert "think" not in calls[-1]


def test_invoke_keeps_plain_two_argument_callables_working():
    assert metadata.invoke(lambda model, prompt: {"ok": prompt}, "m", "p", schema=metadata.LLMChapters) == {"ok": "p"}


def test_context_window_buckets():
    assert metadata.context_window_for(100) == 16384 or metadata.context_window_for(100) == 8192
    assert metadata.context_window_for(10**7) == metadata.CONTEXT_BUCKETS[-1]


def test_llm_tags_are_cleaned_deduped_and_kept_out_of_hashtags():
    model_tags = [f"guitar recording tip {index}" for index in range(12)]

    def fake_call(_model: str, _prompt: str) -> dict:
        return {
            "titles": [
                {"title": "Better Guitar Audio", "reason": "Search-led: clear"},
                {"title": "Set Guitar Gain Correctly", "reason": "Browse-led: specific"},
            ],
            "description": "Learn how to set gain and record cleaner guitar audio.",
            "hashtags": ["#GuitarRecording"],
            "tags": ["#Guitar Recording", "guitar recording", "input, gain", "<b>"] + model_tags,
            "chapters": [],
        }

    result = generate_metadata(sample_transcript(), model="local-model", call=fake_call, channel_name="Strum Lab")
    assert result.tags[0] == "Guitar Recording"
    assert "input gain" in result.tags
    assert all("#" not in tag and "," not in tag and "<" not in tag for tag in result.tags)
    assert len({tag.lower() for tag in result.tags}) == len(result.tags)
    assert result.tags[-1] == "Strum Lab"
    assert result.hashtags[0] == "#GuitarRecording"


def test_tags_respect_youtube_total_length_limit():
    long_tags = [f"a fairly long descriptive search phrase number {index}" for index in range(40)]
    tags = metadata._normalize_tags(long_tags, channel_name="My Channel")
    assert metadata._tags_length(tags) <= metadata.YOUTUBE_TAGS_MAX_CHARS
    assert "My Channel" in tags


def test_heuristic_metadata_includes_tags():
    result = heuristic_metadata(sample_transcript())
    assert result.tags
    assert all(not tag.startswith("#") for tag in result.tags)


def test_model_with_too_few_tags_is_topped_up_from_transcript():
    def fake_call(_model: str, prompt: str) -> dict:
        if prompt.startswith("You are extracting a topic-neutral YouTube packaging brief"):
            return {"core_topic": "guitar recording", "search_phrases": ["how to record guitar"]}
        return {
            "titles": [
                {"title": "Better Guitar Audio", "reason": "Search-led: clear"},
                {"title": "Set Guitar Gain Correctly", "reason": "Browse-led: specific"},
            ],
            "description": "Learn how to set gain.",
            "hashtags": [],
            "tags": ["guitar recording"],
            "chapters": [],
        }

    result = generate_metadata(sample_transcript(), model="local-model", call=fake_call)
    assert result.tags[0] == "guitar recording"
    assert "how to record guitar" in result.tags
    assert len(result.tags) > 1


def test_chapters_come_from_a_dedicated_call_when_metadata_omits_them():
    prompts: list[str] = []

    def fake_call(_model: str, prompt: str) -> dict:
        prompts.append(prompt)
        if prompt.startswith("You are writing the chapter list"):
            return {
                "chapters": [
                    {"start": 0, "title": "Guitar Recording Basics"},
                    {"start": "0:40", "title": "Setting Input Gain"},
                    {"start": 80, "title": "Final Comparison"},
                ]
            }
        return {
            "titles": [
                {"title": "Better Guitar Audio", "reason": "Search-led: clear"},
                {"title": "Set Guitar Gain Correctly", "reason": "Browse-led: specific"},
            ],
            "description": "Learn how to set gain and record cleaner guitar audio.",
            "hashtags": [],
            "tags": [],
        }

    result = generate_metadata(sample_transcript(), model="local-model", call=fake_call)
    assert result.source == "llm"
    assert [chapter.title for chapter in result.chapters] == [
        "Guitar Recording Basics",
        "Setting Input Gain",
        "Final Comparison",
    ]
    assert result.chapters[1].start == 40
    assert any(prompt.startswith("You are writing the chapter list") for prompt in prompts)


def test_failed_chapter_call_does_not_discard_other_metadata():
    def fake_call(_model: str, prompt: str) -> dict:
        if prompt.startswith("You are writing the chapter list"):
            raise RuntimeError("model timed out")
        return {
            "titles": [
                {"title": "Better Guitar Audio", "reason": "Search-led: clear"},
                {"title": "Set Guitar Gain Correctly", "reason": "Browse-led: specific"},
            ],
            "description": "Learn how to set gain.",
        }

    result = generate_metadata(sample_transcript(), model="local-model", call=fake_call)
    assert result.source == "llm"
    # The model's titles compete with fact-based candidates; a model title wins here.
    assert {"Better Guitar Audio", "Set Guitar Gain Correctly"} & {t.title for t in result.titles}
    assert chapters_are_valid(result.chapters, 120)


def test_title_generator_uses_transcript_facts_and_rejects_bad_titles():
    from youtube_ready.models import PackagingBrief, Transcript, TranscriptSegment
    from youtube_ready.titles import Candidate, extract_title_facts, generate_titles, score_candidate

    transcript = Transcript(duration=300, segments=[
        TranscriptSegment(start=0, end=6, text="This is the Enya Inspire Pro AL and I've been using it for three months."),
        TranscriptSegment(start=6, end=12, text="It costs $999, which is a lot, so is the Enya Inspire Pro AL worth it?"),
        TranscriptSegment(start=12, end=18, text="Honestly the built-in speaker is better than I expected. It has 24 frets."),
    ])
    brief = PackagingBrief(core_topic="Enya Inspire Pro AL review", video_type="review", primary_subjects=["Enya Inspire Pro AL"])
    facts = extract_title_facts(transcript, brief)
    assert facts.prices == ["$999"] and facts.periods == ["3 Months"] and "24 frets" in [s.lower() for s in facts.specs]
    titles, ranked = generate_titles(transcript, brief=brief)
    assert len(titles) == 3 and [t.reason.split(":")[0] for t in titles] == ["Search-led", "Browse-led", "Outcome-led"]
    assert any("$999" in t.title or "3 Months" in t.title for t in titles), "uses concrete stakes the creator said"
    assert all(len(t.title) <= 75 for t in titles)
    assert all(t.title.startswith("Enya") or "Enya" in t.title[:40] for t in titles[:1]), "subject first for search"
    # Clickbait and unsupported claims are pushed down.
    bait = score_candidate(Candidate("You Won't Believe This Shocking Guitar", "browse", "model"), facts, "guitar", brief, [])
    invented = score_candidate(Candidate("Enya Beats Fender Stratocaster in Blind Test", "outcome", "model"), facts,
                               " ".join(s.text for s in transcript.segments), brief, [])
    good = next(c for c in ranked if "$999" in c.title)
    assert bait.score < good.score and invented.score < good.score and "may not be supported by the video" in invented.notes


def test_thin_metadata_reply_is_retried_once_before_falling_back():
    from youtube_ready.models import Transcript, TranscriptSegment

    transcript = Transcript(
        language="en",
        duration=600,
        segments=[TranscriptSegment(start=i * 20, end=i * 20 + 15, text=f"The Enya Inspire Pro AL smart guitar part {i} looper speaker carbon.") for i in range(30)],
    )
    attempts = {"metadata": 0}

    def call(model, prompt, **kwargs):
        title = (kwargs.get("schema") or {}).get("title")
        if title == "LLMMetadata":
            attempts["metadata"] += 1
            if attempts["metadata"] == 1:
                return {"titles": [], "description": ""}  # thin first reply
            return {
                "titles": [{"title": "Enya Inspire Pro AL Review: Smart Guitar Tested", "reason": "search"},
                           {"title": "Is the Enya Inspire Pro AL Worth It?", "reason": "browse"},
                           {"title": "Enya Inspire Pro AL: Great for Rehearsal", "reason": "outcome"}],
                "description": "A full review of the Enya Inspire Pro AL.",
                "hashtags": ["#Enya"], "tags": ["enya inspire pro al"],
            }
        return {}

    result = metadata.generate_metadata(transcript, model="m", call=call)
    assert attempts["metadata"] == 2
    assert result.source == "llm"


def test_empty_description_twice_keeps_ai_titles_and_fills_description_from_rules():
    from youtube_ready.models import Transcript, TranscriptSegment

    transcript = Transcript(
        language="en",
        duration=600,
        segments=[TranscriptSegment(start=i * 20, end=i * 20 + 15, text=f"The Enya Inspire Pro AL smart guitar part {i} looper speaker carbon.") for i in range(30)],
    )
    seen_schema = {}

    def call(model, prompt, **kwargs):
        schema = kwargs.get("schema") or {}
        if schema.get("title") == "LLMMetadata":
            seen_schema.update(schema)
            return {
                "titles": [{"title": "Enya Inspire Pro AL Review: Smart Guitar Tested", "reason": "search"},
                           {"title": "Is the Enya Inspire Pro AL Worth It?", "reason": "browse"},
                           {"title": "Enya Inspire Pro AL: Great for Rehearsal", "reason": "outcome"}],
                "description": "", "hashtags": ["#Enya"], "tags": ["enya inspire pro al"],
            }
        return {}

    result = metadata.generate_metadata(transcript, model="m", call=call)
    assert result.source == "llm"
    assert result.description.strip()
    assert seen_schema["properties"]["description"]["minLength"] >= 1
    assert "description" in seen_schema["required"]


def test_whitespace_runaway_is_cut_short_and_retried(monkeypatch):
    calls = []

    class FakeOllama:
        @staticmethod
        def chat(**kwargs):
            calls.append(kwargs)
            if len(calls) == 1:
                # valid start, then endless padding instead of closing the object
                return iter([{"message": {"content": '{"titles": [{"title": "A"'}}]
                            + [{"message": {"content": "\n  "}}] * 10_000)
            return iter([{"message": {"content": '{"chapters": []}'}}])

    monkeypatch.setitem(sys.modules, "ollama", FakeOllama)
    assert metadata._call_ollama("m", "p") == {"chapters": []}
    assert len(calls) == 2 and calls[0]["stream"] is True


def test_finished_json_followed_by_padding_is_kept():
    chunks = [{"message": {"content": '{"ok": true}'}}] + [{"message": {"content": "\n"}}] * 500
    assert metadata._collect_stream(iter(chunks)) == '{"ok": true}'
