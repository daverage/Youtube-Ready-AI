from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator


def _drop_none_fields(data):
    """Local models (mlx-vlm, small Ollama vision models) sometimes emit an
    explicit JSON null for a field the schema describes as a string/list rather
    than omitting it. Pydantic treats a present `None` as a real value, not a
    missing one, so it fails strict str/list fields instead of falling back to
    the field's default. Drop None entries before validation so those defaults
    apply, the same as if the model had omitted the key."""
    if isinstance(data, dict):
        return {key: value for key, value in data.items() if value is not None}
    return data


class Word(BaseModel):
    start: float
    end: float
    text: str


class TranscriptSegment(BaseModel):
    start: float
    end: float
    text: str
    words: list[Word] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_times(self) -> "TranscriptSegment":
        if self.start < 0 or self.end <= self.start:
            raise ValueError("transcript segment must have non-negative, increasing timestamps")
        return self


class Transcript(BaseModel):
    language: str | None = None
    duration: float = 0.0
    segments: list[TranscriptSegment] = Field(default_factory=list)


class Chapter(BaseModel):
    start: float
    title: str

    @field_validator("start", mode="before")
    @classmethod
    def _parse_clock_time(cls, value):
        """Models often answer "3:05" / "1:02:30" instead of seconds; accept both."""
        if isinstance(value, str) and ":" in value:
            parts = value.strip().split(":")
            if all(part.strip().replace(".", "", 1).isdigit() for part in parts):
                seconds = 0.0
                for part in parts:
                    seconds = seconds * 60 + float(part)
                return seconds
        return value


class TitleSuggestion(BaseModel):
    title: str
    reason: str = ""


class PackagingBrief(BaseModel):
    """Compact, topic-neutral representation of what makes this video worth watching.

    This is intentionally separate from the final metadata. The transcript remains the
    factual source of truth; the brief simply makes the useful packaging signals explicit
    before a smaller local model has to write titles/descriptions/thumbnails. It is
    persisted alongside the metadata so thumbnail generation can reuse the same evidence
    instead of re-deriving it (and disagreeing with the titles it should complement).
    """

    core_topic: str = ""
    video_type: str = "other"
    viewer_intent: str = "mixed"
    target_viewer: str = ""
    primary_subjects: list[str] = Field(default_factory=list)
    viewer_problem: str = ""
    viewer_payoff: str = ""
    primary_claim: str = ""
    result_or_conclusion: str = ""
    surprising_points: list[str] = Field(default_factory=list)
    questions_answered: list[str] = Field(default_factory=list)
    stakes: str = ""
    contrasts: list[str] = Field(default_factory=list)
    proof_points: list[str] = Field(default_factory=list)
    search_phrases: list[str] = Field(default_factory=list)
    visual_subjects: list[str] = Field(default_factory=list)
    must_not_imply: list[str] = Field(default_factory=list)


class PublishingMetadata(BaseModel):
    titles: list[TitleSuggestion] = Field(default_factory=list)
    # Further ranked title candidates (best first), for choosing an alternative.
    title_options: list[TitleSuggestion] = Field(default_factory=list)
    description: str = ""
    hashtags: list[str] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    chapters: list[Chapter] = Field(default_factory=list)
    language: str | None = None
    source: str = "heuristic"
    model: str | None = None
    backend: str | None = None
    fallback_reason: str | None = None
    chapters_note: str | None = None
    packaging_brief: PackagingBrief | None = None


class ThumbnailFrame(BaseModel):
    timestamp: float
    path: str
    preview_path: str | None = None
    width: int = 0
    height: int = 0
    sharpness: float = 0.0
    has_face: bool = False
    face_take_score: float = 0.0
    # Heuristic evidence, not a claim of verified eye contact.
    eyes_visible: bool = False
    has_smile: bool = False
    is_duplicate: bool = False
    negative_space_score: float = 0.0
    source: str = "scene"  # scene | even | chapter | conclusion


class ThumbnailIdea(BaseModel):
    concept: str
    overlay_text: str
    visual_description: str = ""
    frame_timestamp: float | None = None
    frame_path: str | None = None
    image_prompt: str = ""


class ThumbnailPackage(BaseModel):
    frames: list[ThumbnailFrame] = Field(default_factory=list)
    ideas: list[ThumbnailIdea] = Field(default_factory=list)
    source: str = "heuristic"
    model: str | None = None
    backend: str | None = None
    fallback_reason: str | None = None


class CropBox(BaseModel):
    """Normalized (0-1) crop region within the source frame. The identity box
    (0,0,1,1) means "no explicit crop chosen"; the renderer computes an
    automatic 16:9 center-crop around the focal point in that case."""

    x: float = 0.0
    y: float = 0.0
    width: float = 1.0
    height: float = 1.0


class TextLayout(BaseModel):
    position: str = "bottom"  # top | bottom | center
    align: str = "center"  # left | center | right
    style: str = "bold-outline"
    safe_margin: float = 0.06


class UploadedThumbnailAsset(BaseModel):
    path: str
    role: str = "other"
    original_filename: str = ""
    reason: str = ""
    width: int = 0
    height: int = 0


class AssetRecommendation(BaseModel):
    type: str = ""
    priority: str = "medium"  # high | medium | low
    reason: str = ""

    @model_validator(mode="before")
    @classmethod
    def _drop_nulls(cls, data):
        return _drop_none_fields(data)


class ThumbnailDiagnosticScores(BaseModel):
    subject_clarity: float = 0.0
    visual_hierarchy: float = 0.0
    product_prominence: float = 0.0
    human_prominence: float = 0.0
    background_clutter: float = 0.0
    text_readability: float = 0.0
    negative_space: float = 0.0
    mobile_legibility: float = 0.0
    authenticity: float = 1.0
    curiosity_or_value: float = 0.0
    thumbnail_potential: float = 0.0


class ThumbnailAssessment(BaseModel):
    @model_validator(mode="before")
    @classmethod
    def _drop_nulls(cls, data):
        return _drop_none_fields(data)

    frame_quality: str = "unknown"
    subject_clarity: str = "unknown"
    product_visibility: str = "unknown"
    person_visibility: str = "unknown"
    background_clutter: str = "unknown"
    negative_space: str = "unknown"
    text_readability_potential: str = "unknown"
    cutout_potential: str = "unknown"
    strengths: list[str] = Field(default_factory=list)
    weaknesses: list[str] = Field(default_factory=list)
    missing_assets: list[str] = Field(default_factory=list)
    recommended_uploads: list[AssetRecommendation] = Field(default_factory=list)
    highest_value_change: str = ""
    scores: ThumbnailDiagnosticScores = Field(default_factory=ThumbnailDiagnosticScores)


class ThumbnailCompositionPlan(BaseModel):
    @model_validator(mode="before")
    @classmethod
    def _drop_nulls(cls, data):
        return _drop_none_fields(data)

    strategy: str = "search"
    primary_subject: str = ""
    secondary_subject: str = ""
    visual_anchor: str = ""
    secondary_anchor: str = ""
    layout: str = "single_frame"
    crop_instruction: str = ""
    background_treatment: str = ""
    product_scale: str = "natural"
    person_scale: str = "natural"
    overlay_text: str = ""
    text_position: str = "bottom"
    text_treatment: str = "large_bold_high_contrast"
    remove_or_suppress: list[str] = Field(default_factory=list)
    supporting_asset_roles: list[str] = Field(default_factory=list)


class ThumbnailAdvice(BaseModel):
    @model_validator(mode="before")
    @classmethod
    def _drop_nulls(cls, data):
        return _drop_none_fields(data)

    overall: str = ""
    strengths: list[str] = Field(default_factory=list)
    weaknesses: list[str] = Field(default_factory=list)
    recommended_uploads: list[AssetRecommendation] = Field(default_factory=list)
    highest_value_change: str = ""


class ThumbnailRegion(BaseModel):
    """A bounded rectangle in normalized canvas/source coordinates."""

    x: float = Field(default=0.0, ge=0, le=1)
    y: float = Field(default=0.0, ge=0, le=1)
    width: float = Field(default=1.0, gt=0, le=1)
    height: float = Field(default=1.0, gt=0, le=1)

    @model_validator(mode="after")
    def _inside_canvas(self):
        if self.x + self.width > 1.00001 or self.y + self.height > 1.00001:
            raise ValueError("region must fit inside the image")
        return self


class ImageAdjustments(BaseModel):
    """Non-destructive image controls; defaults leave pixels unchanged."""
    brightness: float = Field(default=1, ge=0, le=2)
    contrast: float = Field(default=1, ge=0, le=2)
    saturation: float = Field(default=1, ge=0, le=2)
    warmth: float = Field(default=0, ge=-1, le=1)
    tint: float = Field(default=0, ge=-1, le=1)
    sharpness: float = Field(default=1, ge=0, le=3)
    colorize: str = Field(default="#8055dd", pattern=r"^#[0-9a-fA-F]{6}$")
    colorize_amount: float = Field(default=0, ge=0, le=1)


class ShadowStyle(BaseModel):
    """Drop shadow settings. ``None`` distance/blur = scale automatically with the element."""

    color: str = Field(default="#000000", pattern=r"^#[0-9a-fA-F]{6}$")
    opacity: float = Field(default=.75, ge=0, le=1)
    blur: float | None = Field(default=None, ge=0, le=60)       # px on the 1280x720 canvas
    distance: float | None = Field(default=None, ge=0, le=80)   # px
    angle: float = Field(default=55, ge=-180, le=180)           # degrees; 0 = right, 90 = down


class GlowStyle(BaseModel):
    """Soft halo around an element. Empty colour = the design's glow colour/accent."""

    color: str = Field(default="", pattern=r"^(#[0-9a-fA-F]{6})?$")
    size: float = Field(default=22, ge=2, le=80)       # blur radius, px
    strength: float = Field(default=1.0, ge=.2, le=3)  # >1 makes a denser halo


class ThumbnailLayer(BaseModel):
    layer_id: str
    source_key: str  # "frame" or the basename of an uploaded asset; never a path
    role: str = "product"
    bounds: ThumbnailRegion = Field(default_factory=ThumbnailRegion)
    backdrop_bounds: ThumbnailRegion | None = None
    source_crop: ThumbnailRegion = Field(default_factory=ThumbnailRegion)
    fit: Literal["contain", "cover"] = "contain"
    adjustments: ImageAdjustments = Field(default_factory=ImageAdjustments)
    cutout: bool = True
    visible: bool = True
    outline: bool = False
    # Universal effects, available on every image layer.
    opacity: float = Field(default=1.0, ge=0, le=1)
    shadow: bool = False
    glow: bool = False
    shadow_style: ShadowStyle = Field(default_factory=ShadowStyle)
    glow_style: GlowStyle = Field(default_factory=GlowStyle)
    rotation: float = Field(default=0, ge=-45, le=45)  # degrees, + = counter-clockwise
    name: str = Field(default="", max_length=40)  # creator's label in the Layers panel
    locked: bool = False  # locked layers can't be selected or moved on the canvas


class ThumbnailDesign(BaseModel):
    """Executable layout. The order of layers is their back-to-front order."""

    preset: str = "natural"
    concept: str = "Natural photograph"
    hypothesis: str = "Let the source photograph communicate the subject."
    background: str = "#151923"
    accent: str = "#ffdb45"
    text_color: str = "#ffffff"
    text_bounds: ThumbnailRegion = Field(default_factory=lambda: ThumbnailRegion(x=.05, y=.06, width=.42, height=.36))
    text_font: str = ""
    text_outline_color: str = Field(default="#07090d", pattern=r"^#[0-9a-fA-F]{6}$")
    text_outline_width: int | None = Field(default=None, ge=0, le=24)
    text_panel_color: str = Field(default="#000000", pattern=r"^#[0-9a-fA-F]{6}$")
    text_accent_first_line: bool | None = None
    text_line_spacing: float = Field(default=1.18, ge=.8, le=2)
    text_align: Literal["left", "center", "right"] = "left"
    text_scale: float = Field(default=1.0, ge=.6, le=1.5)
    background_mode: Literal["solid", "photo", "blur", "library"] = "photo"
    # Library background (filename inside the session's thumbnails/backgrounds).
    background_library: str = Field(default="", max_length=120)
    library_blur: float = Field(default=0, ge=0, le=40)
    blur_radius: float = Field(default=18, ge=0, le=40)
    background_brightness: float = Field(default=.55, ge=.15, le=1)
    subject_outline: bool = False
    outline_color: str = "#ffffff"
    outline_width: int = Field(default=5, ge=1, le=16)
    glow_color: str = Field(default="", pattern=r"^(#[0-9a-fA-F]{6})?$")  # "" = use the accent
    layers: list[ThumbnailLayer] = Field(default_factory=list, max_length=8)
    protected_regions: list[ThumbnailRegion] = Field(default_factory=list, max_length=16)
    reference_key: str | None = None
    reference_style: dict = Field(default_factory=dict)
    text_case: Literal["original", "uppercase"] = "original"
    text_style: Literal["outline", "panel", "plain", "banner"] = "outline"
    # Words drawn in the accent colour (case-insensitive, punctuation ignored).
    # When set, it replaces the "accent the first line" behaviour.
    text_emphasis: list[str] = Field(default_factory=list, max_length=12)
    accent_2: str = Field(default="#ff7a00", pattern=r"^#[0-9a-fA-F]{6}$")
    text_gradient: bool = False   # emphasized words fade accent -> accent_2
    text_shadow: bool = False
    text_shadow_style: ShadowStyle = Field(default_factory=lambda: ShadowStyle(opacity=.85))
    text_glow: bool = False
    text_glow_style: GlowStyle = Field(default_factory=lambda: GlowStyle(size=18))
    text_underline: bool = False  # brush swoosh under the last line
    text_hierarchy: bool = False  # set-up words small, highlighted punchline big
    text_rotation: float = Field(default=0, ge=-15, le=15)  # degrees, + = counter-clockwise
    badge: Literal["", "vs"] = ""  # graphic drawn between layers and headline
    auto_text_placement: bool = True
    background_adjustments: ImageAdjustments = Field(default_factory=ImageAdjustments)
    subject_adjustments: ImageAdjustments = Field(default_factory=ImageAdjustments)
    cutout_frame: bool = False
    cutout_masks: dict[str, str] = Field(default_factory=dict)


class ThumbnailVariant(BaseModel):
    """One title-thumbnail package: a title, a verified/candidate frame, overlay
    text, and enough layout information to render a deterministic 16:9 image."""

    variant_id: str
    strategy: str = "search"  # search | browse | outcome
    style_intent: str = "balanced"  # clear | balanced | bold
    title: str = ""
    title_suggestion_index: int | None = None
    frame_timestamp: float | None = None
    frame_path: str | None = None
    # The extracted video frame an uploaded photo replaced, so removing that
    # upload can put the original frame back instead of guessing a new one.
    replaced_frame_path: str | None = None
    replaced_frame_timestamp: float | None = None
    overlay_text: str = ""
    # Alternative overlay texts offered on demand ("More ideas" in the studio);
    # empty until asked for, and never applied without the creator choosing one.
    overlay_options: list[str] = Field(default_factory=list)
    visual_rationale: str = ""
    audience_promise: str = ""
    crop: CropBox = Field(default_factory=CropBox)
    focal_x: float = Field(default=.5, ge=0, le=1)
    focal_y: float = Field(default=.5, ge=0, le=1)
    text: TextLayout = Field(default_factory=TextLayout)
    rendered_path: str | None = None
    visual_layout: str = ""
    visual_layout_frame: str | None = None
    visual_verified: bool = False
    source: str = "heuristic"
    model: str | None = None
    backend: str | None = None
    fallback_reason: str | None = None
    warnings: list[str] = Field(default_factory=list)
    assessment: ThumbnailAssessment | None = None
    composition: ThumbnailCompositionPlan | None = None
    advice: ThumbnailAdvice | None = None
    recheck: ThumbnailAssessment | None = None
    source_assets: dict = Field(default_factory=dict)
    edit_prompt: str = ""
    fallback_plan: str = ""
    design: ThumbnailDesign | None = None
    design_checks: list[dict] = Field(default_factory=list)
    history: list[dict] = Field(default_factory=list)
    text_position_edited: bool = False


class ThumbnailVariantPackage(BaseModel):
    schema_version: int = 2
    frames: list[ThumbnailFrame] = Field(default_factory=list)
    variants: list[ThumbnailVariant] = Field(default_factory=list)
    uploaded_assets: list[UploadedThumbnailAsset] = Field(default_factory=list)
    style_intent: str = "balanced"
    source: str = "heuristic"
    model: str | None = None
    backend: str | None = None
    fallback_reason: str | None = None
    experiment_mode: Literal["paired", "thumbnail_only"] = "paired"
    experiment_results: list[dict] = Field(default_factory=list)


class BrandingProfile(BaseModel):
    """Optional, reusable local channel profile. Purely an enhancement: thumbnail
    generation and rendering work identically well with the neutral default."""

    channel_name: str = ""
    audience: str = ""
    tone: str = ""
    primary_color: str = "#111318"
    accent_color: str = "#ffffff"
    logo_path: str | None = None
    font_name: str = "DejaVu Sans Bold (default)"
    font_path: str | None = None
    text_density: str = "balanced"  # minimal | balanced | bold
    emphasis: str = "balanced"  # presenter | product | balanced
    prohibited_phrases: list[str] = Field(default_factory=list)


class ThumbnailFeedbackEntry(BaseModel):
    """A creator's record of which variant they actually published, and (optionally)
    how it performed on YouTube — never a synthetic/predicted score."""

    job_id: str
    variant_id: str
    strategy: str
    title: str
    selected_at: str
    youtube_test_result: str | None = None
