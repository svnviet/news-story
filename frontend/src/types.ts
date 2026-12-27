export type ClusterStatus = 'developing' | 'active' | 'closed' | 'merged'
export type TrendLevel = 'normal' | 'rising' | 'trending' | 'hot' | 'breaking'
export type FactSheetStatus = 'draft' | 'review' | 'approved' | 'superseded'

export interface Cluster {
  cluster_id: string
  canonical_title: string
  status: ClusterStatus
  category_id?: string | null
  source_count: number
  article_count: number
  last_activity_at?: string | null
  // When the earliest/latest member actually joined this cluster
  // (membership.assigned_at), not when its article was published.
  // last_added_at is the freshness signal -- whether a cluster still
  // counts as "new" is decided by this, not by article publish time.
  first_added_at?: string | null
  last_added_at?: string | null
  trend: {
    score: number
    level: TrendLevel
    components?: Record<string, number>
  }
  source_ids?: string[]
  // Slugs of the editorial cluster-categories ("chinh-sach", ...) this
  // cluster was assigned to by hand (cluster_category_map) -- independent of
  // category_id above.
  cluster_category_ids?: string[]
  script_status?: string
  // Joined from cluster_video_jobs for the list view. video_created_at is
  // set once the render finishes (VIDEO_READY); youtube_published_at only
  // once actually published to YouTube -- both null until then.
  video_status?: string | null
  video_created_at?: string | null
  youtube_published_at?: string | null
  // Set by GroupProposalWorker._flag_followups (pipeline/grouping/
  // followup_matcher.py) when this cluster looks like a resurfacing of an
  // earlier, already-closed cluster about the same event -- pure signal
  // for a human to review, never auto-blocks/auto-merges anything. Absent
  // or empty = nothing flagged.
  possible_followup_of?: FollowupFlag[] | null
}

export interface FollowupFlag {
  cluster_id: string
  score: number | null
  reason_codes: string[]
  flagged_at: string
}

export interface Membership {
  source_item_id?: string
  canonical_url: string
  title_raw: string
  source_id: string
  published_at?: string | null
  similarity_score: number | null
  assignment_status: string
  // Set on a gov/group cluster's articles: the member cluster they belong to.
  via_cluster_id?: string
  via_cluster_title?: string | null
}

export interface LegacyFact {
  fact_id: string
  sentence: string
  independent_source_count?: number
}

export interface FactSheetUnknown {
  type: string
  source_item_id: string
  sentence: string
  note: string
}

export interface FactSheetSourceSummary {
  source_id: string
  source_item_id: string
  contribution: string
}

export interface FactSheetTimelineEntry {
  date: string
  description: string
}

export interface FactSheet {
  _id: string
  cluster_id: string
  revision: number
  status: FactSheetStatus
  event: {
    title: string
    category_id?: string | null
    started_at?: string | null
    last_updated_at?: string | null
  }
  confirmed_facts: LegacyFact[]
  single_source_facts: LegacyFact[]
  conflicting_facts: { field: string }[]
  unknowns: FactSheetUnknown[]
  timeline: FactSheetTimelineEntry[]
  source_summary: FactSheetSourceSummary[]
  grounding_diagnostics?: unknown[]
}

export type ScriptPlanStatus = 'READY_FOR_WRITER' | 'NEEDS_REVIEW' | 'INSUFFICIENT'
export type Certainty = 'corroborated' | 'single_source' | 'attributed' | 'disputed' | 'uncertain'

export interface ScriptPlanItem {
  fact_id: string | null
  sentence_raw: string
  certainty: Certainty
  source_ids: string[]
  citations: unknown[]
  attribution?: { speaker: string }
}

export interface ScriptPlanSection {
  section: string
  instruction: string
  items: ScriptPlanItem[]
}

export interface ScriptPlanExcluded {
  fact_id: string | null
  section: string
  reason: string
}

export interface ScriptPlan {
  script_plan_id: string
  cluster_id: string
  fact_sheet_id: string
  fact_sheet_revision: number
  template_id: string
  category_id?: string | null
  status: ScriptPlanStatus
  duration: {
    mode: string
    preferred_seconds: number
    min_seconds: number
    max_seconds: number
    recommended_seconds: number
  }
  sections: ScriptPlanSection[]
  excluded: ScriptPlanExcluded[]
  constraints: string[]
}

// Shadow pipeline (review-only) -- see backend/docs/scriptplan-generation-flow.html.
// Structurally different from ScriptPlan on purpose: roles are keyed by
// story-structure role id (e.g. "action", "impact"), not fixed section names.
export interface StoryStructureRoleItem {
  fact_id: string | null
  sentence_raw: string
  certainty: Certainty
  source_ids: string[]
}

export interface StoryStructureCandidate {
  id: string
  name: string
  is_fallback: boolean
}

export interface StoryStructurePreview {
  preview_id: string
  cluster_id: string
  fact_sheet_id: string
  fact_sheet_revision: number
  template_id: string
  category_id?: string | null
  status: ScriptPlanStatus | 'ERROR'
  content_analysis?: {
    eligible_fact_count: number
    has_action: boolean
    has_consequence: boolean
    has_conflict: boolean
    has_timeline: boolean
  }
  candidate_structures: StoryStructureCandidate[]
  selected_structure: { id: string; name: string } | null
  roles: Record<string, StoryStructureRoleItem | StoryStructureRoleItem[]>
  excluded: { fact_id: string | null; role: string; reason: string }[]
  // No fact is ever removed to fit duration -- estimated_seconds/exceeds_max
  // are informational only (see backend/pipeline/scripting/story_structure_builder.py).
  duration: {
    preferred_seconds: number
    min_seconds: number
    max_seconds: number
    estimated_seconds: number
    exceeds_max: boolean
  } | null
  generated_at: string
  error?: string
}

export interface VerificationResult {
  passed: boolean
  review_required: boolean
  member_count: number
  pair_count: number
  average_pair_similarity: number | null
  minimum_pair_similarity: number | null
  unsupported_source_item_ids: string[]
  // Members whose facts are switched off (they stay in the cluster); see ClusterService.evaluate_cluster.
  fact_disabled_source_item_ids?: string[]
  fact_core_ok?: boolean
  fact_bar?: number
  contradictions_observed?: string[]
  reason_codes: string[]
}

export interface SourceItemSearchResult {
  _id: string
  title_raw: string
  source_id: string
  published_at?: string | null
  current_cluster_id?: string | null
}

export interface ImageAsset {
  image_url: string
  description?: string
  source_id: string
  rights_status: string
}

export type VideoPipelineStage =
  | 'SCRIPT_GENERATION'
  | 'IMAGE_MAPPING'
  | 'IMAGE_ACQUISITION'
  | 'TTS_GENERATION'
  | 'TIMELINE_ASSEMBLY'
  | 'VIDEO_RENDERING'
  | 'OUTPUT_VALIDATION'

export interface StageRun {
  stage: VideoPipelineStage
  status: string
  errorMessage?: string | null
}

export type VideoJobStatus = 'DRAFT' | 'GENERATING' | 'SCRIPT_READY' | 'VIDEO_READY' | 'VIDEO_FAILED' | 'UPLOADING' | 'UPLOAD_FAILED' | 'PUBLISHED'

// script/video are independent dimensions, not folded into VideoJobStatus --
// a script-generation failure and a render failure are different problems.
// `status` above is kept as a legacy alias (still always populated) for
// upload/publish-related reads that haven't moved to script_status/
// video_status yet -- see backend's VideoJobRepository docstring.
export type ScriptStatus = 'NOT_STARTED' | 'GENERATING' | 'READY_FOR_REVIEW' | 'APPROVED' | 'FAILED'
export type VideoStatus = 'NOT_STARTED' | 'RENDERING' | 'READY' | 'FAILED'

// One human-facing label collapsing script_status/video_status/upload
// status into a single value for simple UI badges -- computed server-side
// on every read (VideoJobRepository._derive_phase), never stored.
export type VideoJobPhase =
  | 'draft'
  | 'script_generating'
  | 'script_review'
  | 'script_failed'
  | 'video_rendering'
  | 'video_ready'
  | 'video_failed'
  | 'uploading'
  | 'upload_failed'
  | 'published'

export interface StoryPlanFact {
  fact_id: string
  statement: string
  source_ids: string[]
  certainty: 'confirmed' | 'probable' | 'uncertain'
}

export interface StoryPlanSource {
  source_id: string
  article_url: string
  title: string
  image_urls: string[]
}

export interface StoryPlanPreview {
  story_plan_id: string
  story_plan_version: number
  language: string
  category: string
  event_type: string
  headline: string
  target_duration_seconds: number
  facts: StoryPlanFact[]
  sources: StoryPlanSource[]
  editorial_profile?: { article_type?: string } | null
}

// story_plan.py::build_story_plan returns {"story_plan": {...}} -- the same
// shape vimo-ai's CreateVideoProjectRequest expects wrapped in -- and
// video_job_repository.py::set_draft stores that wrapper as-is, not
// unwrapped, as story_plan_preview.
export interface StoryPlanPreviewWrapper {
  story_plan: StoryPlanPreview
}

export interface VideoJob {
  cluster_id: string
  status: VideoJobStatus
  phase?: VideoJobPhase
  script_status?: ScriptStatus
  video_status?: VideoStatus
  script_ready_at?: string | null
  script_approved_at?: string | null
  script_failed_at?: string | null
  script_error_message?: string | null
  video_failed_at?: string | null
  video_error_message?: string | null
  story_generation_id?: string
  video_generation_id?: string
  story_generation_count?: number
  script_generation_count?: number
  video_generation_count?: number
  story_generated_at?: string
  video_started_at?: string
  vimo_project_id?: string
  current_stage?: VideoPipelineStage | null
  stage_runs?: StageRun[]
  error_message?: string | null
  video_uri?: string
  duration_seconds?: number
  upload_status?: string
  youtube_url?: string
  story_plan_preview?: StoryPlanPreviewWrapper | null
  template_id?: string | null
}

export interface StoryGeneration {
  story_generation_id: string
  cluster_id: string
  status: string
  fact_sheet_revision?: number | null
  editorial_plan_id?: string | null
  story_plan_snapshot: Record<string, unknown>
  created_at: string
}

export interface VideoGeneration extends VideoJob {
  video_generation_id: string
  story_generation_id: string
  created_at: string
  completed_at?: string | null
  failed_at?: string | null
  script_ready_at?: string | null
  script_snapshot?: GeneratedVideoScript | null
  story_plan_snapshot?: Record<string, unknown>
  status_history?: Array<{ status: string; at: string }>
  publication?: { channel_id: string | null; status: string; url: string | null; error: string | null } | null
}

export interface GenerationHistory {
  stories: StoryGeneration[]
  videos: VideoGeneration[]
}

export interface YoutubeChannel {
  channel_id: string
  title: string
  account_id: string
}

export interface VideoScriptScene {
  scene_id: string
  order: number
  narration: string
  headline: string
  subtitle: string
  fact_ids: string[]
  target_duration_seconds: number
  visual_intent: {
    type: 'documentary_image' | 'information_card'
    subject: string
    location?: string
    keywords: string[]
    avoid?: string[]
  }
}

export interface GeneratedVideoScript {
  story_plan_id: string
  version: number
  language: 'vi-VN'
  estimated_duration_seconds: number
  scenes: VideoScriptScene[]
}

export interface ImageCandidate {
  url: string
  provider?: string | null
  source_article_url?: string | null
  license_status?: string | null
  // Only set when vimo-ai's IMAGE_PROVIDER_MODE=free (Pexels/Pixabay/
  // Wikimedia Commons) -- null for google/fake candidates.
  license_url?: string | null
  author?: string | null
  width?: number | null
  height?: number | null
  // Set on cluster_images entries (see ImageCandidatesResponse) -- the
  // source article's own caption/title for that photo.
  description?: string | null
}

// Already collected from the cluster's own member articles (not a fresh
// vimo-ai search) -- see ImageCandidatesResponse.cluster_images.
export interface ClusterImage {
  url: string
  description?: string | null
}

export interface SceneImageCandidates {
  scene_id: string
  headline: string
  narration: string
  // Editable starting search text for this scene (subject + vimo-ai's
  // LLM-generated visual_intent keywords) -- see ImageMapping.tsx's
  // "Tìm ảnh" button / searchImageCandidates.
  keywords: string
  current_image: ImageCandidate | null
  candidates: ImageCandidate[]
}

// What vimo-ai picked for the video's thumbnail (see
// video_publish_service.py::_thumbnail_info). Every field is null until it
// exists / can be resolved.
export interface ThumbnailInfo {
  text: string | null
  // "<source_id>:<index>" into the story plan's sources[].image_urls.
  image_id: string | null
  // image_id resolved to the actual source image.
  image_url: string | null
  // The finished thumbnail vimo-ai produced (its script's thumbnail_image_url)
  // -- the same URL sent to YouTube. Null until vimo-ai returns one.
  thumbnail_url: string | null
}

export interface ImageCandidatesResponse {
  cluster_id: string
  thumbnail: ThumbnailInfo
  // Cluster-wide, not per-scene -- images already collected from this
  // cluster's own member articles, offered as a third pick alongside a
  // scene's current image and vimo-ai's fresh web search.
  cluster_images: ClusterImage[]
  scenes: SceneImageCandidates[]
}

export interface ImageSearchResponse {
  cluster_id: string
  scenes: { scene_id: string; candidates: ImageCandidate[] }[]
}

// A saved "Lưu lựa chọn" from ImageMapping.tsx -- see saveImageSelection/
// getImageSelection. Order matters (fed to vimo-ai's round-robin
// provided-images pool in this order, see story_plan.py).
export interface ImageSelection {
  cluster_id: string
  selections: { scene_id: string; image_url: string }[]
  script_image_mapping_count?: number
}

export interface ClusterDetail {
  cluster: Cluster
  memberships: Membership[]
  // Tin360's /news/<id> landing page for the newest article in this cluster --
  // set by dashboard_service.py::cluster_detail via NewsCollectionClient.
  landing_url: string | null
  // Shortened (LinkFlow) version of landing_url with utm tags -- the exact
  // link that goes into the published video's description, see
  // docs/youtube-shorts-cta-link.md. Null if the cluster has no landing
  // page yet.
  cta_link: string | null
  images: ImageAsset[]
  fact_sheet: FactSheet | null
  script_plan: ScriptPlan | null
  video_job: VideoJob | null
  publications: ClusterPublication[]
  verification: VerificationResult
}

export type ClusterGroupStatus = 'proposed' | 'approved' | 'rejected' | 'materialized'

// "same_event": ClusterGroupMatcher believes the member clusters are the
// SAME real-world event (split across days/sources). "topic_series":
// TopicMatcher found different events sharing a theme (e.g. several
// distinct workplace-accident stories) -- never auto-resolved, always
// needs a human Approve/Reject. See pipeline/grouping/worker.py.
export type ClusterGroupType = 'same_event' | 'topic_series'

export interface ClusterGroupMatch {
  cluster_id: string
  score: number | null
  reason_codes: string[]
}

// Just enough of a member cluster for the review UI -- never includes the
// full Cluster shape, so a stale/deleted member (missing: true) can't crash
// the page. See ClusterGroupingService._member_summary.
export interface ClusterGroupMember {
  cluster_id: string
  canonical_title: string | null
  category_id: string | null
  article_count: number | null
  status: string | null
  missing?: boolean
}

// pipeline/grouping/ -- a proposed/approved merge of same-event clusters
// into one synthetic cluster for a long-form video (see
// services/cluster_grouping_service.py). materialized_cluster_id, once set,
// is a real cluster_id usable anywhere a Cluster is -- e.g. navigate to
// `/clusters/${materialized_cluster_id}` to see its generated video.
export interface ClusterGroup {
  group_id: string
  status: ClusterGroupStatus
  // Missing on a group created before this field existed -- treat as
  // 'same_event', the only type that existed then.
  group_type?: ClusterGroupType
  seed_cluster_id: string
  member_cluster_ids: string[]
  canonical_title: string | null
  category_id: string | null
  match_details: ClusterGroupMatch[]
  materialized_cluster_id: string | null
  created_at: string
  updated_at: string
  members: ClusterGroupMember[]
}

export interface ClusterPublication {
  publication_id: string
  cluster_id: string
  platform: string
  destination_id?: string | null
  schedule_id?: string | null
  schedule_item_id?: string | null
  status: 'reserved' | 'uploading' | 'published' | 'failed' | 'cancelled'
  attempts: number
  upload_job_id?: string | null
  external_post_id?: string | null
  public_url?: string | null
  last_error?: string | null
  created_at: string
  updated_at: string
  published_at?: string | null
}

// GET /story-intelligence/cluster-categories -- editorial menus ("Chính
// sách", ...), see services/cluster_category_service.py.
export interface ClusterCategory {
  category_id: string
  name: string
  cluster_count: number
}

export interface CategoryClusterRow {
  cluster_id: string
  canonical_title: string | null
  status: string | null
  category_id: string | null
  article_count: number
  source_count: number
  trend: { score?: number; level?: string }
  last_activity_at: string | null
  assigned_at: string | null
  package: ClusterPackage
  gov_document_numbers: string[]
  member_count: number
  // The news clusters attached to a gov cluster, biggest coverage first.
  related: RelatedCluster[]
  // false = a gov cluster without enough on-topic facts: kept, not offered to auto-publish
  video_ready?: boolean | null
  video_blocker?: string | null
}

export interface RelatedCluster {
  cluster_id: string
  canonical_title: string | null
  article_count: number
  source_count: number
  last_activity_at: string | null
}

// Where a cluster in an editorial category comes from: gov = rooted in a
// government document (related news attached as members).
export type ClusterPackage = 'gov' | 'football' | 'other'

export interface CategoryClustersResponse {
  category: { category_id: string; name: string }
  clusters: CategoryClusterRow[]
  page: number
  total_pages: number
  total: number
  packages: Record<ClusterPackage, number>
}

export interface DashboardStats {
  unprocessed: number
  clusters: number
  developing: number
  trending: number
  review: number
  category_review: number
  script_draft: number
  script_review: number
  script_insufficient: number
}

export interface DashboardResponse {
  clusters: Cluster[]
  stats: DashboardStats
  categories: string[]
  page: number
  total_pages: number
  total_clusters: number
}

// A script template a schedule slot can be pointed at -- discovered from
// pipeline/scripting/templates/*.yaml via GET .../auto-publish/templates,
// not hardcoded, so a new YAML file is pickable without a frontend rebuild.
export interface AvailableTemplate {
  template_id: string
  name: string
  duration?: { preferred_seconds: number; min_seconds: number; max_seconds: number }
}

// A schedule is fully self-contained -- no separate master enabled switch
// or "videos/day" cap, "videos/day" is simply how many (schedule, time)
// pairs are enabled. Can fire at several VN local clock times (`times`).
// `schedule_id` is the identifying key; `times` can be edited in place via
// PUT (see AutoPublishScheduleDetail.tsx) without changing identity.
export interface ScheduleItemConfig {
  schedule_item_id?: string | null
  schedule_time_id?: string | null
  time: string
  template_id: string | null
  enabled: boolean
  min_articles: number
  min_images: number
  // null = any category (previous, still-default behavior). Pinning a
  // category lets several daily items spread across topics instead of
  // every slot competing purely on trend score -- see selector.py's
  // find_eligible_cluster.
  category_id?: string | null
  // Editorial cluster-category (e.g. "chinh-sach"): only clusters filed under
  // it are picked. Independent of category_id; null = no restriction.
  cluster_category_id?: string | null
}

export interface ScheduleConfig {
  schedule_id: string
  enabled: boolean
  platform: string
  // A channel belongs to exactly one schedule aggregate; items cannot override it.
  channel_id: string | null
  // "news": items run at their clock times. "football": videos finished by
  // news-nlp-sports go out at the time that service sets; no items.
  source: 'news' | 'football'
  items: ScheduleItemConfig[]
}

// Body for POST/PUT .../auto-publish/schedules -- everything except the
// server-assigned schedule_id.
export type ScheduleInput = Omit<ScheduleConfig, 'schedule_id'>

export type AutoPublishSlotStatus =
  | 'pending_selection'
  | 'generating'
  | 'ready'
  | 'uploading'
  | 'published'
  | 'failed'
  | 'missed'

export interface AutoPublishSlot {
  _id: string
  date: string
  slot_time: string
  status: AutoPublishSlotStatus
  cluster_id: string | null
  // Absent on slots created before these fields existed (the legacy
  // single-schedule model) -- filter defensively rather than assuming
  // presence.
  schedule_id?: string
  schedule_item_id?: string
  platform?: string
  channel_id?: string | null
  template_id?: string
  youtube_url?: string | null
  // Facebook slots: the published Reel.
  public_url?: string | null
  last_error?: string | null
  // Set by the "Chạy ngay" button -- the worker then ignores this slot's
  // clock-time gates.
  run_now?: boolean
  // Bumped on every status change -- for a terminal slot (published/failed)
  // this is effectively when that happened, since nothing touches it after.
  updated_at?: string
}

export const JOB_QUEUES = ['cluster_jobs', 'context_jobs', 'verification_jobs', 'script_jobs', 'media_jobs'] as const
export type JobQueue = (typeof JOB_QUEUES)[number]

// One durable-queue job (job_worker.py::MongoJobWorker) -- identity fields
// (cluster_id/source_item_id/etc.) vary by queue, so this only pins the
// shape shared by all of them plus an index signature for the rest.
export interface Job {
  _id: string
  queue: JobQueue
  status: string
  priority: number
  attempts: number
  queued_at?: string | null
  started_at?: string | null
  finished_at?: string | null
  updated_at?: string | null
  result?: unknown
  last_error?: string | null
  cluster_id?: string | null
  source_item_id?: string | null
  [key: string]: unknown
}

export interface JobListResponse {
  jobs: Job[]
  page: number
  total_pages: number
  total: number
}

export interface GoogleTrendReviewSummary {
  matches: number
  trends: number
  clusters: number
  assisted_memberships: number
  average_abs_impact: number
  promoted_to_trending: number
}

export interface GoogleTrendReviewRow {
  trend_id: string
  keyword: string
  geo: string
  google_trends_url: string
  cluster_id: string
  cluster_title: string
  cluster_status: string
  article_count: number
  match_score: number
  matched_terms: string[]
  traffic_value: number
  organic_score: number
  google_score: number
  final_score: number
  ranking_impact: number
  google_weight: number
  assisted_membership_count: number
  clusters_for_trend: number
  review_flags: string[]
  matched_at?: string | null
}

export interface GoogleTrendReviewResponse {
  summary: GoogleTrendReviewSummary
  rows: GoogleTrendReviewRow[]
}

// GET /story-intelligence/system-stats -- services/system_stats_service.py's
// SystemStatsService.snapshot(). Ops-level counts across the whole system,
// separate from DashboardResponse above (which lists individual clusters for
// an editor to review). Every `by_status` map's keys are whatever status
// values actually exist right now -- not a fixed enum -- so the page renders
// them generically instead of hardcoding one.
export interface SystemStats {
  generated_at: string
  clusters: {
    total: number
    by_status: Record<string, number>
    materialized_groups: number
    folded_into_group: number
  }
  cluster_groups: {
    by_status: Record<string, number>
  }
  video_jobs: {
    total: number
    by_status: Record<string, number>
  }
  publications: {
    by_status: Record<string, number>
    published_today: number
  }
  auto_publish: {
    schedules_total: number
    schedules_enabled: number
    slots_today_by_status: Record<string, number>
  }
  job_queues: Record<string, Record<string, number>>
}

// GET /story-intelligence/traffic-stats -- services/traffic_stats_service.py.
// Real readers vs bots, from the beacons and page hits news-collection records.
export interface TrafficStats {
  generated_at: string
  days: number
  all_time?: boolean
  visitors: { human: number; unengaged: number; bot: number; total: number }
  human_pageviews: number
  avg_active_seconds: number
  avg_max_scroll: number
  daily: {
    day: string
    human_visitors: number
    human_pageviews: number
    unengaged_visitors: number
    bot_visitors: number
    hits_by_class: Record<string, number>
  }[]
  hits_by_class: Record<string, number>
  referrers: Record<string, number>
  countries: Record<string, number>
  top_pages: { path: string; pageviews: number; visitors: number }[]
  google: {
    verified_hits: number
    fake_hits: number
    daily: { day: string; count: number }[]
    top_paths: { path: string; count: number }[]
    robots_fetches: number
    sitemap_fetches: number
    organic_human_visitors: number
  }
  coverage: { browser_hits: number; pageview_events: number }
  // From nginx's access log only: browser-looking visitors that did / did not
  // fetch any static file after the page (real browsers do, most crawlers don't).
  browser_log_signal: {
    with_assets: { visitors: number; pages: number }
    page_only: { visitors: number; pages: number }
  }
}

// Weekly recap groups (backend services/recap_group_service.py). Kept apart
// from ClusterGroup on purpose: a recap never merges clusters, it only orders
// already-published videos and hands them to vimo-ai to be joined.
export type RecapGroupStatus = 'draft' | 'sent' | 'rendering' | 'completed' | 'failed' | 'cancelled' | 'merged'

export interface RecapMember {
  cluster_id: string
  video_project_id: string
  chapter_id?: string | null
  chapter_title?: string | null
  canonical_title?: string | null
  category_id?: string | null
  youtube_url?: string | null
  duration_seconds?: number | null
  source_changed?: boolean
  missing?: boolean
}

export interface RecapGroup {
  group_id: string
  group_type: 'weekly_recap'
  status: RecapGroupStatus
  revision: number
  title: string
  week?: string | null
  period?: { from: string; to: string } | null
  chapters: { chapter_id: string; title: string }[]
  // `members` (titles, durations) only comes with the detail response;
  // the list returns the bare `items` (cluster_id, video_project_id, ...).
  members?: RecapMember[]
  items?: { cluster_id: string }[]
  vimo?: {
    composition_id?: string | null
    status?: string | null
    sent_at?: string | null
    completed_at?: string | null
    failure?: { code?: string; message?: string } | null
  } | null
  created_by?: string
  created_at?: string
}

// news-nlp-sports clusters, via story-api's /story-intelligence/football/*
// (the frontend never talks to the football service itself).
export type FootballHandoff = 'send' | 'send_with_caveats' | 'reject' | null

export interface FootballClusterRow {
  cluster_id: string
  event_type: string
  title: string | null
  teams: string[]
  event_date?: string | null
  key: Record<string, string>
  member_count: number
  first_published_at: string | null
  last_published_at: string | null
  handoff: FootballHandoff
  roles?: string[]
}

export interface FootballClustersResponse {
  cluster_version: string | null
  clusters: FootballClusterRow[]
  page: number
  total: number
  total_pages: number
}

export interface FootballStoryRow {
  cluster_id: string
  event_type: string
  summary: string | null
  handoff: FootballHandoff
  validity: 'valid' | 'expired' | 'unknown' | string
  valid_until: string | null
  created_at: string | null
  caveats: string[]
}

export interface FootballStoriesResponse {
  cluster_version: string | null
  stories: FootballStoryRow[]
  page: number
  total: number
  total_pages: number
}

export interface FootballTeam {
  team_id: string
  name: string
  cluster_count: number
  by_event_type: Record<string, number>
  last_published_at: string | null
}

export interface FootballTeamsResponse {
  cluster_version: string | null
  teams: FootballTeam[]
  total: number
}

export type FootballUploadStatus = 'uploaded' | 'uploading' | 'failed' | 'due' | 'scheduled' | 'expired'

export interface FootballVideoRow {
  video_project_id: string
  cluster_id: string | null
  content_type: string | null
  title: string
  match: string
  kickoff_utc: string | null
  completed_at: string | null
  upload_status: FootballUploadStatus
  publish_at: string | null
  publish_expires_at: string | null
  // When it goes out (scheduled / due) or when it went out (uploaded).
  expected_upload_at: string | null
  youtube_url: string | null
  last_error: string | null
  file_path: string
}

export interface FootballVideosResponse {
  videos: FootballVideoRow[]
  page: number
  total: number
  total_pages: number
  counts: Partial<Record<FootballUploadStatus, number>>
  next_upload_at: string | null
  upload_enabled: boolean
  channel_id: string | null
}
