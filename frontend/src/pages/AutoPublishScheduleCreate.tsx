import { useEffect, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { ApiError, createAutoPublishSchedule, listAutoPublishTemplates, listYoutubeChannels } from '../api'
import type { AvailableTemplate, YoutubeChannel } from '../types'
import ScheduleTimesEditor from '../components/ScheduleTimesEditor'

export default function AutoPublishScheduleCreate() {
  const navigate = useNavigate()
  const [templates, setTemplates] = useState<AvailableTemplate[]>([])
  const [channels, setChannels] = useState<YoutubeChannel[]>([])

  const [times, setTimes] = useState<string[]>([])
  const [templateId, setTemplateId] = useState('')
  const [enabled, setEnabled] = useState(true)
  const [minArticles, setMinArticles] = useState(4)
  const [minImages, setMinImages] = useState(4)
  const [channelId, setChannelId] = useState('')
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    listAutoPublishTemplates().then(setTemplates).catch(() => setTemplates([]))
    listYoutubeChannels().then(setChannels).catch(() => setChannels([]))
  }, [])

  async function handleCreate() {
    setSaving(true)
    setError(null)
    try {
      await createAutoPublishSchedule({
        times,
        template_id: templateId || null,
        enabled,
        min_articles: minArticles,
        min_images: minImages,
        channel_id: channelId || null,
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
      <p className="mt-1 text-sm text-gray-500">Một schedule có thể chạy ở nhiều giờ trong ngày, dùng chung template/kênh/ngưỡng.</p>

      <div className="mt-4 rounded-xl border border-gray-200 bg-white p-4 shadow-sm">
        <label className="flex items-center gap-2 text-sm font-semibold text-gray-900">
          <input type="checkbox" checked={enabled} onChange={(e) => setEnabled(e.target.checked)} className="h-4 w-4 rounded border-gray-300" />
          Bật ngay sau khi tạo
        </label>

        <div className="mt-3">
          <p className="text-xs text-gray-500">Giờ đăng (giờ Việt Nam) -- có thể thêm nhiều giờ</p>
          <div className="mt-1">
            <ScheduleTimesEditor times={times} onChange={setTimes} />
          </div>
        </div>

        <label className="mt-3 block text-xs text-gray-500">
          Mẫu video (template)
          <select
            value={templateId}
            onChange={(e) => setTemplateId(e.target.value)}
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
        </div>

        <label className="mt-3 block text-xs text-gray-500">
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
