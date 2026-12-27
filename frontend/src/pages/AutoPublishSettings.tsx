import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { ApiError, deleteAutoPublishSchedule, listAutoPublishSchedules, listAutoPublishTemplates, listFacebookChannels, listYoutubeChannels, updateAutoPublishSchedule } from '../api'
import type { AvailableTemplate, ScheduleConfig, YoutubeChannel } from '../types'
import StatusBadge from '../components/StatusBadge'
import { templateName } from './autoPublishShared'

function channelName(channels: YoutubeChannel[], channelId: string | null): string {
  if (!channelId) return 'Mặc định (kênh active đầu tiên)'
  return channels.find((c) => c.channel_id === channelId)?.title ?? channelId
}

function ScheduleRow({
  schedule,
  templates,
  channels,
  onToggle,
  onDelete,
}: {
  schedule: ScheduleConfig
  templates: AvailableTemplate[]
  channels: YoutubeChannel[]
  onToggle: (schedule: ScheduleConfig, enabled: boolean) => Promise<void>
  onDelete: (schedule: ScheduleConfig) => Promise<void>
}) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  async function handleToggle() {
    setBusy(true)
    setError(null)
    try {
      await onToggle(schedule, !schedule.enabled)
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Không cập nhật được.')
    } finally {
      setBusy(false)
    }
  }

  async function handleDelete() {
    if (!window.confirm(`Xoá schedule này (${schedule.items.length} item)?`)) return
    setBusy(true)
    setError(null)
    try {
      await onDelete(schedule)
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Không xoá được schedule.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="flex flex-wrap items-center justify-between gap-2 px-4 py-3 text-sm">
      <div className="flex flex-wrap items-center gap-2">
        {schedule.source === 'football' ? (
          <span className="rounded-full bg-green-700 px-2 py-0.5 text-xs font-semibold text-white">⚽ Bóng đá · giờ do news-nlp-sports hẹn</span>
        ) : schedule.items.length === 0 ? (
          <span className="text-xs italic text-gray-400">chưa có item</span>
        ) : (
          schedule.items.map((item, index) => (
            <span key={item.schedule_item_id ?? index} className="rounded-full bg-gray-900 px-2 py-0.5 text-xs font-semibold text-white">
              <span className="font-mono">{item.time}</span> · {templateName(templates, item.template_id)} · ≥{item.min_articles}/{item.min_images}
              {item.cluster_category_id ? <> · <span className="text-amber-300">{item.cluster_category_id}</span></> : null}
            </span>
          ))
        )}
        <StatusBadge label={schedule.enabled ? 'BẬT' : 'TẮT'} tone={schedule.enabled ? 'green' : 'gray'} />
        <span className="rounded-full bg-blue-50 px-2 py-0.5 text-[11px] font-semibold uppercase text-blue-700">{schedule.platform}</span>
        <span className="text-[11px] text-gray-400">
          Channel: {channelName(channels, schedule.channel_id)}
        </span>
      </div>
      <div className="flex items-center gap-3">
        {error && <span className="text-xs text-red-600">{error}</span>}
        <button onClick={handleToggle} disabled={busy} className="text-xs font-semibold text-blue-600 hover:underline disabled:opacity-40">
          {schedule.enabled ? 'Tắt' : 'Bật'}
        </button>
        <Link to={`/auto-publish/schedules/${encodeURIComponent(schedule.schedule_id)}`} className="text-xs font-semibold text-blue-600 hover:underline">
          Xem chi tiết
        </Link>
        <button onClick={handleDelete} disabled={busy} className="text-xs text-gray-400 hover:text-red-600 disabled:opacity-40">
          Xoá
        </button>
      </div>
    </div>
  )
}

export default function AutoPublishSettings() {
  const [schedules, setSchedules] = useState<ScheduleConfig[] | null>(null)
  const [channels, setChannels] = useState<YoutubeChannel[]>([])
  const [templates, setTemplates] = useState<AvailableTemplate[]>([])
  const [loadError, setLoadError] = useState<string | null>(null)

  function loadSchedules() {
    listAutoPublishSchedules()
      .then(setSchedules)
      .catch((err: unknown) => setLoadError(err instanceof ApiError ? err.message : 'Không tải được danh sách schedule.'))
  }

  useEffect(() => {
    loadSchedules()
    Promise.all([listYoutubeChannels(), listFacebookChannels().catch(() => [])])
      .then(([youtube, facebook]) => setChannels([...youtube, ...facebook]))
      .catch(() => setChannels([]))
    listAutoPublishTemplates().then(setTemplates).catch(() => setTemplates([]))
  }, [])

  async function handleToggle(schedule: ScheduleConfig, enabled: boolean) {
    const { schedule_id, ...body } = schedule
    const updated = await updateAutoPublishSchedule(schedule_id, { ...body, enabled })
    setSchedules((prev) => (prev ?? []).map((s) => (s.schedule_id === schedule_id ? updated : s)))
  }

  async function handleDelete(schedule: ScheduleConfig) {
    await deleteAutoPublishSchedule(schedule.schedule_id)
    setSchedules((prev) => (prev ?? []).filter((s) => s.schedule_id !== schedule.schedule_id))
  }

  return (
    <main className="mx-auto max-w-5xl px-4 py-6">
      <div className="mb-6 flex items-center justify-between">
        <div>
          <p className="text-xs font-semibold uppercase tracking-wider text-blue-600">Tin360 Editorial</p>
          <h1 className="text-2xl font-bold text-gray-900">Tự động đăng video</h1>
          <p className="mt-1 text-sm text-gray-500">
            Mỗi schedule gắn với một channel; từng item có giờ chạy, template và điều kiện chọn cluster riêng.
          </p>
        </div>
        <Link to="/" className="text-sm text-blue-600 hover:underline">← Dashboard</Link>
      </div>

      {loadError && (
        <p className="mb-4 rounded-xl border border-red-200 bg-red-50 p-4 text-sm text-red-700">{loadError}</p>
      )}

      {!schedules && !loadError && <p className="rounded-xl border border-gray-200 bg-white p-8 text-center text-sm text-gray-500">Đang tải…</p>}

      {schedules && (
        <section className="overflow-hidden rounded-xl border border-gray-200 bg-white shadow-sm">
          <div className="flex items-center justify-between border-b border-gray-100 px-4 py-3">
            <h2 className="text-sm font-semibold text-gray-700">Schedule ({schedules.length})</h2>
            <Link to="/auto-publish/schedules/new" className="rounded-lg bg-gray-900 px-3 py-1.5 text-xs font-semibold text-white">
              + Thêm schedule
            </Link>
          </div>
          {schedules.length === 0 ? (
            <p className="px-4 py-8 text-center text-sm text-gray-400">Chưa có schedule nào -- bấm "Thêm schedule" để tạo schedule đầu tiên.</p>
          ) : (
            <div className="divide-y divide-gray-100">
              {schedules.map((schedule) => (
                <ScheduleRow
                  key={schedule.schedule_id}
                  schedule={schedule}
                  templates={templates}
                  channels={channels}
                  onToggle={handleToggle}
                  onDelete={handleDelete}
                />
              ))}
            </div>
          )}
        </section>
      )}
    </main>
  )
}
