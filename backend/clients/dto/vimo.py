"""Validated request/response DTOs for the news-vimo-ai HTTP contract."""

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class StrictDto(BaseModel):
    model_config = ConfigDict(extra="forbid")


class StoryFact(StrictDto):
    fact_id: str
    statement: str
    source_ids: list[str]
    certainty: Literal["confirmed", "probable", "uncertain"]


class StorySource(StrictDto):
    source_id: str
    article_url: str
    title: str
    image_urls: list[str]


class StoryHook(StrictDto):
    instruction: str = Field(min_length=1)


class EditorialProfile(StrictDto):
    tone: Literal["neutral"]
    style: Literal["television_news"]
    sentence_style: Literal["short"]
    # le=180 WAS a real vimo-ai server-side rule (confirmed 2026-10-20 via a
    # real 400 VALIDATION_ERROR on target_wpm=270: "Number must be less
    # than or equal to 180"). vimo-ai has since raised that ceiling to let
    # callers declare the writer's pace close to the real measured TTS
    # speed (~269-288 WPM, see TARGET_WPM's comment) instead of forcing the
    # gap to be absorbed indirectly via target_duration_seconds/
    # compression_factor. 330 matches what vimo-ai told us their update
    # now accepts (2026-10-20) -- not yet re-confirmed locally against a
    # real 400/200 round trip the way the old 180 ceiling was.
    target_wpm: int = Field(ge=100, le=330)
    # Proposed to vimo-ai, not yet confirmed on their side (see
    # docs/vimo-ai-integration-notes.md) -- lets their TTS pick a reading
    # voice/pace suited to the piece (a 60s breaking-news flash vs. an
    # 18-minute Q&A deep-dive shouldn't be read the same way). None when a
    # template doesn't set one; CreateVideoProjectRequest.model_dump's
    # exclude_none=True (see VimoClient.create_video_project) then drops
    # the key entirely rather than sending an explicit null, so this is
    # safe to ship ahead of their confirmation -- existing requests that
    # never set it are byte-for-byte unchanged on the wire. Rename/extend
    # this enum the moment vimo-ai confirms their real field name/values.
    article_type: Literal["breaking_news", "standard_report", "in_depth_feature"] | None = None


# "explainer" (ask vimo-ai's writer to elaborate beyond the literal facts
# given, filling a thin/missing qa_blocks bucket) is content-policy
# sensitive: suc-khoe/phap-luat pieces must never have vimo-ai inventing
# medical/legal elaboration past what the sourced facts actually say.
# Mirrored (not imported -- pipeline/ doesn't depend on clients/, see
# backend/CLAUDE.md's layering) in
# pipeline/scripting/script_planner.py::EXPLAINER_ELIGIBLE_ROLES, which
# uses the same set to route a qa_blocks' empty bucket into
# enrichment_plan.vimo_can_supplement vs needs_evidence_retrieval. Keep
# both copies in sync by hand.
EXPLAINER_ELIGIBLE_ROLES = {"background", "analysis"}
EXPLAINER_RESTRICTED_CATEGORIES = {"suc-khoe", "phap-luat"}


class NarrativeTemplateSection(StrictDto):
    section_id: str = Field(min_length=1)
    role: Literal[
        "hook",
        "background",
        "main_event",
        "reaction",
        "impact",
        "analysis",
        "outlook",
        "closing",
    ]
    fact_ids: list[str] = Field(min_length=1)
    # None (omitted on the wire via exclude_none=True) means
    # "grounded_elaboration", vimo-ai's own default -- see
    # docs/vimo-ai-integration-notes.md. "hook_prompt" is set for the hook
    # section (narrative_template's hook reuses main_event's own fact_id
    # rather than asking vimo-ai for a new rhetorical question --
    # see script_planner.py::_build_narrative_template). "explainer" is
    # restricted to EXPLAINER_ELIGIBLE_ROLES and
    # EXPLAINER_RESTRICTED_CATEGORIES below -- see
    # StoryPlan.validate_narrative_template_instruction_types.
    instruction_type: Literal["grounded_elaboration", "hook_prompt", "explainer"] | None = None
    framing_instruction: str | None = None


class NarrativeTemplate(StrictDto):
    # story_intelligence's own taxonomy, no vimo-ai-side enum (per
    # docs/vimo-ai-integration-notes.md) -- e.g. "qna-news-qa".
    template_id: str = Field(min_length=1)
    sections: list[NarrativeTemplateSection] = Field(min_length=1)

    @model_validator(mode="after")
    def validate_unique_section_ids(self):
        section_ids = [section.section_id for section in self.sections]
        if len(section_ids) != len(set(section_ids)):
            raise ValueError("narrative_template.sections[].section_id must be unique")
        return self


class StoryPlan(StrictDto):
    story_plan_id: str
    story_plan_version: int
    language: Literal["vi-VN"]
    category: str
    event_type: str
    headline: str = Field(max_length=160)
    target_duration_seconds: float = Field(ge=10)
    facts: list[StoryFact] = Field(min_length=1)
    sources: list[StorySource] = Field(min_length=1)
    editorial_profile: EditorialProfile
    hook: StoryHook | None = None
    # Optional per-section narrative structure for a 10+ minute script --
    # see docs/vimo-ai-integration-notes.md. Omitting it entirely (the
    # default) keeps vimo-ai's existing flat "one scene per fact" behavior,
    # same opt-in discipline as every other optional field here.
    narrative_template: NarrativeTemplate | None = None

    @model_validator(mode="after")
    def validate_fact_sources(self):
        fact_ids = [fact.fact_id for fact in self.facts]
        if len(fact_ids) != len(set(fact_ids)):
            raise ValueError("facts[].fact_id must be unique")
        source_ids = {source.source_id for source in self.sources}
        unknown = {
            source_id
            for fact in self.facts
            for source_id in fact.source_ids
            if source_id not in source_ids
        }
        if unknown:
            raise ValueError(
                f"facts[].source_ids reference unknown sources: {sorted(unknown)}"
            )
        if self.narrative_template:
            unknown_facts = {
                fact_id
                for section in self.narrative_template.sections
                for fact_id in section.fact_ids
                if fact_id not in set(fact_ids)
            }
            if unknown_facts:
                raise ValueError(
                    "narrative_template.sections[].fact_ids reference unknown "
                    f"facts: {sorted(unknown_facts)}"
                )
        return self

    @model_validator(mode="after")
    def validate_narrative_template_instruction_types(self):
        # Fail fast here with the real category/role, rather than
        # discovering a vimo-ai 400 (or worse, a silently-accepted request
        # that elaborates past sourced facts on a sensitive category) after
        # the fact.
        if not self.narrative_template:
            return self
        for section in self.narrative_template.sections:
            if section.instruction_type != "explainer":
                continue
            if section.role not in EXPLAINER_ELIGIBLE_ROLES:
                raise ValueError(
                    f"narrative_template section {section.section_id!r} sets "
                    f"instruction_type=explainer but role {section.role!r} is "
                    f"not in EXPLAINER_ELIGIBLE_ROLES {sorted(EXPLAINER_ELIGIBLE_ROLES)}"
                )
            if self.category in EXPLAINER_RESTRICTED_CATEGORIES:
                raise ValueError(
                    f"narrative_template section {section.section_id!r} sets "
                    f"instruction_type=explainer, forbidden for category "
                    f"{self.category!r}"
                )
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
    output_profile: Literal["youtube_shorts_60s"] = "youtube_shorts_60s"
    voice_profile: Literal["vi_news_default"] = "vi_news_default"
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
    fact_ids: list[str] = Field(min_length=1)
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
