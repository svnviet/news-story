import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { ApiError, getAutoPublishConfig, getAutoPublishSlots, listYoutubeChannels, saveAutoPublishConfig } from '../api'
import type { AutoPublishConfig, AutoPublishSlot, AutoPublishSlotStatus, YoutubeChannel } from '../types'
import StatusBadge, { type BadgeTone } from '../components/StatusBadge'

const SLOT_TONE: Record<AutoPublishSlotStatus, BadgeTone> = {
  pending_selection: 'gray',
  generating: 'blue',
  ready: 'blue',
  uploading: 'blue',
  published: 'green',
  failed: 'red',
}

const SLOT_LABEL: Record<AutoPublishSlotStatus, string> = {
  pending_selection: 'Đang chọn tin',
  generating: 'Đang tạo video',
  ready: 'Sẵn sàng, chờ giờ đăng',
  uploading: 'Đang đăng YouTube',
  published: 'Đã đăng',
  failed: 'Lỗi',
}

// Slots already arrive sorted date desc, slot_time desc (see routes_auto_publish.py) --
// just fold consecutive same-date rows into groups without re-sorting.
function groupSlotsByDate(slots: AutoPublishSlot[]): [string, AutoPublishSlot[]][] {
  const groups: [string, AutoPublishSlot[]][] = []
  for (const slot of slots) {
    const lastGroup = groups[groups.length - 1]
    if (lastGroup && lastGroup[0] === slot.date) lastGroup[1].push(slot)
    else groups.push([slot.date, [slot]])
  }
  return groups
}

function formatSlotDate(date: string): string {
  const today = new Date().toISOString().slice(0, 10)
  const label = new Date(`${date}T00:00:00+07:00`).toLocaleDateString('vi-VN', { weekday: 'long', day: '2-digit', month: '2-digit', year: 'numeric' })
  return date === today ? `Hôm nay -- ${label}` : label
}

function formatSlotTime(isoString: string): string {
  return new Date(isoString).toLocaleTimeString('vi-VN', { hour: '2-digit', minute: '2-digit' })
}

function isValidTime(value: string): boolean {
  return /^([01]\d|2[0-3]):[0-5]\d$/.test(value)
}

function ConfigEditor({
  config,
  channels,
  onSave,
}: {
  config: AutoPublishConfig
  channels: YoutubeChannel[]
  onSave: (config: AutoPublishConfig) => Promise<void>
}) {
  const [enabled, setEnabled] = useState(config.enabled)
  const [videosPerDay, setVideosPerDay] = useState(config.videos_per_day)
  const [times, setTimes] = useState<string[]>(config.upload_times)
  const [minArticles, setMinArticles] = useState(config.min_articles)
  const [minImages, setMinImages] = useState(config.min_images)
  const [channelId, setChannelId] = useState(config.channel_id ?? '')
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [savedAt, setSavedAt] = useState<number | null>(null)

  const timesInvalid = times.some((t) => !isValidTime(t))
  const countMismatch = enabled && videosPerDay > times.length

  function updateTime(index: number, value: string) {
    setTimes((prev) => prev.map((t, i) => (i === index ? value : t)))
  }
  function addTime() {
    setTimes((prev) => [...prev, '08:00'])
  }
  function removeTime(index: number) {
    setTimes((prev) => prev.filter((_, i) => i !== index))
  }

  async function handleSave() {
    setSaving(true)
    setError(null)
    try {
      await onSave({
        enabled,
        videos_per_day: videosPerDay,
        upload_times: times,
        min_articles: minArticles,
        min_images: minImages,
        channel_id: channelId || null,
      })
      setSavedAt(Date.now())
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Không lưu được cấu hình.')
    } finally {
      setSaving(false)
    }
  }

  return (
    <div className="rounded-xl border border-gray-200 bg-white p-4 shadow-sm">
      <div className="flex items-center justify-between gap-3">
        <label className="flex items-center gap-2 text-sm font-semibold text-gray-900">
          <input type="checkbox" checked={enabled} onChange={(e) => setEnabled(e.target.checked)} className="h-4 w-4 rounded border-gray-300" />
          Bật tự động đăng video
        </label>
        <button
          onClick={handleSave}
          disabled={saving || timesInvalid || countMismatch}
          className="rounded-lg bg-gray-900 px-3 py-1.5 text-xs font-semibold text-white disabled:cursor-not-allowed disabled:opacity-40"
        >
          {saving ? 'Đang lưu…' : 'Lưu'}
        </button>
      </div>

      <div className="mt-3 grid grid-cols-2 gap-3 sm:grid-cols-4">
        <label className="text-xs text-gray-500">
          Video / ngày
          <input
            type="number"
            min={0}
            max={20}
            value={videosPerDay}
            onChange={(e) => setVideosPerDay(Number(e.target.value))}
            className="mt-1 w-full rounded-lg border border-gray-300 px-2 py-1.5 text-sm text-gray-900"
          />
        </label>
        <label className="text-xs text-gray-500">
          Tối thiểu số bài
          <input
            type="number"
            min={1}
            value={minArticles}
            onChange={(e) => setMinArticles(Number(e.target.value))}
            className="mt-1 w-full rounded-lg border border-gray-300 px-2 py-1.5 text-sm text-gray-900"
          />
        </label>
        <label className="text-xs text-gray-500">
          Tối thiểu số ảnh
          <input
            type="number"
            min={0}
            value={minImages}
            onChange={(e) => setMinImages(Number(e.target.value))}
            className="mt-1 w-full rounded-lg border border-gray-300 px-2 py-1.5 text-sm text-gray-900"
          />
        </label>
        <label className="text-xs text-gray-500">
          Kênh YouTube
          <select
            value={channelId}
            onChange={(e) => setChannelId(e.target.value)}
            className="mt-1 w-full rounded-lg border border-gray-300 px-2 py-1.5 text-sm text-gray-900"
          >
            <option value="">Mặc định (kênh active đầu tiên)</option>
            {channels.map((channel) => (
              <option key={channel.channel_id} value={channel.channel_id}>{channel.title}</option>
            ))}
          </select>
        </label>
      </div>

      <div className="mt-3">
        <p className="text-xs text-gray-500">Giờ đăng (giờ Việt Nam)</p>
        <div className="mt-1 flex flex-wrap gap-2">
          {times.map((time, index) => (
            <div key={index} className="flex items-center gap-1">
              <input
                type="time"
                value={time}
                onChange={(e) => updateTime(index, e.target.value)}
                className={`rounded-lg border px-2 py-1 text-sm ${isValidTime(time) ? 'border-gray-300 text-gray-900' : 'border-red-300 text-red-700'}`}
              />
              <button onClick={() => removeTime(index)} className="text-xs text-gray-400 hover:text-red-600">✕</button>
            </div>
          ))}
          <button onClick={addTime} className="rounded-lg border border-dashed border-gray-300 px-2 py-1 text-xs text-gray-500 hover:bg-gray-50">
            + Thêm giờ
          </button>
        </div>
        {countMismatch && (
          <p className="mt-1 text-xs text-red-600">Video/ngày ({videosPerDay}) nhiều hơn số giờ đã đặt ({times.length}).</p>
        )}
      </div>

      {error && <p className="mt-2 text-xs text-red-600">{error}</p>}
      {!error && savedAt && <p className="mt-2 text-xs text-green-600">Đã lưu.</p>}
    </div>
  )
}

export default function AutoPublishSettings() {
  const [config, setConfig] = useState<AutoPublishConfig | null>(null)
  const [channels, setChannels] = useState<YoutubeChannel[]>([])
  const [slots, setSlots] = useState<AutoPublishSlot[] | null>(null)
  const [loadError, setLoadError] = useState<string | null>(null)

  function loadConfig() {
    getAutoPublishConfig()
      .then(setConfig)
      .catch((err: unknown) => setLoadError(err instanceof ApiError ? err.message : 'Không tải được cấu hình.'))
  }

  function loadSlots() {
    getAutoPublishSlots({ days: 14 })
      .then(setSlots)
      .catch(() => setSlots([]))
  }

  useEffect(() => {
    loadConfig()
    loadSlots()
    listYoutubeChannels().then(setChannels).catch(() => setChannels([]))
    const interval = setInterval(loadSlots, 15000)
    return () => clearInterval(interval)
  }, [])

  async function handleSave(next: AutoPublishConfig) {
    const updated = await saveAutoPublishConfig(next)
    setConfig(updated)
  }

  return (
    <main className="mx-auto max-w-5xl px-4 py-6">
      <div className="mb-6 flex items-center justify-between">
        <div>
          <p className="text-xs font-semibold uppercase tracking-wider text-blue-600">Tin360 Editorial</p>
          <h1 className="text-2xl font-bold text-gray-900">Tự động đăng video</h1>
          <p className="mt-1 text-sm text-gray-500">
            Hệ thống tự chọn cluster đủ điều kiện (đủ số bài, đủ số ảnh, chưa có video) trong toàn bộ chuyên mục, tự tạo
            script + video (không cần duyệt), rồi đăng YouTube đúng giờ đã đặt.
          </p>
        </div>
        <Link to="/" className="text-sm text-blue-600 hover:underline">← Dashboard</Link>
      </div>

      {loadError && (
        <p className="mb-4 rounded-xl border border-red-200 bg-red-50 p-4 text-sm text-red-700">{loadError}</p>
      )}

      {!config && !loadError && <p className="rounded-xl border border-gray-200 bg-white p-8 text-center text-sm text-gray-500">Đang tải…</p>}

      {config && <ConfigEditor config={config} channels={channels} onSave={handleSave} />}

      <section className="mt-8 overflow-hidden rounded-xl border border-gray-200 bg-white shadow-sm">
        <div className="border-b border-gray-100 px-4 py-3">
          <h2 className="text-sm font-semibold text-gray-700">Lịch sử đăng (14 ngày gần nhất)</h2>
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
          <p className="px-4 py-8 text-center text-sm text-gray-400">Chưa có lịch đăng nào -- bật tự động đăng và đặt giờ ở trên.</p>
        )}
      </section>
    </main>
  )
}
