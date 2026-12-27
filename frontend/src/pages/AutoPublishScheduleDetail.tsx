import { useEffect, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { ApiError, deleteAutoPublishSchedule, getAutoPublishSchedule, getAutoPublishSlots, listAutoPublishCategories, listAutoPublishTemplates, listFacebookChannels, listYoutubeChannels, retryAutoPublishSlotUpload, runAutoPublishSlotNow, updateAutoPublishSchedule } from '../api'
import type { AutoPublishSlot, AutoPublishSlotStatus, AvailableTemplate, ScheduleConfig, YoutubeChannel } from '../types'
import ActionButton from '../components/ActionButton'
import ScheduleItemsEditor from '../components/ScheduleItemsEditor'
import StatusBadge from '../components/StatusBadge'

const SLOT_STATUS_TONE: Record<AutoPublishSlotStatus, 'green' | 'amber' | 'red' | 'gray' | 'blue'> = {
  pending_selection: 'gray',
  generating: 'blue',
  ready: 'blue',
  uploading: 'blue',
  published: 'green',
  failed: 'red',
  missed: 'gray',
}

// History days back -- getAutoPublishSlots({days}) returns that many
// calendar days ending today (see routes_auto_publish.py::list_slots);
// filtered client-side to this schedule since the endpoint isn't
// schedule-scoped.
const HISTORY_DAYS = 14

const FOOTBALL_NOTE = 'Video bóng đá do news-nlp-sports làm xong sẽ được đăng lên kênh này vào đúng giờ dịch vụ đó hẹn cho từng video (publish_at). Không cần thêm item/giờ.'

// Slots "Chạy ngay" can still pull forward -- mirrors
// AutoPublishSlotRepository.request_run_now (today's only; the server
// enforces that, this just hides the button where it can't apply).
const RUN_NOW_STATUSES: AutoPublishSlotStatus[] = ['pending_selection', 'generating', 'ready', 'missed']

export default function AutoPublishScheduleDetail() {
  const { scheduleId = '' } = useParams()
  const navigate = useNavigate()

  const [templates, setTemplates] = useState<AvailableTemplate[]>([])
  const [categories, setCategories] = useState<string[]>([])
  const [channels, setChannels] = useState<YoutubeChannel[]>([])
  const [pages, setPages] = useState<YoutubeChannel[]>([])
  const [loadError, setLoadError] = useState<string | null>(null)
  const [notFound, setNotFound] = useState(false)

  const [form, setForm] = useState<ScheduleConfig | null>(null)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [savedAt, setSavedAt] = useState<number | null>(null)

  const [history, setHistory] = useState<AutoPublishSlot[] | null>(null)
  const [historyError, setHistoryError] = useState<string | null>(null)

  useEffect(() => {
    getAutoPublishSchedule(scheduleId)
      .then((schedule) => {
        setForm(schedule)
      })
      .catch((err: unknown) => {
        if (err instanceof ApiError && err.status === 404) setNotFound(true)
        else setLoadError(err instanceof ApiError ? err.message : 'Không tải được schedule.')
      })
    listAutoPublishTemplates().then(setTemplates).catch(() => setTemplates([]))
    listAutoPublishCategories().then(setCategories).catch(() => setCategories([]))
    listYoutubeChannels().then(setChannels).catch(() => setChannels([]))
    listFacebookChannels().then(setPages).catch(() => setPages([]))
    // Not schedule-scoped server-side -- filtered to this schedule_id below,
    // once loaded.
    reloadHistory()
    // eslint-disable-next-line react-hooks/exhaustive-deps -- re-running on scheduleId change is intentional
  }, [scheduleId])

  function reloadHistory() {
    return getAutoPublishSlots({ days: HISTORY_DAYS })
      .then(setHistory)
      .catch((err: unknown) => setHistoryError(err instanceof ApiError ? err.message : 'Không tải được lịch sử.'))
  }

  async function handleRunNow(slot: AutoPublishSlot) {
    if (!window.confirm(`Chạy ngay slot ${slot.slot_time}? Video sẽ được đăng công khai lên ${slot.platform === 'facebook' ? 'Facebook' : 'YouTube'} ngay khi render xong.`)) return
    await runAutoPublishSlotNow(slot._id)
    await reloadHistory()
  }

  async function handleRetryUpload(slot: AutoPublishSlot) {
    if (!window.confirm(`Đăng lại video của slot ${slot.slot_time}? Video sẽ được đăng công khai lên ${slot.platform === 'facebook' ? 'Facebook' : 'YouTube'}.`)) return
    await retryAutoPublishSlotUpload(slot._id)
    await reloadHistory()
  }

  const scheduleHistory = (history ?? [])
    .filter((slot) => slot.schedule_id === scheduleId)
    .sort((a, b) => (a.date === b.date ? b.slot_time.localeCompare(a.slot_time) : b.date.localeCompare(a.date)))

  async function handleSave() {
    if (!form) return
    setSaving(true)
    setError(null)
    try {
      const { schedule_id, ...body } = form
      const updated = await updateAutoPublishSchedule(schedule_id, body)
      setForm(updated)
      setSavedAt(Date.now())
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Không lưu được schedule.')
    } finally {
      setSaving(false)
    }
  }

  async function handleDelete() {
    if (!form) return
    if (!window.confirm(`Xoá schedule này (${form.items.length} item)?`)) return
    await deleteAutoPublishSchedule(form.schedule_id)
    navigate('/auto-publish')
  }

  return (
    <main className="mx-auto max-w-4xl px-4 py-6">
      <Link to="/auto-publish" className="text-sm text-gray-500 hover:text-blue-600">← Quay lại danh sách schedule</Link>
      <h1 className="mt-2 text-2xl font-bold text-gray-900">
        Schedule {scheduleId}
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

          <label className="mt-3 block text-xs text-gray-500">
            Nguồn video
            <select
              value={form.source ?? 'news'}
              onChange={(e) => {
                const source = e.target.value as ScheduleConfig['source']
                setForm(source === 'football' ? { ...form, source, platform: 'youtube', items: [] } : { ...form, source })
              }}
              className="mt-1 w-full rounded-lg border border-gray-300 px-2 py-1.5 text-sm"
            >
              <option value="news">Tin tức — tạo video theo giờ của từng item</option>
              <option value="football">Bóng đá — đăng video của news-nlp-sports theo giờ hẹn</option>
            </select>
          </label>

          <label className="mt-3 block text-xs text-gray-500">
            Nền tảng upload
            <select value={form.platform} onChange={(e) => setForm({ ...form, platform: e.target.value, channel_id: null })} className="mt-1 w-full rounded-lg border border-gray-300 px-2 py-1.5 text-sm">
              <option value="youtube">YouTube</option>
              <option value="facebook">Facebook (Reels — template dọc, tối đa 90s)</option>
            </select>
          </label>

          <label className="mt-3 block text-xs text-gray-500">
            Kênh
            <select
              value={form.channel_id ?? ''}
              onChange={(e) => setForm({ ...form, channel_id: e.target.value || null })}
              className="mt-1 w-full rounded-lg border border-gray-300 px-2 py-1.5 text-sm text-gray-900"
            >
              {form.platform === 'facebook' ? <option value="">Chọn Page Facebook</option> : null}
              {form.platform !== 'facebook' && <option value="">Mặc định (kênh active đầu tiên)</option>}
              {(form.platform === 'facebook' ? pages : channels).map((channel) => (
                <option key={channel.channel_id} value={channel.channel_id}>
                  {channel.title} — {form.platform} — {channel.channel_id}
                </option>
              ))}
            </select>
          </label>

          {form.source === 'football' ? (
            <p className="mt-4 rounded-lg border border-blue-100 bg-blue-50 px-3 py-2 text-xs text-blue-800">{FOOTBALL_NOTE}</p>
          ) : (
            <div className="mt-4">
              <p className="mb-2 text-xs font-semibold text-gray-700">Schedule items</p>
              <ScheduleItemsEditor items={form.items} templates={templates} categories={categories} onChange={(items) => setForm({ ...form, items })} />
            </div>
          )}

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

      <div className="mt-6 rounded-xl border border-gray-200 bg-white p-4 shadow-sm">
        <p className="mb-2 text-xs font-semibold text-gray-700">Lịch sử ({HISTORY_DAYS} ngày gần nhất)</p>
        {historyError && <p className="text-xs text-red-600">{historyError}</p>}
        {!historyError && history === null && <p className="text-xs text-gray-400">Đang tải…</p>}
        {!historyError && history !== null && scheduleHistory.length === 0 && (
          <p className="text-xs text-gray-400">Chưa có lần chạy nào cho schedule này.</p>
        )}
        {scheduleHistory.length > 0 && (
          <div className="space-y-1.5">
            {scheduleHistory.map((slot) => (
              <div key={slot._id} className="flex flex-wrap items-center gap-2 rounded-lg border border-gray-100 px-2 py-1.5 text-xs">
                <span className="font-mono text-gray-500">{slot.date} {slot.slot_time}</span>
                <StatusBadge label={slot.status} tone={SLOT_STATUS_TONE[slot.status]} />
                {slot.cluster_id && (
                  <Link to={`/clusters/${slot.cluster_id}`} className="font-mono text-gray-500 hover:text-blue-600 hover:underline">
                    {slot.cluster_id}
                  </Link>
                )}
                {slot.status === 'published' && (slot.public_url || slot.youtube_url) && (
                  <a href={(slot.public_url || slot.youtube_url) ?? undefined} target="_blank" rel="noopener noreferrer" className="text-blue-600 hover:underline">
                    Xem video ↗
                  </a>
                )}
                {RUN_NOW_STATUSES.includes(slot.status) && !slot.run_now && (
                  <ActionButton label="Chạy ngay" pendingLabel="Đang chạy…" variant="secondary" className="w-24" onRun={() => handleRunNow(slot)} />
                )}
                {slot.run_now && RUN_NOW_STATUSES.includes(slot.status) && <span className="text-blue-600">Đã yêu cầu chạy ngay</span>}
                {slot.status === 'failed' && (
                  <ActionButton label="Đăng lại" pendingLabel="Đang gửi…" variant="secondary" className="w-24" onRun={() => handleRetryUpload(slot)} />
                )}
                {slot.status === 'failed' && slot.last_error && <span className="text-red-600">{slot.last_error}</span>}
                {slot.status === 'missed' && slot.last_error && <span className="text-gray-500">{slot.last_error}</span>}
              </div>
            ))}
          </div>
        )}
      </div>
    </main>
  )
}
