# vimo-ai integration notes

Running log of vimo-ai API changes relevant to this repo's clients
(`clients/vimo_client.py`) — entries are notes received from the vimo-ai
side, not necessarily changes already consumed here. Check each entry's
"action needed" line.

## 2026-10-24 — spec sent to vimo-ai: a separate pipeline for multi-topic digest videos (20-30 min), not the single-event Q&A prompt

**Root cause, confirmed quantitatively on a real submission** (project
`cmvm86am104swuiow4qb4csk4`, 21 merged, unrelated policy clusters, 501
facts, `qa_blocks: true`, `target_duration_seconds: 1904` ≈ 31.7 min):
vimo-ai's writer pooled 387 of the 501 submitted facts into a single
`q_what_happened` bucket (our `extended-news` template's canonical-
question Q&A structure is designed for **one coherent event**, not a set
of unrelated stories sharing only a theme), then ultimately narrated
only 103/501 facts (20.6%) across 36 scenes, landing at
`estimated_duration_seconds: 661.0` (~11 min) vs. the ~31.7 min
requested. This is not a pacing/compression_factor tuning problem (the
real render tracked vimo-ai's own `estimated_duration_seconds` at
0.947x, consistent with the 2026-10-20 `target_wpm` fix) — it's a
content-selection mismatch: the single-event Q&A prompt has no concept
of "N independent segments" and collapses them into one.

**What we want to try instead**: use `StoryPlan.narrative_template`
(already shipped, see `clients/dto/vimo.py::NarrativeTemplate`) to send
one independent `hook`+`main_event`(+optional `key_details`) group **per
topic/source story**, each scoped strictly to that topic's own
`fact_ids` — e.g. for a 5-topic digest, 5 sections with
`role: "main_event"` (and possibly repeated `role: "hook"` /
`role: "closing"` per segment too), each citing only its own facts, back
to back in the sections list. `NarrativeTemplateSection` only requires
unique `section_id`, not unique `role` (confirmed in
`clients/dto/vimo.py::NarrativeTemplate.validate_unique_section_ids`),
so this is expressible in the existing schema without a new field — we
are not yet certain vimo-ai's SCRIPT_GENERATION actually *treats*
repeated-role sections as independent, non-pooled segments, which is
exactly what we're asking vimo-ai to confirm/build.

- **Questions / requests for vimo-ai**:
  1. When `narrative_template.sections[]` contains multiple sections
     with the same `role` (e.g. several `main_event` sections), does
     SCRIPT_GENERATION currently render each one independently, strictly
     scoped to its own `fact_ids`, with **no cross-section pooling or
     shared Q&A bucketing**? If not, that's the behavior we need added —
     this should be built as a genuinely separate code path from the
     existing single-event Q&A prompt (the one `qa_blocks: true` /
     `extended-news`/`qna-news` templates drive today), not a conditional
     bolted onto it, since the single-event prompt's whole design
     (canonical "what happened / why / timeline / responsibility / next /
     unresolved" buckets) is the thing we need bypassed entirely for this
     case.
  2. Should each segment get its own target word/time budget proportional
     to its own fact volume (so one large topic doesn't crowd out four
     smaller ones, the way the pooled bucket did here), or does vimo-ai
     already allocate per-section budget from `fact_ids` count once
     `narrative_template` is present? If the latter, confirm so we stop
     guessing from the outside.
  3. If repeated roles turn out to be unsupported/ambiguous on vimo-ai's
     side, we'd rather vimo-ai propose the right shape (a new `role`
     value like `"segment"`, or an explicit `segments[]` list alongside
     `narrative_template`) than we guess at a schema change — this note
     is deliberately phrased as "what we expect / what broke", not a
     fixed implementation vimo-ai must match.
- **Scope boundary (same spirit as the 2026-10-14 `article_type` spec)**:
  this is a new, additive path for multi-topic digest requests only. It
  must not change behavior for any request that omits this repeated-role
  structure — every existing single-event template
  (`short-news`/`long-news`/`extended-news`/`qna-news`) keeps using
  today's logic untouched.
- **Action needed here: none yet.** Pending vimo-ai's confirmation of
  (1)-(3) above before we build the sending side (a new `digest-news`
  template + the `GroupMaterializer`/`ScriptPlanner` changes to produce
  one independent section-group per source cluster).

## 2026-10-24 — issue reported to vimo-ai: render OOM on scene count/resolution

**Expected**: a `RENDER_ASSEMBLE`/render stage for a video project with
~27-37 scenes (each scene an image + narration audio) completes
successfully, same as every other render this repo has submitted.

**Actual**: render fails with `video_status: FAILED` and
`video_error_message` containing
`[Parsed_gblur_XXX] Failed to configure input pad` followed by
`Task finished with error code: -12 (Cannot allocate memory)`. Seen on
project `cmvm86am104swuiow4qb4csk4`, cluster `group_7531a2722373481fb41ccca59e87ad65`.
Reproduced twice on the same project: first with 37 input streams (36
images + thumbnail + audio, several images at resolutions up to
2560x1830/2560x1707), then again after a full manual per-scene
image-reselection pass brought it down to 27 input streams (26 images +
audio) — same OOM failure both times, so this is not transient or tied
to a specific stale image set; it reproduces across different concrete
image/resolution combinations within this count range.

- **Action requested of vimo-ai**: look into the render host's
  ffmpeg filter-graph memory ceiling for the `gblur` effect when many
  large-resolution images are composited in one project, and propose a
  fix (e.g. per-image downscale before the blur filter runs, a lower
  concurrent-stream cap with chunked rendering, or a documented
  max-scenes/max-resolution limit this repo should stay under).
- **Action needed here: none yet.** Pending vimo-ai's diagnosis;
  no workaround on this side has avoided it (manual image reselection
  did not help, and the failure isn't caused by a missing image — all
  scenes had `current_image` assigned both times).

## 2026-10-20 — spec sent to vimo-ai: keep official titles in `video_title`

Observed across all 3 real extended/long-form test videos this session:
vimo-ai's generated `video_title` (the YouTube upload title, see
`pipeline/video/youtube_metadata.py::video_title_for` — this repo passes
it through verbatim, first preference over `canonical_title`) drops the
subject's official title/chức danh even when that person holds a senior
position mentioned in the facts — e.g. "Tô Lâm thăm Đan Mạch..." instead
of "Tổng Bí thư, Chủ tịch nước Tô Lâm thăm Đan Mạch...";
"Nguyễn Duy Ngọc quán triệt..." on a separate video, same pattern.

- **Not a facts/entity-extraction gap on this side**: the in-script
  narration for the same video (`scene_02`) correctly says "Tổng Bí thư,
  Chủ tịch nước Tô Lâm" in full — vimo-ai's writer has the title
  available from the submitted facts, it just drops it specifically when
  composing the short `video_title` field.
- **Action requested of vimo-ai (2026-10-20, verbally to vimo-ai's
  maintainer, same channel as the `article_type` request above)**: keep
  a subject's official title/chức danh in `video_title` whenever the
  underlying facts carry it, instead of trimming to a bare personal name.
- **Action needed here: none yet.** `video_title_for`'s "prefer vimo-ai's
  own title" behavior is unchanged pending vimo-ai's response. If this
  isn't addressed on vimo-ai's side, the fallback plan is a local
  post-process step in `video_title_for` that re-injects the title before
  upload (using `settings/constants.py::PERSON_TITLE_PREFIXES`'s senior
  political/military/judicial title data, already used by entity
  extraction) — not implemented, since it needs a reliable name→title
  mapping and vimo-ai may fix this upstream first.

## 2026-10-20 — vimo-ai raised `editorial_profile.target_wpm`'s ceiling to ~300-330

Root cause found for extended-news videos landing far short of their
requested `target_duration_seconds` (two real tests: 280.6s actual vs
489s target, then 436.6s actual vs 793s target — both ~0.55-0.57x).
`target_wpm` tells vimo-ai's writer how many words to plan per scene for
a given `target_duration_seconds`; it was hard-capped server-side at 180
(confirmed via a real 400 `VALIDATION_ERROR`, "Number must be less than
or equal to 180"), but vimo-ai's actual TTS reads at ~269-288 WPM
(measured independently across 3 real renders) — so the writer always
planned for a voice ~1.5x slower than the one that actually narrates it,
and no value news-story could send closed that gap.

- **vimo-ai's update**: the `target_wpm` ceiling is raised to accept
  ~300-330, closing this gap directly instead of requiring it to be
  absorbed indirectly via an inflated `target_duration_seconds`/
  `compression_factor` on this side.
- **Already applied here**: `clients/dto/vimo.py::EditorialProfile.target_wpm`
  bound raised `le=180` → `le=330`; `pipeline/video/story_plan.py::TARGET_WPM`
  raised `180` → `300`; `extended-news.yaml`'s
  `duration.compression_factor` brought back down from `1.8` (which had
  been pre-compensating for the old pacing shortfall) to `2.6` (the pure
  content-condensing correction, now that the pacing component is gone).
- **Not yet re-confirmed locally**: the new `330` ceiling and `300`
  target, unlike the old `180` ceiling, haven't been round-tripped
  against a real `POST /v1/video-projects` call in this repo yet — next
  extended-news test run should confirm no 400 and check the real
  rendered `durationMs` against the new target before further tuning
  `compression_factor`.

## 2026-10-14 — spec sent to vimo-ai: `editorial_profile.article_type` for TTS voice/pace

vimo-ai asked (verbally, to news-story's maintainer) for an article-type
signal per request, so their TTS can pick a voice/pace suited to the
piece (e.g. "tin nóng" vs. "bản tin chuyên sâu") instead of reading
every request the same way. news-story is now sending vimo-ai the spec
below to implement, rather than asking vimo-ai how they'd like it shaped.

- **Field**: `editorial_profile.article_type`, string enum, **optional**.
  Values: `breaking_news` | `standard_report` | `in_depth_feature`. See
  `clients/dto/vimo.py::EditorialProfile.article_type`. Mapped per
  template: `short-news` → `breaking_news`, `long-news` → `standard_report`,
  `extended-news`/`qna-news` → `in_depth_feature` (see each template
  YAML's own comment next to its `article_type:` line).
- **Scope boundary vimo-ai must respect**: `article_type` is a **TTS
  voice/pace parameter only**. It must never change script *structure*
  -- question cadence, scene count, sentence splitting, or anything
  SCRIPT_GENERATION writes beyond tone/register. news-story already owns
  pacing/structure entirely on its own side (`script_planner.py`'s
  `qa_blocks`, which pre-builds `qna-news`'s "question → facts that
  answer it" rhythm into the flat `facts[]` order it sends) -- vimo-ai
  applying its own structural logic on top of that would fight it. If
  vimo-ai's SCRIPT_GENERATION wants to vary register/wording by
  `article_type` (e.g. a more clipped sentence style for
  `breaking_news`), that's fine and expected; reshaping scene/question
  structure based on it is not.
- **Backward compatibility vimo-ai must keep**: optional field, omitted
  entirely (not sent as `null`) on any request from a template that
  doesn't set it (`CreateVideoProjectRequest.model_dump`'s
  `exclude_none=True` in `VimoClient.create_video_project` guarantees
  this on news-story's side). vimo-ai's endpoint must treat a request
  without this field exactly as it does today -- current default voice
  profile, unchanged.
- **Already shipped here**, ahead of vimo-ai consuming it: every request
  from news-story now carries this field when its template sets one.
  Byte-for-byte unchanged on the wire for any field vimo-ai doesn't yet
  read.
- **Action needed on vimo-ai's side**: implement reading this field in
  `POST /v1/video-projects` and route it to a matching TTS voice/pace
  profile, within the scope boundary above. No action needed here
  (news-story) beyond this -- the field is already being sent.

### Update 2026-10-15 — confirmed live: field accepted, no 400

Ran a real `submit(auto_approve=False)` through `VideoPublishService` for
cluster `3b47129b-1484-42af-b912-4b9faab2d12c` (short-news,
`article_type: "breaking_news"`). `POST /v1/video-projects` returned
successfully (`video_project_id: cmv8exfhn0002uiocawmfvfyg`,
`video_generation_id: video_6dc159c30efd433a892599f6c20a8dda`,
status `GENERATING`) -- vimo-ai did not reject the field with 400
UNRECOGNIZED_KEYS or a validation error. `auto_approve=False` stopped
the job before script approval, so this only confirms the field is
accepted at project-creation time, not that it actually changes
TTS voice/pace -- that needs a project taken through to a real render
to observe.

## 2026-08-29 — `71e367a`: image relevance verification before render

`IMAGE_ACQUISITION` now verifies each candidate image (local OCR
text-coverage pre-filter, then a Gemini relevance check against the scene's
headline/narration) before assigning it to a scene, logging every judgment
for future training data.

- `GET :id/media-plan` — each `MediaAsset` gains two optional fields:
  `relevanceScore` (0-1), `relevanceReason` (string). Non-breaking.
- Timing change: images are now available as soon as the script is
  awaiting approval (previously only after `POST :id/approve-script`). If a
  review UI wants to show images alongside the script, call
  `GET :id/media-plan` in parallel with `GET :id/script` up front instead
  of waiting for approval.
- **Action needed here: none.** Not yet consumed by this repo's
  `VimoClient`/`get_media_plan()` (see `clients/vimo_client.py`) since
  nothing here currently reads `relevanceScore`/`relevanceReason`.
- **Deployment status to production (`ai.vimob.sbs`) was not confirmed**
  as of this note — the OpenAPI spec doesn't type the media-plan response,
  and there's no version/build endpoint to check a deployed git SHA
  against. Verifying would require either direct server/SSH access to that
  host, or triggering a real (costed) video generation to inspect a fresh
  media-plan response.

## 2026-11-03 — ownership split: vimo-ai = LLM/TTS decisions, news-story = NLP facts

news-story no longer sends fields that tell vimo-ai *how to write or read*.
vimo-ai's StoryPlan schema is strict, so a stale field is a 400, not ignored.

- **Removed from the wire**: `hook`, `editorial_profile.{tone,style,sentence_style,target_wpm}`,
  `narrative_template.sections[].{instruction_type,framing_instruction}`.
  This supersedes the `target_wpm` and `instruction_type` notes above.
- **Kept**: facts, sources, category, event_type, headline,
  `editorial_profile.article_type` (content classification; whole profile omitted when
  the template sets none), `narrative_template.sections[].{section_id,role,fact_ids}`,
  and `target_duration_seconds` as an estimate only.
- **Internal only**: `ScriptPlanner` still decides which empty qa_blocks buckets vimo-ai
  may write itself (EXPLAINER_ELIGIBLE_ROLES / EXPLAINER_RESTRICTED_CATEGORIES) and budgets
  EXPLAINER_ASSUMED_WORD_COUNT words each into `recommended_seconds`. The result is
  `plan["explainer_section_ids"]`, never sent. vimo-ai derives the same eligibility from
  role + category (its `isExplainerEligible`), so the rule is no longer hand-copied to the wire.
- `story_plan.py` rebuilds narrative sections from a whitelist so plans stored before this
  change (still carrying `instruction_type`) cannot leak a stale key.
- Auto-publish behavior is unchanged: NLP still picks the cluster and the estimated duration.
- Deploy together with vimo-ai's `video.contracts.ts` change: either side alone breaks
  create-video-project.
