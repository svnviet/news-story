import { useEffect, useState } from 'react'
import { approveVideoScript, createVideo, getGeneratedVideoScript, getVideoFileUrl, listYoutubeChannels, previewStoryPlan, retryVideo, uploadYoutube } from '../api'
import type { GeneratedVideoScript, VideoJob, VideoPipelineStage, YoutubeChannel } from '../types'
import ActionButton from './ActionButton'
import LayerCard from './LayerCard'

// Mirrors news-collection's web/app.py VIMO_PIPELINE_STAGES, which itself
// mirrors Vimo-ai's pipelineStageSchema (packages/contracts/src/video.contracts.ts).
const PIPELINE_STAGES: VideoPipelineStage[] = [
  'SCRIPT_GENERATION',
  'IMAGE_MAPPING',
  'IMAGE_ACQUISITION',
  'TTS_GENERATION',
  'TIMELINE_ASSEMBLY',
  'VIDEO_RENDERING',
  'OUTPUT_VALIDATION',
]

const STAGE_LABELS: Record<VideoPipelineStage, string> = {
  SCRIPT_GENERATION: 'Script Generation',
  IMAGE_MAPPING: 'Image Mapping',
  IMAGE_ACQUISITION: 'Image Acquisition',
  TTS_GENERATION: 'Tts Generation',
  TIMELINE_ASSEMBLY: 'Timeline Assembly',
  VIDEO_RENDERING: 'Video Rendering',
  OUTPUT_VALIDATION: 'Output Validation',
}

const STATE_LABELS: Record<string, string> = {
  SUCCEEDED: 'Thành công',
  FAILED: 'Thất bại',
  CANCELLED: 'Đã hủy',
  RUNNING: 'Đang chạy',
  QUEUED: 'Đang chờ',
  SKIPPED: 'Bỏ qua',
  PENDING: 'Chưa chạy',
}

function Stepper({ job }: { job: VideoJob }) {
  const byStage = new Map((job.stage_runs ?? []).map((run) => [run.stage, run]))
  const failedRun = (job.stage_runs ?? []).find((run) => run.status === 'FAILED' && run.errorMessage)
  return (
    <div className="mt-3">
      <ol className="flex flex-wrap items-start gap-x-1 gap-y-3">
        {PIPELINE_STAGES.map((stage, index) => {
          const run = byStage.get(stage)
          const status = run?.status ?? 'PENDING'
          const circleTone =
            status === 'SUCCEEDED'
              ? 'bg-green-100 text-green-700'
              : status === 'FAILED'
                ? 'bg-red-100 text-red-700'
                : status === 'RUNNING' || status === 'QUEUED'
                  ? 'bg-blue-100 text-blue-700 animate-pulse'
                  : 'bg-gray-100 text-gray-400'
          const textTone =
            status === 'SUCCEEDED'
              ? 'text-green-600'
              : status === 'FAILED' || status === 'CANCELLED'
                ? 'text-red-600'
                : status === 'RUNNING' || status === 'QUEUED'
                  ? 'text-blue-600'
                  : 'text-gray-400'
          const glyph = status === 'SUCCEEDED' ? '✓' : status === 'FAILED' || status === 'CANCELLED' ? '✕' : status === 'SKIPPED' ? '–' : String(index + 1)
          return (
            <li key={stage} className="flex items-center">
              <div className="flex flex-col items-center gap-1" title={stage}>
                <span className={`flex h-7 w-7 shrink-0 items-center justify-center rounded-full text-xs font-bold ${circleTone}`}>{glyph}</span>
                <span className="max-w-[5.5rem] text-center text-[10px] leading-tight text-gray-500">{STAGE_LABELS[stage]}</span>
                <span className={`max-w-[5.5rem] text-center text-[9px] font-semibold uppercase leading-tight ${textTone}`}>
                  {STATE_LABELS[status] ?? status}
                </span>
              </div>
              {index < PIPELINE_STAGES.length - 1 && (
                <span className={`mx-1 mb-6 h-px w-4 self-center sm:w-8 ${status === 'SUCCEEDED' ? 'bg-green-300' : 'bg-gray-200'}`} />
              )}
            </li>
          )
        })}
      </ol>
      {failedRun && (
        <p className="mt-1 text-xs text-red-600">
          <strong>{STAGE_LABELS[failedRun.stage]}:</strong> {failedRun.errorMessage}
        </p>
      )}
    </div>
  )
}

function ChannelPicker({ onUpload, label }: { onUpload: (channelId?: string) => Promise<unknown>; label: string }) {
  const [channels, setChannels] = useState<YoutubeChannel[] | null>(null)
  const [selected, setSelected] = useState('')
  const [loadError, setLoadError] = useState<string | null>(null)

  useEffect(() => {
    listYoutubeChannels()
      .then((list) => {
        setChannels(list)
        if (list.length > 0) setSelected(list[0].channel_id)
      })
      .catch((err: unknown) => setLoadError(err instanceof Error ? err.message : 'Không lấy được danh sách kênh.'))
  }, [])

  return (
    <div className="mt-3 flex flex-wrap items-center gap-2">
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
      <ActionButton label={label} pendingLabel="Đang upload…" onRun={() => onUpload(selected || undefined)} />
    </div>
  )
}

const VIDEO_DONE_STATUSES: VideoJob['status'][] = ['VIDEO_READY', 'UPLOADING', 'UPLOAD_FAILED', 'PUBLISHED']

export default function VideoPipeline({ clusterId, videoJob, canCreate, onChanged }: { clusterId: string; videoJob: VideoJob | null; canCreate: boolean; onChanged: () => void }) {
  const [generatedScript, setGeneratedScript] = useState<GeneratedVideoScript | null>(null)
  const [scriptError, setScriptError] = useState<string | null>(null)
  const status = videoJob?.status
  const hasPreview = Boolean(videoJob?.story_plan_preview)
  const videoDone = status !== undefined && VIDEO_DONE_STATUSES.includes(status)
  const videoInProgress = status === 'GENERATING'
  const videoBroke = status === 'VIDEO_FAILED'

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
        badgeLabel={videoDone ? 'READY' : status === 'SCRIPT_READY' ? 'REVIEW SCRIPT' : videoInProgress ? 'GENERATING' : videoBroke ? 'FAILED' : hasPreview ? 'INPUT READY' : 'PENDING'}
        badgeTone={videoDone ? 'green' : status === 'SCRIPT_READY' ? 'amber' : videoInProgress ? 'blue' : videoBroke ? 'red' : 'gray'}
      >
        <div className="grid gap-3 lg:grid-cols-3">
          <div className={`rounded-lg border p-4 ${hasPreview ? 'border-green-200 bg-green-50/40' : 'border-gray-200'}`}>
            <p className="text-xs font-semibold uppercase text-gray-500">1. Verify input</p>
            <p className="mt-1 text-sm text-gray-700">Review StoryPlan, facts, sources và thời lượng trước khi gửi Vimo.</p>
            <ActionButton
              className="mt-3"
              label={hasPreview ? 'Build lại StoryPlan' : 'Build StoryPlan'}
              pendingLabel="Đang build…"
              onRun={() => previewStoryPlan(clusterId).then(onChanged)}
            />
            {!canCreate && <p className="mt-1 text-[11px] text-amber-600">Cần Fact Sheet trước.</p>}
            {videoJob?.story_plan_preview && (
              <details className="mt-3">
                <summary className="cursor-pointer text-xs font-medium text-blue-700">Xem StoryPlan JSON để verify</summary>
                <pre className="mt-2 max-h-64 overflow-auto rounded-lg border bg-white p-3 text-xs text-gray-700">{JSON.stringify(videoJob.story_plan_preview, null, 2)}</pre>
              </details>
            )}
            {hasPreview && (status === undefined || status === 'DRAFT') && (
              <ActionButton className="mt-3" label="Xác nhận & tạo script" pendingLabel="Đang gửi…" onRun={() => createVideo(clusterId).then(onChanged)} />
            )}
          </div>

          <div className={`rounded-lg border p-4 ${status === 'SCRIPT_READY' ? 'border-amber-300 bg-amber-50' : 'border-gray-200'}`}>
            <p className="text-xs font-semibold uppercase text-gray-500">2. Review script</p>
            {status === undefined || status === 'DRAFT' ? (
              <p className="mt-2 text-xs text-gray-400">Chưa tạo script.</p>
            ) : videoInProgress && videoJob?.current_stage === 'SCRIPT_GENERATION' ? (
              <p className="mt-2 text-sm text-blue-700">Vimo đang tạo và kiểm tra grounding của script…</p>
            ) : (
              <div className="mt-2">
                {status === 'SCRIPT_READY' ? (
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
                {status === 'SCRIPT_READY' && (
                  <ActionButton className="mt-3" label="Duyệt script & tiếp tục" pendingLabel="Đang duyệt…" onRun={() => approveVideoScript(clusterId).then(onChanged)} />
                )}
              </div>
            )}
          </div>

          <div className={`rounded-lg border p-4 ${videoDone ? 'border-green-200 bg-green-50/40' : 'border-gray-200'}`}>
            <p className="text-xs font-semibold uppercase text-gray-500">3. Render & validate</p>
            {videoInProgress && videoJob?.current_stage !== 'SCRIPT_GENERATION' ? (
              <p className="mt-2 text-sm text-blue-700">Đang chạy: <strong>{videoJob?.current_stage ?? '...'}</strong></p>
            ) : videoBroke && videoJob ? (
              <div className="mt-2">
                <p className="text-sm text-red-600">{videoJob.error_message ?? 'Pipeline thất bại.'}</p>
                {videoJob.current_stage && <ActionButton className="mt-3" label={`Retry ${videoJob.current_stage}`} pendingLabel="Đang retry…" onRun={() => retryVideo(clusterId).then(onChanged)} />}
              </div>
            ) : videoDone ? (
              <div className="mt-2">
                <p className="text-sm text-green-700">Video đã sẵn sàng ({videoJob?.duration_seconds ? Math.round(videoJob.duration_seconds) : '?'}s).</p>
                {/* eslint-disable-next-line jsx-a11y/media-has-caption -- generated narration has no separate caption track yet */}
                <video className="mt-2 w-full rounded-lg border border-gray-200 bg-black" controls preload="metadata" src={getVideoFileUrl(clusterId)} />
                <p className="mt-1 break-all font-mono text-xs text-gray-400">{videoJob?.video_uri}</p>
              </div>
            ) : (
              <p className="mt-2 text-xs text-gray-400">Chờ script được duyệt.</p>
            )}
          </div>
        </div>
        {videoJob?.stage_runs && videoJob.stage_runs.length > 0 && <Stepper job={videoJob} />}
      </LayerCard>

      <LayerCard
        step={7}
        title="YouTube Upload"
        badgeLabel={status === 'PUBLISHED' ? 'PUBLISHED' : status === 'UPLOADING' ? 'UPLOADING' : status === 'UPLOAD_FAILED' ? 'FAILED' : 'PENDING'}
        badgeTone={status === 'PUBLISHED' ? 'green' : status === 'UPLOADING' ? 'blue' : status === 'UPLOAD_FAILED' ? 'red' : 'gray'}
      >
        {status === 'VIDEO_READY' ? (
          <ChannelPicker label="Upload YouTube" onUpload={(channelId) => uploadYoutube(clusterId, channelId).then(onChanged)} />
        ) : status === 'UPLOADING' ? (
          <p className="text-sm text-gray-600">
            Đang upload lên YouTube… trạng thái: <strong>{videoJob?.upload_status ?? '...'}</strong>
          </p>
        ) : status === 'UPLOAD_FAILED' ? (
          <div>
            <p className="text-sm text-red-600">Upload YouTube thất bại: {videoJob?.error_message}</p>
            <ChannelPicker label="Thử lại" onUpload={(channelId) => uploadYoutube(clusterId, channelId).then(onChanged)} />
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
