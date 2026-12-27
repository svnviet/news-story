import type { AutoPublishSlot, AvailableTemplate, CategoryClustersResponse, ClusterCategory, ClusterDetail, ClusterGroup, DashboardResponse, FootballClustersResponse, FootballStoriesResponse, FootballTeamsResponse, FootballVideosResponse, GeneratedVideoScript, GoogleTrendReviewResponse, ImageCandidatesResponse, ImageSearchResponse, ImageSelection, Job, JobListResponse, JobQueue, RecapGroup, ScheduleConfig, ScheduleInput, ScriptPlan, SourceItemSearchResult, StoryStructurePreview, SystemStats, TrafficStats, VerificationResult, VideoJob, YoutubeChannel } from './types'

// Calls story_intelligence's FastAPI service (CORS enabled server-side in
// story_intelligence/api/app.py). See .env.example. window.__ENV__ (public/
// env.js) wins when set -- that's how the Docker image gets pointed at a
// different API per deploy without a rebuild, since import.meta.env is
// baked in at build time. STORY_API_URL="" (the empty string, distinct from
// unset) means "same origin" -- nginx.conf proxies the API paths to
// story-api internally, so the browser never needs a direct route to it.
const configuredUrl = window.__ENV__?.STORY_API_URL
const BASE_URL = (configuredUrl !== undefined ? configuredUrl : (import.meta.env.VITE_STORY_API_URL || 'http://127.0.0.1:8002')).replace(/\/$/, '')
// No API token in the browser: anything shipped to it is public. The proxy in
// front of story-api marks dashboard requests instead (nginx /story-api/ sets
// X-Story-Ui-Proxy; backend api/auth.py, STORY_API_TRUST_UI_PROXY).

export class ApiError extends Error {
  status: number
  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

export interface PipelineJob {
  job_id: string
  status: 'pending' | 'queued' | 'processing' | 'completed' | 'insufficient_data' | 'failed'
  cluster_id?: string
  stage?: string
  stages?: Record<string, string>
}

// bson.json_util (server side) encodes ObjectId/datetime as MongoDB extended
// JSON: {"$oid": "..."} / {"$date": "..."}. Unwrap both to plain strings so
// components can treat every id/date as a normal string.
function unwrap(value: unknown): unknown {
  if (Array.isArray(value)) return value.map(unwrap)
  if (value && typeof value === 'object') {
    const obj = value as Record<string, unknown>
    if (typeof obj.$oid === 'string') return obj.$oid
    if ('$date' in obj) {
      const raw = obj.$date
      if (typeof raw === 'string') return raw
      if (raw && typeof raw === 'object' && typeof (raw as Record<string, unknown>).$numberLong === 'string') {
        return new Date(Number((raw as Record<string, unknown>).$numberLong)).toISOString()
      }
      return raw
    }
    const out: Record<string, unknown> = {}
    for (const key of Object.keys(obj)) out[key] = unwrap(obj[key])
    return out
  }
  return value
}

const TOKEN_KEY = 'storyApiToken'

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const headers: Record<string, string> = { 'content-type': 'application/json' }
  // Reads work through the UI proxy without a token; changes need the admin
  // token, asked for once and kept in this browser.
  const send = () => {
    const token = localStorage.getItem(TOKEN_KEY)
    return fetch(`${BASE_URL}${path}`, { ...init, headers: { ...headers, ...(token ? { 'x-story-api-token': token } : {}), ...(init?.headers as Record<string, string> | undefined) } })
  }
  let response: Response
  try {
    response = await send()
    if (response.status === 401) {
      const token = window.prompt('Nhập STORY_API_TOKEN để thực hiện thao tác này')?.trim()
      if (token) {
        localStorage.setItem(TOKEN_KEY, token)
        response = await send()
      }
    }
  } catch {
    throw new ApiError(0, `Không kết nối được tới story_intelligence API tại ${BASE_URL}. Service có đang chạy không?`)
  }
  const text = await response.text()
  let parsed: unknown = null
  try {
    parsed = text ? unwrap(JSON.parse(text)) : null
  } catch {
    // Non-JSON body -- e.g. an HTML error page from a proxy/redirect that
    // never reached this API at all. Surface it as an ApiError instead of
    // letting the raw SyntaxError escape unwrapped (ActionButton then shows
    // a useless generic fallback message with no clue what happened).
    throw new ApiError(response.status, `Phản hồi không hợp lệ từ server (không phải JSON, status ${response.status}).`)
  }
  if (!response.ok) {
    const detail = parsed && typeof parsed === 'object' && 'detail' in (parsed as Record<string, unknown>)
      ? String((parsed as Record<string, unknown>).detail)
      : `Request failed with status ${response.status}`
    throw new ApiError(response.status, detail)
  }
  return parsed as T
}

export interface DashboardParams {
  status?: string
  trend_level?: string
  category?: string
  script_status?: string
  date_from?: string
  date_to?: string
  // Separate from date_from/date_to (article publish-date range): filters
  // by when a member last joined the cluster (last_added_at).
  added_from?: string
  added_to?: string
  min_articles?: number
  page?: number
}

export function getDashboard(params: DashboardParams = {}): Promise<DashboardResponse> {
  const query = new URLSearchParams()
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== '') query.set(key, String(value))
  }
  const qs = query.toString()
  return request(`/story-intelligence/dashboard${qs ? `?${qs}` : ''}`)
}

// Editorial cluster-categories ("Chính sách", ...): hand-assigned,
// many-to-many, independent of the pipeline's own category_id.
export function listClusterCategories(): Promise<ClusterCategory[]> {
  return request('/story-intelligence/cluster-categories')
}

export function listCategoryClusters(categoryId: string, page = 1, pkg?: string): Promise<CategoryClustersResponse> {
  const scope = pkg ? `&package=${encodeURIComponent(pkg)}` : ''
  return request(`/story-intelligence/cluster-categories/${encodeURIComponent(categoryId)}/clusters?page=${page}${scope}`)
}

export function listFootballClusters(page = 1, eventType?: string, order = 'recent', teamId?: string, role?: string): Promise<FootballClustersResponse> {
  const params = new URLSearchParams({ page: String(page), order })
  if (eventType) params.set('event_type', eventType)
  if (teamId) params.set('team_id', teamId)
  if (teamId && role) params.set('role', role)
  return request(`/story-intelligence/football/clusters?${params.toString()}`)
}

export function listFootballStories(page = 1, validity?: string, teamId?: string): Promise<FootballStoriesResponse> {
  const params = new URLSearchParams({ page: String(page) })
  if (validity) params.set('validity', validity)
  if (teamId) params.set('team_id', teamId)
  return request(`/story-intelligence/football/stories?${params.toString()}`)
}

export function listFootballVideos(page = 1, status?: string): Promise<FootballVideosResponse> {
  const params = new URLSearchParams({ page: String(page) })
  if (status) params.set('status', status)
  return request(`/story-intelligence/football/videos?${params.toString()}`)
}

export function listFootballTeams(): Promise<FootballTeamsResponse> {
  return request('/story-intelligence/football/teams')
}

export function listFootballClusterVideos(clusterId: string): Promise<{ total: number; items: Record<string, any>[] }> {
  return request(`/story-intelligence/football/clusters/${encodeURIComponent(clusterId)}/videos`)
}

// Plain URL for a <video> src (the route is token-free, see backend api/auth.py);
// `filePath` is the `video.file_path` story-api returned for the item.
export function getFootballVideoFileUrl(filePath: string): string {
  return `${BASE_URL}${filePath}`
}

export function getFootballCluster(clusterId: string): Promise<Record<string, any>> {
  return request(`/story-intelligence/football/clusters/${encodeURIComponent(clusterId)}`)
}

export function getFootballStory(clusterId: string): Promise<Record<string, any>> {
  return request(`/story-intelligence/football/stories/${encodeURIComponent(clusterId)}`)
}

export function assignClusterCategory(clusterId: string, categoryId: string): Promise<unknown> {
  return request(`/story-intelligence/clusters/${encodeURIComponent(clusterId)}/cluster-categories/${encodeURIComponent(categoryId)}`, { method: 'PUT' })
}

export function removeClusterCategory(clusterId: string, categoryId: string): Promise<unknown> {
  return request(`/story-intelligence/clusters/${encodeURIComponent(clusterId)}/cluster-categories/${encodeURIComponent(categoryId)}`, { method: 'DELETE' })
}

// System Stats dashboard (separate page/service from the editorial
// dashboard above) -- see services/system_stats_service.py.
export function getSystemStats(): Promise<SystemStats> {
  return request('/story-intelligence/system-stats')
}

// Traffic Stats page -- see services/traffic_stats_service.py.
// days = 0 asks for all recorded history.
export function getTrafficStats(days = 7): Promise<TrafficStats> {
  return request(`/story-intelligence/traffic-stats?days=${days}`)
}

export function getGoogleTrendsReview(params: { review_only?: boolean; min_abs_impact?: number } = {}): Promise<GoogleTrendReviewResponse> {
  const query = new URLSearchParams()
  if (params.review_only) query.set('review_only', 'true')
  if (params.min_abs_impact) query.set('min_abs_impact', String(params.min_abs_impact))
  const qs = query.toString()
  return request(`/story-intelligence/google-trends/review${qs ? `?${qs}` : ''}`)
}

export function getClusterDetail(clusterId: string): Promise<ClusterDetail> {
  return request(`/story-intelligence/clusters/${encodeURIComponent(clusterId)}/detail`)
}

// selectedFactIds: editor's include/exclude pick from the fact sheet (see
// LayerDetail-style checklist in VideoPipeline.tsx). Omit to let
// ScriptPlanner auto-select as before; an empty array is a deliberate
// "include nothing" selection, not "no selection" -- so this stays
// undefined-by-default, never defaulted to [].
export function previewStoryPlan(clusterId: string, selectedFactIds?: string[], templateId?: string): Promise<VideoJob> {
  return request(`/story-intelligence/clusters/${encodeURIComponent(clusterId)}/video/preview`, {
    method: 'POST',
    body: JSON.stringify({
      ...(selectedFactIds !== undefined ? { selected_fact_ids: selectedFactIds } : {}),
      ...(templateId !== undefined ? { template_id: templateId } : {}),
    }),
  })
}

export function createVideo(clusterId: string): Promise<VideoJob> {
  return request(`/story-intelligence/clusters/${encodeURIComponent(clusterId)}/video/create`, { method: 'POST' })
}

export function retryVideo(clusterId: string): Promise<VideoJob> {
  return request(`/story-intelligence/clusters/${encodeURIComponent(clusterId)}/video/retry`, { method: 'POST' })
}

// Unlike retryVideo, works even when the job isn't VIDEO_FAILED -- e.g. vimo-ai
// reports the project COMPLETED (job stuck at VIDEO_READY) but the render file
// is actually missing from its storage. Always forces a fresh VIDEO_RENDERING.
export function rebuildVideo(clusterId: string): Promise<VideoJob> {
  return request(`/story-intelligence/clusters/${encodeURIComponent(clusterId)}/video/rebuild`, { method: 'POST' })
}

export function getGeneratedVideoScript(clusterId: string): Promise<GeneratedVideoScript> {
  return request(`/story-intelligence/clusters/${encodeURIComponent(clusterId)}/video/script`)
}

export function getImageCandidates(clusterId: string): Promise<ImageCandidatesResponse> {
  return request(`/story-intelligence/clusters/${encodeURIComponent(clusterId)}/video/images/candidates`)
}

// Re-searches vimo-ai for just the given scenes, using the editor's own
// edited keywords instead of the script's visual_intent default -- the
// "Tìm ảnh" button in ImageMapping.tsx. Blank keywords are dropped
// server-side, not sent upstream.
export function searchImageCandidates(clusterId: string, scenes: { scene_id: string; keywords: string }[]): Promise<ImageSearchResponse> {
  return request(`/story-intelligence/clusters/${encodeURIComponent(clusterId)}/video/images/search`, {
    method: 'POST',
    body: JSON.stringify({ scenes }),
  })
}

// "Lưu lựa chọn" -- persists reusable cluster-level picks and also creates
// project-scoped script-scene mappings for the Vimo script under review.
// The reusable list is still fed to a future StoryPlan as a round-robin pool.
export function saveImageSelection(clusterId: string, selections: { scene_id: string; image_url: string }[]): Promise<ImageSelection> {
  return request(`/story-intelligence/clusters/${encodeURIComponent(clusterId)}/video/images/selection`, {
    method: 'PUT',
    body: JSON.stringify({ selections }),
  })
}

export function getImageSelection(clusterId: string): Promise<ImageSelection | null> {
  return request(`/story-intelligence/clusters/${encodeURIComponent(clusterId)}/video/images/selection`)
}

// Starts Vimo's render-assemble flow with the project-scoped mappings saved
// by the manual image-review page.
export function renderAssembleFromSavedImageSelections(clusterId: string): Promise<{ job: VideoJob; vimo?: unknown; rendered: boolean }> {
  return request(`/story-intelligence/clusters/${encodeURIComponent(clusterId)}/video/render-assemble`, { method: 'POST' })
}

// Plain URL, not a request() call -- this is a <video> src. GET .../video/file
// needs no token on the backend (api/auth.py), so it plays either way.
export function getVideoFileUrl(clusterId: string, options: { download?: boolean } = {}): string {
  const qs = options.download ? '?download=1' : ''
  return `${BASE_URL}/story-intelligence/clusters/${encodeURIComponent(clusterId)}/video/file${qs}`
}

export function getGenerationHistory(clusterId: string): Promise<import('./types').GenerationHistory> {
  return request(`/story-intelligence/clusters/${encodeURIComponent(clusterId)}/generations`)
}

export function getVideoGeneration(clusterId: string, videoGenerationId: string): Promise<import('./types').VideoGeneration> {
  return request(`/story-intelligence/clusters/${encodeURIComponent(clusterId)}/videos/${encodeURIComponent(videoGenerationId)}`)
}

export function getGenerationVideoFileUrl(clusterId: string, videoGenerationId: string, download = false): string {
  const base = `${BASE_URL}/story-intelligence/clusters/${encodeURIComponent(clusterId)}/videos/${encodeURIComponent(videoGenerationId)}/file`
  return download ? `${base}?download=true` : base
}

export function approveVideoScript(clusterId: string): Promise<VideoJob> {
  return request(`/story-intelligence/clusters/${encodeURIComponent(clusterId)}/video/approve-script`, { method: 'POST' })
}

export function listYoutubeChannels(): Promise<YoutubeChannel[]> {
  return request('/story-intelligence/youtube-channels')
}

export function listFacebookChannels(): Promise<YoutubeChannel[]> {
  return request('/story-intelligence/facebook-channels')
}

// Only 'youtube' actually works today -- see VideoPublishService.upload's
// SUPPORTED_UPLOAD_PLATFORMS. 'facebook'/'tiktok' exist here so the UI can
// show them as upcoming options; calling with one of those gets a clear
// 409 back, not a broken/silent request.
export type UploadPlatform = 'youtube' | 'facebook' | 'tiktok'

export function uploadVideo(clusterId: string, platform: UploadPlatform, channelId?: string): Promise<unknown> {
  return request(`/story-intelligence/clusters/${encodeURIComponent(clusterId)}/video/upload-youtube`, {
    method: 'POST',
    body: JSON.stringify({ channel_id: channelId || null, platform }),
  })
}

export function uploadGenerationVideo(clusterId: string, videoGenerationId: string, channelId: string): Promise<unknown> {
  return request(`/story-intelligence/clusters/${encodeURIComponent(clusterId)}/videos/${encodeURIComponent(videoGenerationId)}/upload-youtube`, {
    method: 'POST',
    body: JSON.stringify({ channel_id: channelId }),
  })
}

// pipeline/grouping/ -- combines same-event clusters into one synthetic
// cluster for a long-form video. seedClusterId is any existing cluster;
// the backend finds other open clusters that look like the same event
// (entity/keyword overlap) and proposes them as members for a human to
// review before approve() actually merges their fact sheets.
export function proposeClusterGroup(seedClusterId: string, groupType?: ClusterGroup['group_type']): Promise<ClusterGroup> {
  return request('/story-intelligence/cluster-groups', {
    method: 'POST',
    body: JSON.stringify({
      seed_cluster_id: seedClusterId,
      ...(groupType ? { group_type: groupType } : {}),
    }),
  })
}

export function listClusterGroups(status?: ClusterGroup['status'] | '', groupType?: ClusterGroup['group_type'] | ''): Promise<ClusterGroup[]> {
  const params = new URLSearchParams()
  if (status) params.set('status', status)
  if (groupType) params.set('group_type', groupType)
  const qs = params.toString() ? `?${params.toString()}` : ''
  return request(`/story-intelligence/cluster-groups${qs}`)
}

export function getClusterGroup(groupId: string): Promise<ClusterGroup> {
  return request(`/story-intelligence/cluster-groups/${encodeURIComponent(groupId)}`)
}

// Merges every member's latest fact sheet into one synthetic cluster +
// fact sheet (GroupMaterializer) and folds the members so auto-publish
// stops offering them standalone. Idempotent once already materialized.
export function approveClusterGroup(groupId: string): Promise<ClusterGroup> {
  return request(`/story-intelligence/cluster-groups/${encodeURIComponent(groupId)}/approve`, { method: 'POST' })
}

export function rejectClusterGroup(groupId: string): Promise<ClusterGroup> {
  return request(`/story-intelligence/cluster-groups/${encodeURIComponent(groupId)}/reject`, { method: 'POST' })
}

export function recalculateVerification(clusterId: string): Promise<VerificationResult> {
  return request(`/story-intelligence/clusters/${encodeURIComponent(clusterId)}/verification/recalculate`, { method: 'POST' })
}

export function searchSourceItems(query: string, excludeClusterId: string): Promise<SourceItemSearchResult[]> {
  const params = new URLSearchParams({ q: query, exclude_cluster_id: excludeClusterId })
  return request(`/story-intelligence/source-items/search?${params.toString()}`)
}

export function addMembership(clusterId: string, sourceItemId: string): Promise<unknown> {
  return request(`/story-intelligence/clusters/${encodeURIComponent(clusterId)}/memberships`, {
    method: 'POST',
    body: JSON.stringify({ source_item_id: sourceItemId }),
  })
}

export function removeMembership(clusterId: string, sourceItemId: string): Promise<unknown> {
  return request(
    `/story-intelligence/clusters/${encodeURIComponent(clusterId)}/memberships/${encodeURIComponent(sourceItemId)}`,
    { method: 'DELETE' },
  )
}

export function getPipelineJob(jobId: string): Promise<PipelineJob> {
  return request(`/story-intelligence/pipeline-jobs/${encodeURIComponent(jobId)}`)
}

async function waitForPipelineJob(jobId: string): Promise<PipelineJob> {
  for (let attempt = 0; attempt < 60; attempt += 1) {
    const run = await getPipelineJob(jobId)
    if (['completed', 'insufficient_data', 'failed'].includes(run.status)) return run
    await new Promise((resolve) => window.setTimeout(resolve, 500))
  }
  throw new ApiError(408, 'Pipeline vẫn đang xử lý. Vui lòng tải lại sau.')
}

export async function generateFactSheet(clusterId: string): Promise<PipelineJob> {
  const job = await request<PipelineJob>(`/story-clusters/${encodeURIComponent(clusterId)}/fact-sheet`, { method: 'POST' })
  return waitForPipelineJob(job.job_id)
}

export function getScriptPlan(clusterId: string): Promise<ScriptPlan> {
  return request(`/story-intelligence/clusters/${encodeURIComponent(clusterId)}/script-plan`)
}

export function generateScriptPlan(clusterId: string, templateId?: string): Promise<ScriptPlan> {
  const qs = templateId ? `?template_id=${encodeURIComponent(templateId)}` : ''
  return request(`/story-intelligence/clusters/${encodeURIComponent(clusterId)}/script-plan/generate${qs}`, { method: 'POST' })
}

export interface FactSelectionRecord {
  cluster_id: string
  template_id: string
  fact_ids: string[]
}

// The editor's manual fact pick for one (cluster, template) pair on "Tạo
// story chi tiết" (FactSelection.tsx) -- saved independently of ever
// clicking "Tạo Story...", so switching templates back and forth doesn't
// lose a pick that was never submitted. Returns null if nothing was ever
// saved for this template yet (not an error -- the page falls back to the
// pipeline's own recommendation).
export function getFactSelection(clusterId: string, templateId: string): Promise<FactSelectionRecord | null> {
  return request(`/story-intelligence/clusters/${encodeURIComponent(clusterId)}/fact-selection?template_id=${encodeURIComponent(templateId)}`)
}

export function saveFactSelection(clusterId: string, templateId: string, factIds: string[]): Promise<FactSelectionRecord> {
  return request(`/story-intelligence/clusters/${encodeURIComponent(clusterId)}/fact-selection`, {
    method: 'POST',
    body: JSON.stringify({ template_id: templateId, fact_ids: factIds }),
  })
}

// Shadow pipeline (review-only, see backend/docs/scriptplan-generation-flow.html) --
// writes to its own collection, never read by the production ScriptPlan flow above.
export function getStoryStructurePreview(clusterId: string): Promise<StoryStructurePreview> {
  return request(`/story-intelligence/clusters/${encodeURIComponent(clusterId)}/story-structure-preview`)
}

export function generateStoryStructurePreview(clusterId: string, templateId?: string): Promise<StoryStructurePreview> {
  const qs = templateId ? `?template_id=${encodeURIComponent(templateId)}` : ''
  return request(`/story-intelligence/clusters/${encodeURIComponent(clusterId)}/story-structure-preview/generate${qs}`, { method: 'POST' })
}

export function listAutoPublishSchedules(): Promise<ScheduleConfig[]> {
  return request('/story-intelligence/auto-publish/schedules')
}

export function getAutoPublishSchedule(scheduleId: string): Promise<ScheduleConfig> {
  return request(`/story-intelligence/auto-publish/schedules/${encodeURIComponent(scheduleId)}`)
}

export function createAutoPublishSchedule(schedule: ScheduleInput): Promise<ScheduleConfig> {
  return request('/story-intelligence/auto-publish/schedules', {
    method: 'POST',
    body: JSON.stringify(schedule),
  })
}

export function updateAutoPublishSchedule(scheduleId: string, schedule: ScheduleInput): Promise<ScheduleConfig> {
  return request(`/story-intelligence/auto-publish/schedules/${encodeURIComponent(scheduleId)}`, {
    method: 'PUT',
    body: JSON.stringify(schedule),
  })
}

export function deleteAutoPublishSchedule(scheduleId: string): Promise<{ deleted: string }> {
  return request(`/story-intelligence/auto-publish/schedules/${encodeURIComponent(scheduleId)}`, { method: 'DELETE' })
}

export function getAutoPublishSlots(params: { date?: string; days?: number } = {}): Promise<AutoPublishSlot[]> {
  const query = new URLSearchParams()
  if (params.date) query.set('date', params.date)
  if (params.days) query.set('days', String(params.days))
  const qs = query.toString()
  return request(`/story-intelligence/auto-publish/slots${qs ? `?${qs}` : ''}`)
}

// Test hook: skips the slot's clock-time gates and wakes the worker -- this
// really publishes to the slot's channel (see routes_auto_publish.py).
export function runAutoPublishSlotNow(slotId: string): Promise<AutoPublishSlot> {
  return request(`/story-intelligence/auto-publish/slots/${encodeURIComponent(slotId)}/run-now`, { method: 'POST' })
}

// Manual "Đăng lại" for a failed slot: re-uploads its already-rendered video
// (see routes_auto_publish.py::retry_slot_upload).
export function retryAutoPublishSlotUpload(slotId: string): Promise<AutoPublishSlot> {
  return request(`/story-intelligence/auto-publish/slots/${encodeURIComponent(slotId)}/retry-upload`, { method: 'POST' })
}

export function listAutoPublishTemplates(): Promise<AvailableTemplate[]> {
  return request('/story-intelligence/auto-publish/templates')
}

// Every category_id ScriptTemplateLoader has a style overlay for -- the
// choices for a schedule item's optional category pin (see
// ScheduleItemConfig.category_id / ScheduleItemsEditor.tsx).
export function listAutoPublishCategories(): Promise<string[]> {
  return request('/story-intelligence/auto-publish/categories')
}

export interface JobListParams {
  queue: JobQueue
  outcome?: 'ok' | 'error'
  sort?: 'queued_at' | 'finished_at'
  direction?: 'asc' | 'desc'
  page?: number
}

export function listJobs(params: JobListParams): Promise<JobListResponse> {
  const query = new URLSearchParams()
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== '') query.set(key, String(value))
  }
  return request(`/story-intelligence/jobs?${query.toString()}`)
}

export function getJob(queue: JobQueue, jobId: string): Promise<Job> {
  return request(`/story-intelligence/jobs/${encodeURIComponent(queue)}/${encodeURIComponent(jobId)}`)
}

export function requeueJob(queue: JobQueue, jobId: string): Promise<{ requeued: boolean }> {
  return request(`/story-intelligence/jobs/${encodeURIComponent(queue)}/${encodeURIComponent(jobId)}/requeue`, { method: 'POST' })
}

// Weekly recap groups: managed here, built by vimo-ai (see RecapGroupService).
const RECAP = '/story-intelligence/recap-groups'

export function listRecapGroups(status?: RecapGroup['status'] | ''): Promise<RecapGroup[]> {
  const qs = status ? `?status=${encodeURIComponent(status)}` : ''
  return request(`${RECAP}${qs}`)
}

export function getRecapGroup(groupId: string): Promise<RecapGroup> {
  return request(`${RECAP}/${encodeURIComponent(groupId)}`)
}

export function refreshRecapGroupStatus(groupId: string): Promise<RecapGroup> {
  return request(`${RECAP}/${encodeURIComponent(groupId)}/status`)
}

export function sendRecapGroup(groupId: string): Promise<unknown> {
  return request(`${RECAP}/${encodeURIComponent(groupId)}/send`, { method: 'POST' })
}

export function cancelRecapGroup(groupId: string): Promise<RecapGroup> {
  return request(`${RECAP}/${encodeURIComponent(groupId)}/cancel`, { method: 'POST' })
}

export function reopenRecapGroup(groupId: string): Promise<RecapGroup> {
  return request(`${RECAP}/${encodeURIComponent(groupId)}/reopen`, { method: 'POST' })
}

export function removeRecapClusters(groupId: string, clusterIds: string[]): Promise<RecapGroup> {
  return request(`${RECAP}/${encodeURIComponent(groupId)}/clusters`, {
    method: 'DELETE',
    body: JSON.stringify({ cluster_ids: clusterIds }),
  })
}

export function setRecapOrder(groupId: string, clusterIds: string[]): Promise<RecapGroup> {
  return request(`${RECAP}/${encodeURIComponent(groupId)}/order`, {
    method: 'PUT',
    body: JSON.stringify({ cluster_ids: clusterIds }),
  })
}

// Keeps the chapter list as is and moves clusters between chapters.
export function assignRecapChapters(
  groupId: string,
  chapters: { chapter_id: string; title: string }[],
  assignments: Record<string, string>,
): Promise<RecapGroup> {
  return request(`${RECAP}/${encodeURIComponent(groupId)}/chapters`, {
    method: 'PUT',
    body: JSON.stringify({ chapters, assignments }),
  })
}

// A <video> element cannot send the token header, so the backend hands out a
// short-lived signed URL for the finished recap.
export async function getRecapVideoUrl(groupId: string): Promise<string> {
  const { url } = await request<{ url: string }>(`${RECAP}/${encodeURIComponent(groupId)}/video-link`, { method: 'POST' })
  return `${BASE_URL}${url}`
}
