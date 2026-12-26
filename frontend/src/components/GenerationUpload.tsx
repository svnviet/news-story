import { useState } from 'react'
import { uploadGenerationVideo } from '../api'
import type { VideoGeneration, YoutubeChannel } from '../types'

const UPLOADABLE = new Set(['VIDEO_READY', 'UPLOAD_FAILED'])

export default function GenerationUpload({ clusterId, video, channels, onStarted }: {
  clusterId: string
  video: VideoGeneration
  channels: YoutubeChannel[]
  onStarted: () => void
}) {
  const [channelId, setChannelId] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const publication = video.publication
  const channelName = (id?: string | null) => channels.find((channel) => channel.channel_id === id)?.title ?? id ?? '?'

  async function upload() {
    if (!window.confirm(`Đăng công khai video này lên kênh "${channelName(channelId)}"?`)) return
    setBusy(true)
    setError(null)
    try {
      await uploadGenerationVideo(clusterId, video.video_generation_id, channelId)
      onStarted()
    } catch (reason: unknown) {
      setError(reason instanceof Error ? reason.message : 'Không đăng được video.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="mt-2 text-xs">
      {publication && (
        <p className="text-gray-600">
          YouTube: {channelName(publication.channel_id)} · {publication.status}
          {publication.url && <> · <a className="text-blue-700 hover:underline" href={publication.url} target="_blank" rel="noreferrer">Xem</a></>}
        </p>
      )}
      {UPLOADABLE.has(video.status) && (
        <div className="mt-2 flex gap-2">
          <select className="min-w-0 flex-1 rounded border p-1" aria-label="Kênh YouTube" value={channelId} onChange={(event) => setChannelId(event.target.value)}>
            <option value="">Chọn kênh…</option>
            {channels.map((channel) => <option key={channel.channel_id} value={channel.channel_id}>{channel.title}</option>)}
          </select>
          <button type="button" className="rounded bg-red-600 px-3 py-1 font-semibold text-white disabled:opacity-50" disabled={!channelId || busy} onClick={upload}>
            {busy ? 'Đang gửi…' : 'Upload'}
          </button>
        </div>
      )}
      {error && <p className="mt-1 text-red-600">{error}</p>}
    </div>
  )
}
