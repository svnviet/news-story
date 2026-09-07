import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { approveVideoScript, createVideo, getGeneratedVideoScript, getVideoFileUrl, listAutoPublishTemplates, listYoutubeChannels, previewStoryPlan, rebuildVideo, retryVideo, uploadYoutube } from '../api'
import type { AvailableTemplate, FactSheet, GeneratedVideoScript, LegacyFact, VideoJob, YoutubeChannel } from '../types'
import ActionButton from './ActionButton'
import LayerCard from './LayerCard'

// Same manual, human-reviewed flow this whole component already drives
// (Tạo Story -> Tạo Script -> duyệt -> upload) -- picking a template here
// never touches pipeline/auto_publish/ (the cron-driven autonomous
// schedule), which always calls ScriptPlanner with its own schedule
// item's template_id independently of anything chosen on this page.
function TemplatePicker({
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

// Editor's include/exclude pick over the fact sheet before building the
// StoryPlan -- select only, sentence text stays verbatim (see api.ts::
// previewStoryPlan). Unchecking a fact removes it from ScriptPlanner's
// candidate pool entirely; it never edits a fact's own text.
function FactSelector({
  factSheet,
  excluded,
  onToggle,
}: {
  factSheet: FactSheet
  excluded: Set<string>
  onToggle: (factId: string) => void
}) {
  const groups: { label: string; tone: string; facts: LegacyFact[] }[] = [
    { label: 'Đã xác nhận', tone: 'text-green-700', facts: factSheet.confirmed_facts },
    { label: 'Một nguồn', tone: 'text-amber-700', facts: factSheet.single_source_facts },
  ]
  if (factSheet.confirmed_facts.length === 0 && factSheet.single_source_facts.length === 0) {
    return <p className="mt-3 text-xs text-gray-400">Fact sheet chưa có fact nào.</p>
  }
  return (
    <div className="mt-3 max-h-64 space-y-3 overflow-auto rounded-lg border border-gray-200 bg-white p-2">
      {groups.map(
        (group) =>
          group.facts.length > 0 && (
            <div key={group.label}>
              <p className={`text-[11px] font-semibold uppercase ${group.tone}`}>{group.label}</p>
              {group.facts.map((fact) => (
                <label key={fact.fact_id} className="mt-1 flex items-start gap-2 rounded px-1 py-0.5 text-xs hover:bg-gray-50">
                  <input
                    type="checkbox"
                    className="mt-0.5"
                    checked={!excluded.has(fact.fact_id)}
                    onChange={() => onToggle(fact.fact_id)}
                  />
                  <span className={excluded.has(fact.fact_id) ? 'text-gray-400 line-through' : 'text-gray-700'}>{fact.sentence}</span>
                </label>
              ))}
            </div>
          ),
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

export default function VideoPipeline({
  clusterId,
  videoJob,
  canCreate,
  factSheet,
  onChanged,
}: {
  clusterId: string
  videoJob: VideoJob | null
  canCreate: boolean
  factSheet: FactSheet | null
  onChanged: () => void
}) {
  const [generatedScript, setGeneratedScript] = useState<GeneratedVideoScript | null>(null)
  const [scriptError, setScriptError] = useState<string | null>(null)
  const [excludedFactIds, setExcludedFactIds] = useState<Set<string>>(new Set())
  const [templateId, setTemplateId] = useState('short-news')
  const status = videoJob?.status

  // Default to whichever template this cluster's existing draft/job
  // already used, instead of silently resetting the dropdown to
  // short-news every time the page loads.
  useEffect(() => {
    if (videoJob?.template_id) setTemplateId(videoJob.template_id)
  }, [videoJob?.template_id])
  const hasPreview = Boolean(videoJob?.story_plan_preview)
  const videoDone = status !== undefined && VIDEO_DONE_STATUSES.includes(status)
  const videoInProgress = status === 'GENERATING'
  const videoBroke = status === 'VIDEO_FAILED'

  // Reset the selection whenever the underlying fact sheet actually changes
  // (a new revision, e.g. re-extracted facts) -- a stale exclusion set could
  // silently drop a fact_id that no longer exists, or keep a fact excluded
  // the editor never chose to exclude in this revision. Default to only
  // whatever facts are already in the current story_plan_preview (the last
  // Story actually built), not "everything selected" -- a fresh revision
  // starts with nothing pre-checked until the editor deliberately picks.
  useEffect(() => {
    if (!factSheet) return
    const allIds = [...factSheet.confirmed_facts, ...factSheet.single_source_facts].map((f) => f.fact_id)
    const preview = videoJob?.story_plan_preview as { facts?: Array<{ fact_id: string }> } | null | undefined
    const alreadySelected = new Set((preview?.facts ?? []).map((f) => f.fact_id))
    setExcludedFactIds(new Set(allIds.filter((id) => !alreadySelected.has(id))))
    // eslint-disable-next-line react-hooks/exhaustive-deps -- deliberately
    // keyed on revision only (see comment above), reading the latest
    // videoJob at that moment rather than re-resetting every time it
    // changes (e.g. ClusterDetail's 5s poll while GENERATING), which would
    // wipe out in-progress checkbox edits.
  }, [factSheet?.revision])

  function toggleFact(factId: string) {
    setExcludedFactIds((prev) => {
      const next = new Set(prev)
      if (next.has(factId)) next.delete(factId)
      else next.add(factId)
      return next
    })
  }

  function selectedFactIds(): string[] | undefined {
    if (!factSheet) return undefined
    const all = [...factSheet.confirmed_facts, ...factSheet.single_source_facts].map((f) => f.fact_id)
    return all.filter((id) => !excludedFactIds.has(id))
  }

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
        <div className="mb-3 rounded-lg border border-gray-200 bg-gray-50 px-3 py-2 text-xs text-gray-600">
          <strong>Lịch sử:</strong> {videoJob?.story_generation_count ?? 0} story · {videoJob?.script_generation_count ?? 0} script · {videoJob?.video_generation_count ?? 0} video
          {videoJob?.story_generated_at && <> · Story mới nhất {new Date(videoJob.story_generated_at).toLocaleString('vi-VN')}</>}
          {videoJob?.video_started_at && <> · Video mới nhất {new Date(videoJob.video_started_at).toLocaleString('vi-VN')}</>}
          {' · '}<Link className="font-semibold text-blue-700 hover:underline" to={`/clusters/${clusterId}/history`}>Xem lịch sử</Link>
        </div>
        <div className="grid gap-3 lg:grid-cols-3">
          <div className={`rounded-lg border p-4 ${hasPreview ? 'border-green-200 bg-green-50/40' : 'border-gray-200'}`}>
            <p className="text-xs font-semibold uppercase text-gray-500">1. Vimo Input Review</p>
            <p className="mt-1 text-sm text-gray-700">Review StoryPlan, facts, sources và thời lượng trước khi gửi Vimo.</p>
            <p className="mt-3 text-[11px] font-medium text-gray-500">Định dạng video:</p>
            <TemplatePicker templateId={templateId} onChange={setTemplateId} />
            {factSheet && (
              <>
                <p className="mt-3 text-[11px] font-medium text-gray-500">Chọn fact đưa vào Story (bỏ chọn để loại):</p>
                <FactSelector factSheet={factSheet} excluded={excludedFactIds} onToggle={toggleFact} />
              </>
            )}
            {factSheet && (
              <Link
                to={`/clusters/${clusterId}/facts`}
                className="mt-3 block w-full rounded-lg border border-blue-300 bg-blue-50 px-3 py-2 text-center text-sm font-semibold text-blue-700 hover:bg-blue-100"
              >
                Tạo story chi tiết
              </Link>
            )}
            <ActionButton
              className="mt-3"
              label={hasPreview ? 'Tạo lại Story' : 'Tạo Story'}
              pendingLabel="Đang build…"
              onRun={() => previewStoryPlan(clusterId, selectedFactIds(), templateId).then(onChanged)}
            />
            {!canCreate && <p className="mt-1 text-[11px] text-amber-600">Cần Fact Sheet trước.</p>}
            {videoJob?.story_plan_preview && (
              <details className="mt-3">
                <summary className="cursor-pointer text-xs font-medium text-blue-700">Xem StoryPlan JSON để verify</summary>
                <pre className="mt-2 max-h-64 overflow-auto rounded-lg border bg-white p-3 text-xs text-gray-700">{JSON.stringify(videoJob.story_plan_preview, null, 2)}</pre>
              </details>
            )}
          </div>

          <div className={`rounded-lg border p-4 ${status === 'SCRIPT_READY' ? 'border-amber-300 bg-amber-50' : 'border-gray-200'}`}>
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
                  <>
                    <Link
                      to={`/clusters/${clusterId}/images`}
                      className="mt-3 block w-full rounded-lg border border-blue-300 bg-blue-50 px-3 py-2 text-center text-sm font-semibold text-blue-700 hover:bg-blue-100"
                    >
                      Tạo video chi tiết
                    </Link>
                    <ActionButton className="mt-3" label="Duyệt Script & Tạo Video" pendingLabel="Đang duyệt…" onRun={() => approveVideoScript(clusterId).then(onChanged)} />
                  </>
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
