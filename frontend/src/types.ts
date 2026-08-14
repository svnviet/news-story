export type ClusterStatus = 'developing' | 'active' | 'closed' | 'merged'
export type TrendLevel = 'normal' | 'rising' | 'trending' | 'hot' | 'breaking'
export type FactSheetStatus = 'draft' | 'review' | 'approved' | 'superseded'
export type ScriptStatus = 'draft' | 'needs_review' | 'needs_rewrite' | 'insufficient_data' | 'approved' | 'rendered'

export interface Cluster {
  cluster_id: string
  canonical_title: string
  status: ClusterStatus
  category_id?: string | null
  source_count: number
  article_count: number
  last_activity_at?: string | null
  trend: {
    score: number
    level: TrendLevel
    components?: Record<string, number>
  }
  source_ids?: string[]
  script_status?: string
}

export interface Membership {
  source_item_id?: string
  canonical_url: string
  title_raw: string
  source_id: string
  published_at?: string | null
  similarity_score: number
  assignment_status: string
}

export interface LegacyFact {
  fact_id: string
  sentence: string
  independent_source_count?: number
}

export interface FactSheet {
  _id: string
  cluster_id: string
  revision: number
  status: FactSheetStatus
  confirmed_facts: LegacyFact[]
  single_source_facts: LegacyFact[]
  conflicting_facts: { field: string }[]
  grounding_diagnostics?: unknown[]
}

export interface ScriptValidation {
  passed: boolean
  reason?: string
  max_similarity?: number
  duration_passed?: boolean
  all_claims_cited?: boolean
  errors?: string[]
  [key: string]: unknown
}

export interface ScriptProject {
  project_id: string
  cluster_id: string
  fact_sheet_id: string
  status: ScriptStatus
  content: { title?: string; full_script: string }
  citations: unknown[]
  validation: ScriptValidation
}

export interface VerificationResult {
  passed: boolean
  review_required: boolean
  member_count: number
  pair_count: number
  average_pair_similarity: number
  minimum_pair_similarity: number
  unsupported_source_item_ids: string[]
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

export type VideoJobStatus = 'DRAFT' | 'GENERATING' | 'VIDEO_READY' | 'VIDEO_FAILED' | 'UPLOADING' | 'UPLOAD_FAILED' | 'PUBLISHED'

export interface VideoJob {
  cluster_id: string
  status: VideoJobStatus
  vimo_project_id?: string
  current_stage?: VideoPipelineStage | null
  stage_runs?: StageRun[]
  error_message?: string | null
  video_uri?: string
  duration_seconds?: number
  upload_status?: string
  youtube_url?: string
  story_plan_preview?: Record<string, unknown> | null
}

export interface YoutubeChannel {
  channel_id: string
  title: string
  account_id: string
}

export interface ClusterDetail {
  cluster: Cluster
  memberships: Membership[]
  images: ImageAsset[]
  fact_sheet: FactSheet | null
  script: ScriptProject | null
  video_job: VideoJob | null
  verification: VerificationResult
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
