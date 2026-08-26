import { useEffect, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { ApiError, deleteAutoPublishSchedule, getAutoPublishSchedule, getAutoPublishSlots, listAutoPublishTemplates, listYoutubeChannels, updateAutoPublishSchedule } from '../api'
import type { AutoPublishSlot, AvailableTemplate, ScheduleConfig, YoutubeChannel } from '../types'
import StatusBadge from '../components/StatusBadge'
import ScheduleTimesEditor from '../components/ScheduleTimesEditor'
import { SLOT_LABEL, SLOT_TONE, formatSlotDate, formatSlotTime, groupSlotsByDate } from './autoPublishShared'

export default function AutoPublishScheduleDetail() {
  const { scheduleId = '' } = useParams()
  const navigate = useNavigate()

  const [templates, setTemplates] = useState<AvailableTemplate[]>([])
  const [channels, setChannels] = useState<YoutubeChannel[]>([])
  const [slots, setSlots] = useState<AutoPublishSlot[] | null>(null)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [notFound, setNotFound] = useState(false)

  const [form, setForm] = useState<ScheduleConfig | null>(null)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [savedAt, setSavedAt] = useState<number | null>(null)

  function loadSlots(times: string[]) {
    // 14 days is enough to read a 14-day A/B hook experiment's results per
    // schedule/template.
    getAutoPublishSlots({ days: 14 })
      .then((all) => setSlots(all.filter((slot) => times.includes(slot.slot_time))))
      .catch(() => setSlots([]))
  }

  useEffect(() => {
    getAutoPublishSchedule(scheduleId)
      .then((schedule) => {
        setForm(schedule)
        loadSlots(schedule.times)
      })
      .catch((err: unknown) => {
        if (err instanceof ApiError && err.status === 404) setNotFound(true)
        else setLoadError(err instanceof ApiError ? err.message : 'Không tải được schedule.')
      })
    listAutoPublishTemplates().then(setTemplates).catch(() => setTemplates([]))
    listYoutubeChannels().then(setChannels).catch(() => setChannels([]))
    // eslint-disable-next-line react-hooks/exhaustive-deps -- re-running on scheduleId change is intentional
  }, [scheduleId])

  useEffect(() => {
    if (!form) return
    const interval = window.setInterval(() => loadSlots(form.times), 15000)
    return () => window.clearInterval(interval)
    // eslint-disable-next-line react-hooks/exhaustive-deps -- only the time list matters, not the whole form object identity
  }, [form?.times.join(',')])

  async function handleSave() {
    if (!form) return
    setSaving(true)
    setError(null)
    try {
      const { schedule_id, ...body } = form
      const updated = await updateAutoPublishSchedule(schedule_id, body)
      setForm(updated)
      loadSlots(updated.times)
      setSavedAt(Date.now())
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Không lưu được schedule.')
    } finally {
      setSaving(false)
    }
  }

  async function handleDelete() {
    if (!form) return
    if (!window.confirm(`Xoá schedule này (${form.times.join(', ') || 'chưa có giờ'})?`)) return
    await deleteAutoPublishSchedule(form.schedule_id)
    navigate('/auto-publish')
  }

  return (
    <main className="mx-auto max-w-4xl px-4 py-6">
      <Link to="/auto-publish" className="text-sm text-gray-500 hover:text-blue-600">← Quay lại danh sách schedule</Link>
      <h1 className="mt-2 text-2xl font-bold text-gray-900">
        Schedule {form ? form.times.join(', ') || '(chưa có giờ)' : scheduleId}
      </h1>

      {loadError && <p className="mt-4 rounded-xl border border-red-200 bg-red-50 p-4 text-sm text-red-700">{loadError}</p>}
      {notFound && (
        <p className="mt-4 rounded-xl border border-amber-200 bg-amber-50 p-4 text-sm text-amber-700">
          Schedule này không còn tồn tại (có thể đã bị xoá).
        </p>
      )}

      {form && (
        <div className="mt-4 rounded-xl border border-gray-200 bg-white p-4 shadow-sm">
          <label className="flex items-center gap-2 text-sm font-semibold text-gray-900">
            <input
              type="checkbox"
              checked={form.enabled}
              onChange={(e) => setForm({ ...form, enabled: e.target.checked })}
              className="h-4 w-4 rounded border-gray-300"
            />
            Bật schedule này
          </label>

          <div className="mt-3">
            <p className="text-xs text-gray-500">Giờ đăng (giờ Việt Nam) -- có thể thêm nhiều giờ</p>
            <div className="mt-1">
              <ScheduleTimesEditor times={form.times} onChange={(times) => setForm({ ...form, times })} />
            </div>
          </div>

          <label className="mt-3 block text-xs text-gray-500">
            Mẫu video (template)
            <select
              value={form.template_id ?? ''}
              onChange={(e) => setForm({ ...form, template_id: e.target.value || null })}
              className="mt-1 w-full rounded-lg border border-gray-300 px-2 py-1.5 text-sm text-gray-900"
            >
              <option value="">Mặc định (short-news)</option>
              {templates.map((tpl) => (
                <option key={tpl.template_id} value={tpl.template_id}>{tpl.name}</option>
              ))}
            </select>
          </label>

          <div className="mt-3 grid grid-cols-2 gap-3">
            <label className="text-xs text-gray-500">
              Tối thiểu số bài
              <input
                type="number"
                min={1}
                value={form.min_articles}
                onChange={(e) => setForm({ ...form, min_articles: Number(e.target.value) })}
                className="mt-1 w-full rounded-lg border border-gray-300 px-2 py-1.5 text-sm text-gray-900"
              />
            </label>
            <label className="text-xs text-gray-500">
              Tối thiểu số ảnh
              <input
                type="number"
                min={0}
                value={form.min_images}
                onChange={(e) => setForm({ ...form, min_images: Number(e.target.value) })}
                className="mt-1 w-full rounded-lg border border-gray-300 px-2 py-1.5 text-sm text-gray-900"
              />
            </label>
          </div>

          <label className="mt-3 block text-xs text-gray-500">
            Kênh YouTube
            <select
              value={form.channel_id ?? ''}
              onChange={(e) => setForm({ ...form, channel_id: e.target.value || null })}
              className="mt-1 w-full rounded-lg border border-gray-300 px-2 py-1.5 text-sm text-gray-900"
            >
              <option value="">Mặc định (kênh active đầu tiên)</option>
              {channels.map((channel) => (
                <option key={channel.channel_id} value={channel.channel_id}>{channel.title}</option>
              ))}
            </select>
          </label>

          <div className="mt-4 flex items-center gap-2">
            <button
              onClick={handleSave}
              disabled={saving}
              className="rounded-lg bg-gray-900 px-3 py-1.5 text-xs font-semibold text-white disabled:cursor-not-allowed disabled:opacity-40"
            >
              {saving ? 'Đang lưu…' : 'Lưu'}
            </button>
            <button onClick={handleDelete} className="rounded-lg border border-red-200 px-3 py-1.5 text-xs font-semibold text-red-600 hover:bg-red-50">
              Xoá schedule
            </button>
          </div>
          {error && <p className="mt-2 text-xs text-red-600">{error}</p>}
          {!error && savedAt && <p className="mt-2 text-xs text-green-600">Đã lưu.</p>}
        </div>
      )}

      <section className="mt-6 overflow-hidden rounded-xl border border-gray-200 bg-white shadow-sm">
        <div className="border-b border-gray-100 px-4 py-3">
          <h2 className="text-sm font-semibold text-gray-700">Lịch sử video của schedule này (14 ngày gần nhất)</h2>
        </div>
        {groupSlotsByDate(slots ?? []).map(([date, dateSlots]) => (
          <div key={date}>
            <div className="border-b border-gray-100 bg-gray-50 px-4 py-1.5 text-xs font-semibold text-gray-500">
              {formatSlotDate(date)}
            </div>
            <div className="divide-y divide-gray-100">
              {dateSlots.map((slot) => (
                <div key={slot._id} className="flex flex-wrap items-center justify-between gap-2 px-4 py-3 text-sm">
                  <div className="flex items-center gap-3">
                    <span className="font-mono text-xs text-gray-500">{slot.slot_time}</span>
                    {slot.cluster_id && (
                      <Link to={`/clusters/${encodeURIComponent(slot.cluster_id)}`} className="text-xs text-blue-600 hover:underline">
                        xem cluster
                      </Link>
                    )}
                  </div>
                  <div className="flex items-center gap-2">
                    {(slot.status === 'published' || slot.status === 'failed') && slot.updated_at && (
                      <span className="text-[11px] text-gray-400">{formatSlotTime(slot.updated_at)}</span>
                    )}
                    {slot.status === 'failed' && slot.last_error && (
                      <span className="max-w-xs truncate text-xs text-red-500" title={slot.last_error}>{slot.last_error}</span>
                    )}
                    {slot.status === 'published' && slot.youtube_url && (
                      <a href={slot.youtube_url} target="_blank" rel="noopener" className="text-xs text-blue-600 hover:underline">
                        YouTube ↗
                      </a>
                    )}
                    <StatusBadge label={SLOT_LABEL[slot.status]} tone={SLOT_TONE[slot.status]} />
                  </div>
                </div>
              ))}
            </div>
          </div>
        ))}
        {slots && slots.length === 0 && (
          <p className="px-4 py-8 text-center text-sm text-gray-400">Chưa có video nào được tạo cho schedule này.</p>
        )}
      </section>
    </main>
  )
}
