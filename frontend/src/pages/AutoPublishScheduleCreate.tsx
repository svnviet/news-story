import { useEffect, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { ApiError, createAutoPublishSchedule, listAutoPublishCategories, listAutoPublishTemplates, listYoutubeChannels } from '../api'
import type { AvailableTemplate, ScheduleItemConfig, YoutubeChannel } from '../types'
import ScheduleItemsEditor from '../components/ScheduleItemsEditor'

export default function AutoPublishScheduleCreate() {
  const navigate = useNavigate()
  const [templates, setTemplates] = useState<AvailableTemplate[]>([])
  const [categories, setCategories] = useState<string[]>([])
  const [channels, setChannels] = useState<YoutubeChannel[]>([])

  const [enabled, setEnabled] = useState(true)
  const [platform, setPlatform] = useState('youtube')
  const [items, setItems] = useState<ScheduleItemConfig[]>([])
  const [channelId, setChannelId] = useState('')
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    listAutoPublishTemplates().then(setTemplates).catch(() => setTemplates([]))
    listAutoPublishCategories().then(setCategories).catch(() => setCategories([]))
    listYoutubeChannels().then(setChannels).catch(() => setChannels([]))
  }, [])

  async function handleCreate() {
    setSaving(true)
    setError(null)
    try {
      await createAutoPublishSchedule({
        enabled,
        platform,
        channel_id: channelId || null,
        items,
      })
      navigate('/auto-publish')
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Không tạo được schedule.')
    } finally {
      setSaving(false)
    }
  }

  return (
    <main className="mx-auto max-w-2xl px-4 py-6">
      <Link to="/auto-publish" className="text-sm text-gray-500 hover:text-blue-600">← Quay lại danh sách schedule</Link>
      <h1 className="mt-2 text-2xl font-bold text-gray-900">Thêm schedule</h1>
      <p className="mt-1 text-sm text-gray-500">Channel thuộc schedule; mỗi item có giờ, template và ngưỡng riêng.</p>

      <div className="mt-4 rounded-xl border border-gray-200 bg-white p-4 shadow-sm">
        <label className="flex items-center gap-2 text-sm font-semibold text-gray-900">
          <input type="checkbox" checked={enabled} onChange={(e) => setEnabled(e.target.checked)} className="h-4 w-4 rounded border-gray-300" />
          Bật ngay sau khi tạo
        </label>

        <label className="mt-3 block text-xs text-gray-500">
          Nền tảng upload
          <select value={platform} onChange={(e) => setPlatform(e.target.value)} className="mt-1 w-full rounded-lg border border-gray-300 px-2 py-1.5 text-sm">
            <option value="youtube">YouTube</option>
            <option value="tiktok">TikTok</option>
          </select>
        </label>

        <label className="mt-3 block text-xs text-gray-500">
          Kênh
          {platform === 'youtube' ? (
            <select
              value={channelId}
              onChange={(e) => setChannelId(e.target.value)}
              className="mt-1 w-full rounded-lg border border-gray-300 px-2 py-1.5 text-sm text-gray-900"
            >
              <option value="">Mặc định (kênh active đầu tiên)</option>
              {channels.map((channel) => (
                <option key={channel.channel_id} value={channel.channel_id}>
                  {channel.title} — youtube — {channel.channel_id}
                </option>
              ))}
            </select>
          ) : (
            <p className="mt-1 rounded-lg border border-dashed border-gray-300 px-2 py-1.5 text-xs text-gray-400">
              Chưa có danh sách kênh cho nền tảng "{platform}" (hiện chỉ YouTube có tích hợp danh sách kênh).
            </p>
          )}
        </label>

        <div className="mt-4">
          <p className="mb-2 text-xs font-semibold text-gray-700">Schedule items</p>
          <ScheduleItemsEditor items={items} templates={templates} categories={categories} onChange={setItems} />
        </div>

        {error && <p className="mt-3 text-xs text-red-600">{error}</p>}

        <button
          onClick={handleCreate}
          disabled={saving}
          className="mt-4 rounded-lg bg-gray-900 px-3 py-1.5 text-xs font-semibold text-white disabled:cursor-not-allowed disabled:opacity-40"
        >
          {saving ? 'Đang tạo…' : 'Tạo schedule'}
        </button>
      </div>
    </main>
  )
}
