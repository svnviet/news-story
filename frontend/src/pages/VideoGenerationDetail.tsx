import { useEffect, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { getGenerationVideoFileUrl, getVideoGeneration } from '../api'
import type { VideoGeneration } from '../types'

const PLAYABLE = new Set(['VIDEO_READY', 'UPLOADING', 'UPLOAD_FAILED', 'PUBLISHED'])

export default function VideoGenerationDetail() {
  const { clusterId = '', videoGenerationId = '' } = useParams()
  const [video, setVideo] = useState<VideoGeneration | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    getVideoGeneration(clusterId, videoGenerationId).then(setVideo).catch((reason: unknown) => setError(reason instanceof Error ? reason.message : 'Không tải được video.'))
  }, [clusterId, videoGenerationId])

  const playable = Boolean(video && PLAYABLE.has(video.status))
  return (
    <main className="mx-auto max-w-5xl p-4 md:p-8">
      <Link className="text-sm text-blue-700 hover:underline" to={`/clusters/${clusterId}/history`}>← Story & Video History</Link>
      <h1 className="mt-3 break-all text-2xl font-bold">{videoGenerationId}</h1>
      {error && <p className="mt-4 text-sm text-red-600">{error}</p>}
      {!video && !error && <p className="mt-4 text-sm text-gray-500">Đang tải…</p>}
      {video && (
        <div className="mt-6 space-y-5">
          <section className="rounded-xl border bg-white p-5 shadow-sm">
            <p className="text-sm"><strong>Status:</strong> {video.status}</p>
            <p className="mt-1 break-all text-xs text-gray-500">Vimo project: {video.vimo_project_id} · Story: {video.story_generation_id}</p>
            {playable && (
              <>
                {/* eslint-disable-next-line jsx-a11y/media-has-caption -- generated narration has no separate caption track yet */}
                <video className="mt-4 w-full rounded-lg bg-black" controls preload="metadata" src={getGenerationVideoFileUrl(clusterId, videoGenerationId)} />
                <a className="mt-3 inline-block rounded-lg bg-gray-900 px-4 py-2 text-sm font-semibold text-white" href={getGenerationVideoFileUrl(clusterId, videoGenerationId, true)} download>Download MP4</a>
              </>
            )}
          </section>
          <section className="rounded-xl border bg-white p-5 shadow-sm">
            <h2 className="font-bold">Generated script snapshot</h2>
            <pre className="mt-3 max-h-[32rem] overflow-auto rounded bg-gray-50 p-3 text-xs">{JSON.stringify(video.script_snapshot ?? null, null, 2)}</pre>
          </section>
          <section className="rounded-xl border bg-white p-5 shadow-sm">
            <h2 className="font-bold">Status timeline</h2>
            <div className="mt-3 space-y-2 text-sm">{(video.status_history ?? []).map((item, index) => <p key={`${item.status}-${index}`}><strong>{item.status}</strong> · {new Date(item.at).toLocaleString('vi-VN')}</p>)}</div>
          </section>
        </div>
      )}
    </main>
  )
}
