import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { approveVideoScript, createVideo, getGeneratedVideoScript, getVideoFileUrl, listAutoPublishTemplates, listYoutubeChannels, rebuildVideo, retryVideo, uploadVideo } from '../api'
import type { UploadPlatform } from '../api'
import type { AvailableTemplate, GeneratedVideoScript, VideoJob, YoutubeChannel } from '../types'
import ActionButton from './ActionButton'
import LayerCard from './LayerCard'

// Same manual, human-reviewed flow this whole component already drives
// (Tạo Story -> Tạo Script -> duyệt -> upload) -- picking a template here
// never touches pipeline/auto_publish/ (the cron-driven autonomous
// schedule), which always calls ScriptPlanner with its own schedule
// item's template_id independently of anything chosen on this page.
export function TemplatePicker({
  templateId,
  onChange,
}: {
  templateId: string
  onChange: (templateId: string) => void
}) {
  const [templates, setTemplates] = useState<AvailableTemplate[] | null>(null)

  useEffect(() => {
    listAutoPublishTemplates()
      .then(setTemplates)
      .catch(() => setTemplates([]))
  }, [])

  if (!templates || templates.length <= 1) return null

  return (
    <select
      value={templateId}
      onChange={(event) => onChange(event.target.value)}
      className="mt-2 rounded-lg border border-gray-300 px-3 py-2 text-sm"
    >
      {templates.map((template) => (
        <option key={template.template_id} value={template.template_id}>
          {template.name}
          {template.duration ? ` (~${template.duration.preferred_seconds}s)` : ''}
        </option>
      ))}
    </select>
  )
}

// UI groundwork only -- 'facebook'/'tiktok' have no working upload
// integration yet (yb-integration, the only thing actually wired up, is
// YouTube-only end to end). Shown disabled here so the option is visible
// without pretending it works; VideoPublishService.upload() would also
// reject either with a clear error if this guard were ever bypassed.
const UPLOAD_PLATFORMS: { id: UploadPlatform; label: string; available: boolean }[] = [
  { id: 'youtube', label: 'YouTube', available: true },
  { id: 'facebook', label: 'Facebook', available: false },
  { id: 'tiktok', label: 'TikTok', available: false },
]

function ChannelPicker({
  onUpload,
  label,
}: {
  onUpload: (platform: UploadPlatform, channelId?: string) => Promise<unknown>
  label: string
}) {
  const [platform, setPlatform] = useState<UploadPlatform>('youtube')
  const [channels, setChannels] = useState<YoutubeChannel[] | null>(null)
  const [selected, setSelected] = useState('')
  const [loadError, setLoadError] = useState<string | null>(null)

  useEffect(() => {
    if (platform !== 'youtube') return
    listYoutubeChannels()
      .then((list) => {
        setChannels(list)
        if (list.length > 0) setSelected(list[0].channel_id)
      })
      .catch((err: unknown) => setLoadError(err instanceof Error ? err.message : 'Không lấy được danh sách kênh.'))
  }, [platform])

  return (
    <div className="mt-3 space-y-2">
      <div className="flex flex-wrap gap-1.5">
        {UPLOAD_PLATFORMS.map((item) => (
          <button
            key={item.id}
            type="button"
            disabled={!item.available}
            onClick={() => setPlatform(item.id)}
            title={item.available ? undefined : 'Chưa có tích hợp -- sắp hỗ trợ'}
            className={`rounded-full border px-3 py-1 text-xs font-medium ${
              platform === item.id ? 'border-blue-600 bg-blue-50 text-blue-700' : 'border-gray-300 text-gray-500'
            } ${item.available ? 'cursor-pointer hover:border-blue-400' : 'cursor-not-allowed opacity-50'}`}
          >
            {item.label}
            {!item.available && ' (sắp có)'}
          </button>
        ))}
      </div>
      {platform === 'youtube' ? (
        <div className="flex flex-wrap items-center gap-2">
          {channels === null ? (
            <span className="text-xs text-gray-400">{loadError ?? 'Đang tải danh sách kênh…'}</span>
          ) : channels.length === 0 ? (
            <span className="text-xs text-amber-600">Không có kênh YouTube nào active -- sẽ báo lỗi khi upload.</span>
          ) : (
            <select value={selected} onChange={(event) => setSelected(event.target.value)} className="rounded-lg border border-gray-300 px-3 py-2 text-sm">
              {channels.map((channel) => (
                <option key={channel.channel_id} value={channel.channel_id}>
                  {channel.title} ({channel.channel_id})
                </option>
              ))}
            </select>
          )}
          <ActionButton label={label} pendingLabel="Đang upload…" onRun={() => onUpload('youtube', selected || undefined)} />
        </div>
      ) : (
        <p className="text-xs text-gray-400">Chưa có tích hợp upload cho nền tảng này.</p>
      )}
    </div>
  )
}

export default function VideoPipeline({
  clusterId,
  videoJob,
  onChanged,
}: {
  clusterId: string
  videoJob: VideoJob | null
  canCreate: boolean
  onChanged: () => void
}) {
  const [generatedScript, setGeneratedScript] = useState<GeneratedVideoScript | null>(null)
  const [scriptError, setScriptError] = useState<string | null>(null)
  const [, setTemplateId] = useState('short-news')
  // `status` is a legacy alias, still accurate for the DRAFT/upload states
  // (see backend VideoJobRepository) -- script_status/video_status are the
  // source of truth for script and video progress specifically, since a
  // script-generation failure and a render failure are different problems
  // that used to both collapse into the same VIDEO_FAILED status.
  const status = videoJob?.status
  const scriptStatus = videoJob?.script_status
  const videoStatus = videoJob?.video_status

  // Default to whichever template this cluster's existing draft/job
  // already used, instead of silently resetting the dropdown to
  // short-news every time the page loads.
  useEffect(() => {
    if (videoJob?.template_id) setTemplateId(videoJob.template_id)
  }, [videoJob?.template_id])
  const hasPreview = Boolean(videoJob?.story_plan_preview)
  const scriptGenerating = scriptStatus === 'GENERATING'
  const scriptReady = scriptStatus === 'READY_FOR_REVIEW'
  const scriptFailed = scriptStatus === 'FAILED'
  const videoRendering = videoStatus === 'RENDERING'
  const videoReady = videoStatus === 'READY'
  const videoFailed = videoStatus === 'FAILED'

  useEffect(() => {
    // A script exists as soon as SCRIPT_GENERATION has succeeded, which
    // outlives SCRIPT_READY -- approving moves status past it, so fetching
    // only on SCRIPT_READY hid the script again the moment it was approved
    // (and for any already-completed/failed job loaded fresh). Fetch
    // whenever a vimo project exists; the backend returns null until the
    // script stage has actually produced one.
    if (!videoJob?.vimo_project_id) {
      setGeneratedScript(null)
      setScriptError(null)
      return
    }
    getGeneratedVideoScript(clusterId)
      .then(setGeneratedScript)
      .catch((error: unknown) => setScriptError(error instanceof Error ? error.message : 'Không tải được script.'))
  }, [clusterId, videoJob?.vimo_project_id, status])

  return (
    <>
      <LayerCard
        step={6}
        title="Video Generation"
        badgeLabel={
          videoReady ? 'READY'
            : videoFailed ? 'RENDER FAILED'
            : videoRendering ? 'RENDERING'
            : scriptFailed ? 'SCRIPT FAILED'
            : scriptReady ? 'REVIEW SCRIPT'
            : scriptGenerating ? 'GENERATING SCRIPT'
            : hasPreview ? 'INPUT READY' : 'PENDING'
        }
        badgeTone={
          videoReady ? 'green'
            : videoFailed || scriptFailed ? 'red'
            : videoRendering || scriptGenerating ? 'blue'
            : scriptReady ? 'amber' : 'gray'
        }
      >
        <div className="mb-3 rounded-lg border border-gray-200 bg-gray-50 px-3 py-2 text-xs text-gray-600">
          <strong>Lịch sử:</strong> {videoJob?.story_generation_count ?? 0} story · {videoJob?.script_generation_count ?? 0} script · {videoJob?.video_generation_count ?? 0} video
          {videoJob?.story_generated_at && <> · Story mới nhất {new Date(videoJob.story_generated_at).toLocaleString('vi-VN')}</>}
          {videoJob?.video_started_at && <> · Video mới nhất {new Date(videoJob.video_started_at).toLocaleString('vi-VN')}</>}
          {' · '}<Link className="font-semibold text-blue-700 hover:underline" to={`/clusters/${clusterId}/history`}>Xem lịch sử</Link>
        </div>
        <div className="grid gap-2 lg:grid-cols-2">

          <div className={`rounded-lg border p-4 ${scriptReady ? 'border-amber-300 bg-amber-50' : scriptFailed ? 'border-red-300 bg-red-50' : 'border-gray-200'}`}>
            <p className="text-xs font-semibold uppercase text-gray-500">2. Script Generation & Review</p>
            {status === undefined ? (
              <p className="mt-2 text-xs text-gray-400">Cần tạo và review Vimo input trước.</p>
            ) : status === 'DRAFT' ? (
              <div className="mt-2">
                <p className="text-sm text-gray-700">StoryPlan đã sẵn sàng. Gửi sang Vimo để Gemini tạo script có grounding.</p>
                <ActionButton
                  className="mt-3"
                  label="Tạo Script bằng Gemini"
                  pendingLabel="Gemini đang tạo script…"
                  onRun={() => createVideo(clusterId).then(onChanged)}
                />
              </div>
            ) : scriptGenerating ? (
              <p className="mt-2 text-sm text-blue-700">Vimo đang tạo và kiểm tra grounding của script…</p>
            ) : scriptFailed ? (
              <div className="mt-2">
                <p className="text-sm text-red-600">{videoJob?.script_error_message ?? 'Tạo script thất bại.'}</p>
                {videoJob?.current_stage && (
                  <ActionButton className="mt-3" label={`Retry ${videoJob.current_stage}`} pendingLabel="Đang retry…" onRun={() => retryVideo(clusterId).then(onChanged)} />
                )}
              </div>
            ) : (
              <div className="mt-2">
                {scriptReady ? (
                  <p className="text-sm font-medium text-amber-800">Pipeline đang dừng, chưa tốn chi phí ảnh/TTS/render.</p>
                ) : (
                  <p className="text-sm text-green-700">Script đã được duyệt.</p>
                )}
                {scriptError && <p className="mt-2 text-xs text-red-600">{scriptError}</p>}
                {!generatedScript && !scriptError && <p className="mt-2 text-xs text-gray-500">Đang tải script…</p>}
                {generatedScript && (
                  <div className="mt-3 max-h-80 space-y-2 overflow-auto">
                    {generatedScript.scenes.map((scene) => (
                      <div key={scene.scene_id} className="rounded border border-amber-200 bg-white p-3">
                        <p className="text-xs font-semibold text-gray-500">Scene {scene.order} · {scene.target_duration_seconds}s</p>
                        <p className="mt-1 text-sm font-medium">{scene.headline}</p>
                        <p className="mt-1 text-sm text-gray-700">{scene.narration}</p>
                        <p className="mt-1 text-[11px] text-gray-400">Facts: {scene.fact_ids.join(', ')}</p>
                      </div>
                    ))}
                  </div>
                )}
                {/* Read/pick-only tool (get_image_candidates only needs
                    vimo_project_id + a generated script, see
                    video_publish_service.py) -- shown whenever a script
                    exists, not just at SCRIPT_READY, so it's still reachable
                    after approval or even a later VIDEO_FAILED (e.g. to
                    review/re-search images before retrying render). Used to
                    be gated to status === 'SCRIPT_READY' only, which hid it
                    the moment the job moved past that one pause window. */}
                {generatedScript && (
                  <Link
                    to={`/clusters/${clusterId}/images`}
                    className="mt-3 block w-full rounded-lg border border-blue-300 bg-blue-50 px-3 py-2 text-center text-sm font-semibold text-blue-700 hover:bg-blue-100"
                  >
                    Tạo video chi tiết
                  </Link>
                )}
                {scriptReady && (
                  <ActionButton className="mt-3" label="Duyệt Script & Tạo Video" pendingLabel="Đang duyệt…" onRun={() => approveVideoScript(clusterId).then(onChanged)} />
                )}
              </div>
            )}
          </div>

          <div className={`rounded-lg border p-4 ${videoReady ? 'border-green-200 bg-green-50/40' : videoFailed ? 'border-red-300 bg-red-50' : 'border-gray-200'}`}>
            <p className="text-xs font-semibold uppercase text-gray-500">3. Render & validate</p>
            {videoRendering ? (
              <p className="mt-2 text-sm text-blue-700">Đang chạy: <strong>{videoJob?.current_stage ?? '...'}</strong></p>
            ) : videoFailed && videoJob ? (
              <div className="mt-2">
                <p className="text-sm text-red-600">{videoJob.video_error_message ?? 'Render thất bại.'}</p>
                {videoJob.current_stage && <ActionButton className="mt-3" label={`Retry ${videoJob.current_stage}`} pendingLabel="Đang retry…" onRun={() => retryVideo(clusterId).then(onChanged)} />}
              </div>
            ) : videoReady ? (
              <div className="mt-2">
                <p className="text-sm text-green-700">Video đã sẵn sàng ({videoJob?.duration_seconds ? Math.round(videoJob.duration_seconds) : '?'}s).</p>
                {/* eslint-disable-next-line jsx-a11y/media-has-caption -- generated narration has no separate caption track yet */}
                <video className="mt-2 w-full rounded-lg border border-gray-200 bg-black" controls preload="metadata" src={getVideoFileUrl(clusterId)} />
                <div className="mt-2 flex flex-wrap items-center gap-3">
                  <a href={getVideoFileUrl(clusterId, { download: true })} className="text-xs font-semibold text-blue-600 hover:underline">
                    Tải video xuống
                  </a>
                  <ActionButton
                    label="Rebuild video"
                    pendingLabel="Đang rebuild…"
                    onRun={() => rebuildVideo(clusterId).then(onChanged)}
                  />
                </div>
                <p className="mt-1 text-[11px] text-gray-400">
                  Dùng khi video không load được dù status đang READY (vd. file render bị mất khỏi storage của Vimo) -- render lại từ đầu, không tạo script mới.
                </p>
              </div>
            ) : (
              <p className="mt-2 text-xs text-gray-400">Chờ script được duyệt.</p>
            )}
          </div>
        </div>
      </LayerCard>

      <LayerCard
        step={7}
        title="Upload"
        badgeLabel={status === 'PUBLISHED' ? 'PUBLISHED' : status === 'UPLOADING' ? 'UPLOADING' : status === 'UPLOAD_FAILED' ? 'FAILED' : 'PENDING'}
        badgeTone={status === 'PUBLISHED' ? 'green' : status === 'UPLOADING' ? 'blue' : status === 'UPLOAD_FAILED' ? 'red' : 'gray'}
      >
        {videoReady ? (
          <ChannelPicker label="Upload" onUpload={(platform, channelId) => uploadVideo(clusterId, platform, channelId).then(onChanged)} />
        ) : status === 'UPLOADING' ? (
          <p className="text-sm text-gray-600">
            Đang upload lên YouTube… trạng thái: <strong>{videoJob?.upload_status ?? '...'}</strong>
          </p>
        ) : status === 'UPLOAD_FAILED' ? (
          <div>
            <p className="text-sm text-red-600">Upload YouTube thất bại: {videoJob?.error_message}</p>
            <ChannelPicker label="Thử lại" onUpload={(platform, channelId) => uploadVideo(clusterId, platform, channelId).then(onChanged)} />
          </div>
        ) : status === 'PUBLISHED' ? (
          <p className="text-sm text-green-700">
            Đã đăng lên YouTube:{' '}
            <a href={videoJob?.youtube_url} target="_blank" rel="noopener noreferrer" className="text-blue-600 hover:underline">
              {videoJob?.youtube_url}
            </a>
          </p>
        ) : (
          <p className="text-xs text-gray-400">Cần video sẵn sàng trước (bước 7).</p>
        )}
      </LayerCard>
    </>
  )
}
