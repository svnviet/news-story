import { useEffect, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { ApiError, createAutoPublishSchedule, listAutoPublishCategories, listAutoPublishTemplates, listFacebookChannels, listYoutubeChannels } from '../api'
import type { AvailableTemplate, ScheduleConfig, ScheduleItemConfig, YoutubeChannel } from '../types'
import ScheduleItemsEditor from '../components/ScheduleItemsEditor'

const FOOTBALL_NOTE = 'Video bóng đá do news-nlp-sports làm xong sẽ được đăng lên kênh này vào đúng giờ dịch vụ đó hẹn cho từng video (publish_at). Không cần thêm item/giờ.'

export default function AutoPublishScheduleCreate() {
  const navigate = useNavigate()
  const [templates, setTemplates] = useState<AvailableTemplate[]>([])
  const [categories, setCategories] = useState<string[]>([])
  const [channels, setChannels] = useState<YoutubeChannel[]>([])
  const [pages, setPages] = useState<YoutubeChannel[]>([])

  const [enabled, setEnabled] = useState(true)
  const [platform, setPlatform] = useState('youtube')
  const [source, setSource] = useState<ScheduleConfig['source']>('news')
  const [items, setItems] = useState<ScheduleItemConfig[]>([])
  const [channelId, setChannelId] = useState('')
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    listAutoPublishTemplates().then(setTemplates).catch(() => setTemplates([]))
    listAutoPublishCategories().then(setCategories).catch(() => setCategories([]))
    listYoutubeChannels().then(setChannels).catch(() => setChannels([]))
    listFacebookChannels().then(setPages).catch(() => setPages([]))
  }, [])

  async function handleCreate() {
    setSaving(true)
    setError(null)
    try {
      await createAutoPublishSchedule({
        enabled,
        platform,
        channel_id: channelId || null,
        source,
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
          Nguồn video
          <select
            value={source}
            onChange={(e) => {
              const next = e.target.value as ScheduleConfig['source']
              setSource(next)
              if (next === 'football') { setPlatform('youtube'); setItems([]) }
            }}
            className="mt-1 w-full rounded-lg border border-gray-300 px-2 py-1.5 text-sm"
          >
            <option value="news">Tin tức — tạo video theo giờ của từng item</option>
            <option value="football">Bóng đá — đăng video của news-nlp-sports theo giờ hẹn</option>
          </select>
        </label>

        <label className="mt-3 block text-xs text-gray-500">
          Nền tảng upload
          <select value={platform} onChange={(e) => { setPlatform(e.target.value); setChannelId('') }} disabled={source === 'football'} className="mt-1 w-full rounded-lg border border-gray-300 px-2 py-1.5 text-sm">
            <option value="youtube">YouTube</option>
            <option value="facebook">Facebook (Reels — template dọc, tối đa 90s)</option>
          </select>
        </label>

        <label className="mt-3 block text-xs text-gray-500">
          Kênh
          <select
            value={channelId}
            onChange={(e) => setChannelId(e.target.value)}
            className="mt-1 w-full rounded-lg border border-gray-300 px-2 py-1.5 text-sm text-gray-900"
          >
            {platform === 'facebook' ? <option value="">Chọn Page Facebook</option> : null}
            {platform !== 'facebook' && source !== 'football' && <option value="">Mặc định (kênh active đầu tiên)</option>}
            {(platform === 'facebook' ? pages : channels).map((channel) => (
              <option key={channel.channel_id} value={channel.channel_id}>
                {channel.title} — {platform} — {channel.channel_id}
              </option>
            ))}
          </select>
        </label>

        {source === 'football' ? (
          <p className="mt-4 rounded-lg border border-blue-100 bg-blue-50 px-3 py-2 text-xs text-blue-800">{FOOTBALL_NOTE}</p>
        ) : (
          <div className="mt-4">
            <p className="mb-2 text-xs font-semibold text-gray-700">Schedule items</p>
            <ScheduleItemsEditor items={items} templates={templates} categories={categories} onChange={setItems} />
          </div>
        )}

        {error && <p className="mt-3 text-xs text-red-600">{error}</p>}

        <button
          onClick={handleCreate}
          disabled={saving || ((source === 'football' || platform === 'facebook') && !channelId)}
          className="mt-4 rounded-lg bg-gray-900 px-3 py-1.5 text-xs font-semibold text-white disabled:cursor-not-allowed disabled:opacity-40"
        >
          {saving ? 'Đang tạo…' : 'Tạo schedule'}
        </button>
      </div>
    </main>
  )
}
