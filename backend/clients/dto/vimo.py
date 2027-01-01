"""Validated request/response DTOs for the news-vimo-ai HTTP contract."""

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_serializer, model_validator


class StrictDto(BaseModel):
    model_config = ConfigDict(extra="forbid")


FactType = Literal[
    "main_event",
    "key_detail",
    "explanation",
    "timeline",
    "question",
    "conflict",
    "unknown",
]


class StoryFact(StrictDto):
    fact_id: str
    fact_type: FactType
    statement: str
    certainty: Literal["confirmed", "probable", "uncertain"]


class ImageItem(StrictDto):
    url: str
    # The publisher's own caption, cleaned: lets the video service match the
    # picture to a scene (and print it under the picture) without a vision model.
    caption: str | None = Field(default=None, max_length=200)
    credit: str | None = Field(default=None, max_length=80)  # "Công an cung cấp"


class ImageSource(StrictDto):
    source_id: str
    image_urls: list[str]
    # Optional, additive. `images` has the same order and length as
    # `image_urls` (thumbnail_image_id is `<source_id>:<index>` into both).
    article_title: str | None = Field(default=None, max_length=300)
    images: list[ImageItem] | None = None

    @model_validator(mode="after")
    def validate_images_match_urls(self):
        if self.images is not None and [i.url for i in self.images] != self.image_urls:
            raise ValueError("image_sources[].images must match image_urls (order, length)")
        return self


NarrativeRole = Literal[
    "hook", "background", "main_event", "reaction", "impact", "analysis", "outlook", "closing"
]


class NarrativeSection(StrictDto):
    section_id: str
    role: NarrativeRole
    fact_ids: list[str] = Field(min_length=1)


class NarrativeTemplate(StrictDto):
    """A suggested outline: the script service may move, merge or drop sections."""

    template_id: str
    sections: list[NarrativeSection] = Field(min_length=1)


class StoryPlan(StrictDto):
    story_plan_id: str
    story_plan_version: int
    language: Literal["vi-VN"]
    category: str
    headline: str = Field(max_length=160)
    target_duration_seconds: float = Field(ge=10)
    # Ordered by priority, highest first; the order is the priority.
    facts: list[StoryFact] = Field(min_length=1)
    image_sources: list[ImageSource] = Field(default_factory=list)
    narrative_template: NarrativeTemplate | None = None

    @field_serializer("target_duration_seconds")
    def _duration_as_int(self, value: float) -> int:
        # Staging vimo-ai validates this as an integer and rejects "46.0".
        return int(round(value))

    @model_validator(mode="before")
    @classmethod
    def upgrade_legacy_shape(cls, data):
        """Stored drafts built before this contract still carry the old
        keys; upgrade them rather than failing a re-submit."""
        if not isinstance(data, dict) or "sources" not in data:
            return data
        data = {
            key: value
            for key, value in data.items()
            if key not in ("event_type", "editorial_profile", "narrative_template")
        }
        data["image_sources"] = [
            {"source_id": source["source_id"], "image_urls": source["image_urls"]}
            for source in data.pop("sources")
        ]
        data["facts"] = [
            {
                "fact_id": fact["fact_id"],
                "fact_type": fact.get("fact_type", "key_detail"),
                "statement": fact["statement"],
                "certainty": fact["certainty"],
            }
            for fact in data.get("facts") or []
        ]
        return data

    @model_validator(mode="after")
    def validate_unique_fact_ids(self):
        fact_ids = [fact.fact_id for fact in self.facts]
        if len(fact_ids) != len(set(fact_ids)):
            raise ValueError("facts[].fact_id must be unique")
        if self.narrative_template:
            sections = self.narrative_template.sections
            if len({s.section_id for s in sections}) != len(sections):
                raise ValueError("narrative_template.sections[].section_id must be unique")
            if {i for s in sections for i in s.fact_ids} - set(fact_ids):
                raise ValueError("narrative_template cites a fact that is not in facts[]")
        return self


class Resolution(StrictDto):
    # h264 encoder requirement: both dimensions must be even.
    width: int = Field(ge=640, le=3840)
    height: int = Field(ge=360, le=2160)
    fps: int | None = Field(default=None, ge=15, le=60)

    @model_validator(mode="after")
    def validate_even_dimensions(self):
        if self.width % 2 != 0:
            raise ValueError("width must be even")
        if self.height % 2 != 0:
            raise ValueError("height must be even")
        return self


class CreateVideoProjectRequest(StrictDto):
    story_plan: StoryPlan
    # No resolution field here -- confirmed live that vimo-ai's
    # create-video-project endpoint rejects it outright (400
    # UNRECOGNIZED_KEYS). Resolution only applies at the render step, see
    # RenderAssembleRequest below. story_plan.py::build_story_plan still
    # carries a template's resolution on the returned dict (alongside
    # story_plan) so it survives into story_plan_preview for later use by
    # render-assemble -- submit() strips it back out before calling
    # create_video_project.


class CreateVideoProjectResponse(StrictDto):
    video_project_id: str
    status: Literal["RECEIVED"]


class StoryPlanEstimateResponse(StrictDto):
    """POST /v1/story-plans/estimate -- stateless feasibility check, no
    LLM/TTS call, no VideoProject created (see
    docs/vimo-ai-integration-notes.md). feasible=False previews the exact
    duration-match check vimo-ai's own SCRIPT_GENERATION/validateScript()
    would otherwise fail on later."""

    feasible: bool
    expected_word_count: float
    achievable_word_count: float
    achievable_duration_seconds: float
    shortfall_seconds: float | None = None


class StageRun(StrictDto):
    id: str
    stage: str
    status: str
    attempt: int
    inputHash: str | None = None
    outputHash: str | None = None
    errorCode: str | None = None
    errorMessage: str | None = None
    startedAt: str | None = None
    finishedAt: str | None = None


VideoProjectStatusValue = Literal[
    "RECEIVED",
    "SCRIPTING",
    "SCRIPT_REVIEW_REQUIRED",
    "SCRIPT_READY",
    "MEDIA_PROCESSING",
    "TTS_PROCESSING",
    "MEDIA_READY",
    "AUDIO_READY",
    "TIMELINE_BUILDING",
    "TIMELINE_READY",
    "RENDERING",
    "VALIDATING",
    "COMPLETED",
    "FAILED",
    "CANCELLED",
]


class VideoProjectStatus(StrictDto):
    video_project_id: str
    story_plan_id: str
    story_plan_version: int
    status: VideoProjectStatusValue
    current_stage: str | None
    failure_code: str | None
    failure_message: str | None
    script_approved: bool
    created_at: str
    updated_at: str
    completed_at: str | None
    stage_runs: list[StageRun]
    # vimo-ai started including these on GET /video-projects/:id sometime
    # around 2026-09-18 without a version bump -- StrictDto's extra="forbid"
    # meant every poll of an in-flight generation started throwing
    # ValidationError instead of the usual "still rendering, check again
    # next tick" (caught the outage via a manual end-to-end test, not a
    # report -- worth checking this DTO first if generation polling starts
    # failing again). Optional/defaulted since older or differently-shaped
    # responses (a project that predates this vimo-ai change) may still
    # omit them.
    output_profile: str | None = None
    resolution_auto_detect: bool | None = None
    source_duration_seconds: float | None = None


class OutputScene(StrictDto):
    """Per-scene timing within the *final rendered video* -- already offset
    for anything inserted before the first scene (e.g. +2s for a thumbnail
    lead-in frame), unlike GET :id/audio's raw TTS timing. The right source
    to sync captions/chapter markers to the real video (confirmed with
    vimo-ai 2026-10-XX, supersedes /audio for this purpose)."""

    scene_id: str
    start_ms: int = Field(ge=0)
    end_ms: int = Field(ge=0)


class VideoProjectOutput(StrictDto):
    videoUri: str
    thumbnailUri: str | None
    durationMs: int = Field(ge=0)
    width: int = Field(ge=0)
    height: int = Field(ge=0)
    fps: float = Field(ge=0)
    videoCodec: str
    audioCodec: str
    pixelFormat: str
    fileSize: int = Field(ge=0)
    contentHash: str
    validation: dict[str, Any]
    # Optional: older/in-flight outputs (or a vimo-ai build before this was
    # added) may still omit it -- see OutputScene.
    scenes: list[OutputScene] | None = None
    # vimo-ai started returning this on GET /output (e.g. {"interval_ms": 1200,
    # "count": 57, ...}) without a version bump; with extra="forbid" every
    # output read failed and auto-publish slots stuck in "generating".
    overview: dict[str, Any] | None = None


class VisualIntent(StrictDto):
    type: Literal["documentary_image", "information_card"]
    subject: str = Field(min_length=1)
    location: str | None = None
    keywords: list[str] = Field(min_length=1)
    avoid: list[str] = Field(default_factory=list)


class ScriptScene(StrictDto):
    scene_id: str = Field(pattern=r"^scene_\d{2}$")
    order: int = Field(gt=0)
    narration: str = Field(min_length=1)
    headline: str = Field(min_length=1, max_length=60)
    subtitle: str = Field(min_length=1, max_length=100)
    # May be empty: news-story does not check a scene's grounding (owner's decision).
    fact_ids: list[str] = Field(default_factory=list)
    # No upper bound: mirrors vimo-ai's contracts/src/video.contracts.ts,
    # which dropped max(20) -- a per-scene cap crashed dense clusters
    # outright (schema-parse failures skip vimo-ai's repair-retry path).
    target_duration_seconds: int = Field(ge=1)
    visual_intent: VisualIntent
    # vimo-ai echoes back the narrative_template.sections[].section_id this
    # scene was generated for, and tags grounding_mode="general_knowledge"
    # on any scene it wrote under instruction_type="explainer" (see
    # docs/vimo-ai-integration-notes.md's explainer table) -- confirmed live
    # 2026-10-19: a real narrative_template submission's GET :id/script came
    # back with both fields on every scene, and StrictDto's extra="forbid"
    # (no version bump, same precedent as thumbnail_text/video_title below)
    # made every poll of that generation raise ValidationError and the job
    # dead-end at VIDEO_FAILED even though vimo-ai's own pipeline had
    # succeeded. Optional since a scene from a plan with no narrative_template
    # (vimo-ai's flat "one scene per fact" default) omits them.
    section_id: str | None = None
    grounding_mode: Literal["fact_grounded", "general_knowledge"] | None = None


class StructuredScript(StrictDto):
    story_plan_id: str
    version: int = Field(gt=0)
    language: Literal["vi-VN"]
    estimated_duration_seconds: float = Field(gt=0)
    # No upper bound, same reasoning as ScriptScene.target_duration_seconds
    # above: long-news (max_seconds=300) legitimately needs more than 10
    # scenes at a realistic ~20s/scene pace, and vimo-ai itself has no such
    # cap -- a max_length here only broke reading back a real script vimo-ai
    # already generated and rendered fine, turning a display-layer bug into
    # a hard 502 on /video/script for every dense long-form story.
    scenes: list[ScriptScene] = Field(min_length=1)
    # vimo-ai started including these on GET /video-projects/:id/script
    # (2026-09-20) -- it generates the thumbnail overlay text and picks the
    # source image itself -- again without a version bump, so StrictDto's
    # extra="forbid" made every generation poll throw ValidationError and
    # left slots stuck at "generating". Optional since scripts vimo-ai
    # generated before this change omit them.
    thumbnail_text: str | None = None
    thumbnail_image_id: str | None = None
    # vimo-ai commit 1770e69: the picked image's own URL, returned alongside
    # the id so callers needn't resolve "<source_id>:<index>" themselves.
    thumbnail_image_url: str | None = None
    # SEO-optimized YouTube title (proper noun/location first, "[event] +
    # [angle/consequence]" structure) -- observed live 2026-09-23, no
    # announced commit. Optional for the same reason as the thumbnail
    # fields: older/in-flight scripts predate it.
    video_title: str | None = None
    # vimo-ai started returning animation_plan on GET :id/script
    # (observed 2026-11-10, null so far, no announced version bump). Same
    # failure mode as the fields above: StrictDto's extra="forbid" made
    # get_script raise ValidationError inside _check_generation, so every
    # MEDIA_READY project sat unapproved and auto-publish uploaded nothing.
    # Shape unknown while it's null, so kept opaque; only stored/passed
    # through, never read here.
    animation_plan: Any | None = None
    # Revision of this script, bumped by every PATCH :id/script; an edit must
    # name the one it was based on. vimo-ai added it 2026-12-24. `version`
    # above is a different number. Optional: stored snapshots predate it.
    script_version: int | None = Field(default=None, gt=0)


# PATCH /v1/video-projects/:id/script. Only fields that were set are sent, so
# an omitted field keeps its current value on vimo-ai's side.
class ScriptSceneEdit(StrictDto):
    scene_id: str = Field(pattern=r"^scene_\d{2,3}$")
    narration: str | None = Field(default=None, min_length=1)
    headline: str | None = Field(default=None, min_length=1, max_length=60)
    subtitle: str | None = Field(default=None, min_length=1, max_length=100)


class AnimationBlock(StrictDto):
    block_id: str = Field(min_length=1)
    scene_id: str = Field(pattern=r"^scene_\d{2,3}$")
    template: str = Field(min_length=1)
    fact_ids: list[str] = Field(min_length=1)
    data: dict[str, Any]
    cue_phrases: list[str] | None  # required by vimo-ai, but may be null
    reason: str
    start_phrase: str | None = None
    image_url: str | None = None
    image_item: int | None = Field(default=None, ge=0)


class EditScriptRequest(StrictDto):
    script_version: int = Field(gt=0)
    video_title: str | None = None
    scenes: list[ScriptSceneEdit] = Field(default_factory=list)
    # The complete new list, not a patch; [] removes every animation.
    animation_blocks: list[AnimationBlock] | None = None


class EditScriptResponse(StrictDto):
    video_project_id: str
    script_version: int = Field(gt=0)
    # Blocks of edited scenes: they still show what the old narration said.
    animation_blocks_to_review: list[str] = Field(default_factory=list)


# POST /v1/media/image-search's own field names are camelCase (sceneId,
# imageDescription, sourceArticleUrl, licenseStatus) unlike the rest of
# vimo-ai's public contract (snake_case, e.g. StructuredScript above) --
# this one endpoint returns media.controller.ts's raw zod/interface shapes
# directly instead of going through the same domain->contract mapping the
# script/media-plan endpoints do. Field names here match that wire format
# as-is rather than translating it, same precedent as StageRun above.
class ImageSearchSceneQuery(StrictDto):
    sceneId: str
    imageDescription: str


class ImageSearchRequest(StrictDto):
    scenes: list[ImageSearchSceneQuery] = Field(min_length=1)


class ImageCandidate(StrictDto):
    provider: str
    url: str
    sourceId: str | None = None
    sourceArticleUrl: str | None = None
    licenseStatus: str
    # Added when vimo-ai's IMAGE_PROVIDER_MODE=free (Pexels/Pixabay/
    # Wikimedia Commons, see stock-image-providers.ts's MultiSourceFree
    # ImageProvider) -- absent for the google/fake providers' candidates,
    # which is why StrictDto's default (reject unknown fields) would
    # otherwise 500 this whole endpoint the moment vimo-ai switches modes.
    licenseUrl: str | None = None
    author: str | None = None
    width: int | None = None
    height: int | None = None


class ImageSearchSceneResult(StrictDto):
    sceneId: str
    images: list[ImageCandidate]


class ImageSearchResponse(StrictDto):
    scenes: list[ImageSearchSceneResult]


PipelineStage = Literal[
    "SCRIPT_GENERATION",
    "IMAGE_MAPPING",
    "IMAGE_ACQUISITION",
    "TTS_GENERATION",
    "TIMELINE_ASSEMBLY",
    "VIDEO_RENDERING",
    "OUTPUT_VALIDATION",
]


class ApproveScriptResponse(StrictDto):
    video_project_id: str
    status: Literal["SCRIPT_READY"]
    script_approved: Literal[True]


# vimo-ai contract for the manual image-review hand-off
# (POST /v1/video-projects/:id/render-assemble).
class SceneImageMapping(StrictDto):
    scene_id: str = Field(pattern=r"^scene_\d{2}$")
    image_url: str = Field(min_length=1)


class RenderAssembleRequest(StrictDto):
    script_version: int = Field(gt=0)
    scene_images: list[SceneImageMapping] = Field(min_length=1)
    # Same optional {width, height, fps?} as CreateVideoProjectRequest --
    # VIDEO_RENDERING (the stage this call actually drives) is where
    # resolution is encoded into the output file, so a re-render triggered
    # from here (e.g. swapping images on an already-completed video) needs
    # to carry it too, not just the original create_video_project call.
    resolution: Resolution | None = None

    @model_validator(mode="after")
    def validate_unique_scene_images(self):
        scene_ids = [mapping.scene_id for mapping in self.scene_images]
        if len(scene_ids) != len(set(scene_ids)):
            raise ValueError("scene_images[].scene_id must be unique")
        return self


class RenderAssembleResponse(StrictDto):
    video_project_id: str
    status: Literal["MEDIA_PROCESSING", "RENDERING"]
    script_approved: Literal[True]


class RetryStageResponse(StrictDto):
    video_project_id: str
    status: Literal["RECEIVED"]
    retry_stage: PipelineStage


class CancelVideoProjectResponse(StrictDto):
    video_project_id: str
    status: Literal["CANCELLED"]


# --- compositions (docs/vimo-recap-composition-api-spec.md, section 3) ---
# Vimo builds a NEW video from the scripts and TTS audio it already holds for
# the source projects. This service only sends identifiers (project id,
# script version, audio track) and the order -- never script text or audio.
# The contract is a draft until vimo-ai ships it, so responses ignore unknown
# fields instead of failing on them.
class LenientDto(BaseModel):
    model_config = ConfigDict(extra="ignore")


class CompositionCard(StrictDto):
    type: Literal["card"] = "card"
    style: Literal["title", "chapter", "outro"]
    lines: list[str] = Field(min_length=1, max_length=3)
    duration_ms: int = Field(ge=1000, le=10000)

    @model_validator(mode="after")
    def validate_line_length(self):
        if any(not line.strip() or len(line) > 80 for line in self.lines):
            raise ValueError("card lines must be non-empty and at most 80 characters")
        return self


class CompositionProjectScenes(StrictDto):
    type: Literal["project_scenes"] = "project_scenes"
    video_project_id: str = Field(min_length=1)
    script_version: int = Field(gt=0)
    audio_track_id: str = Field(min_length=1)
    audio_version: int | None = Field(default=None, gt=0)
    expected_content_hash: str | None = None
    scene_ids: list[str] | None = None
    drop_trailing_sentences: int = Field(default=0, ge=0, le=3)


class CompositionAudioOptions(StrictDto):
    fade_in_ms: int = Field(default=50, ge=0, le=2000)
    fade_out_ms: int = Field(default=200, ge=0, le=2000)
    normalize_loudness_lufs: float | None = None


class CreateCompositionRequest(StrictDto):
    title: str = Field(min_length=1, max_length=160)
    language: Literal["vi-VN"] = "vi-VN"
    output: Resolution
    audio: CompositionAudioOptions = Field(default_factory=CompositionAudioOptions)
    items: list[CompositionCard | CompositionProjectScenes] = Field(
        min_length=1, max_length=80
    )
    metadata: dict[str, Any] = Field(default_factory=dict)


class CreateCompositionResponse(LenientDto):
    composition_id: str
    status: str


class CompositionStatus(LenientDto):
    composition_id: str
    status: str
    current_stage: str | None = None
    failure_code: str | None = None
    failure_message: str | None = None
    failed_stage: str | None = None
    failed_service: str | None = None  # vimo-ai | news-video-render | news-animation
    warnings: list[dict[str, Any]] | None = None
    progress: dict[str, Any] | None = None
    metadata: dict[str, Any] | None = None
    created_at: str | None = None
    updated_at: str | None = None
    completed_at: str | None = None


class CompositionOutput(LenientDto):
    durationMs: int | None = None
    width: int | None = None
    height: int | None = None
    fps: float | None = None
    fileSize: str | int | None = None
    contentHash: str | None = None
    items: list[dict[str, Any]] | None = None
