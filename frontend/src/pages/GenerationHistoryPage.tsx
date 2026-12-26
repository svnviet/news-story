import { useCallback, useEffect, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { getGenerationHistory, listYoutubeChannels } from '../api'
import GenerationUpload from '../components/GenerationUpload'
import type { GenerationHistory, YoutubeChannel } from '../types'

function time(value?: string | null) {
  return value ? new Date(value).toLocaleString('vi-VN') : '—'
}

export default function GenerationHistoryPage() {
  const { clusterId = '' } = useParams()
  const [history, setHistory] = useState<GenerationHistory | null>(null)
  const [error, setError] = useState<string | null>(null)
  const scriptGenerations = history?.videos.filter((video) => video.script_snapshot) ?? []

  const [channels, setChannels] = useState<YoutubeChannel[]>([])
  const load = useCallback(() => {
    getGenerationHistory(clusterId).then(setHistory).catch((reason: unknown) => setError(reason instanceof Error ? reason.message : 'Không tải được lịch sử.'))
  }, [clusterId])

  useEffect(() => {
    load()
    listYoutubeChannels().then(setChannels).catch(() => setChannels([]))
  }, [load])

  return (
    <main className="mx-auto max-w-6xl p-4 md:p-8">
      <Link className="text-sm text-blue-700 hover:underline" to={`/clusters/${clusterId}`}>← Cluster detail</Link>
      <h1 className="mt-3 text-2xl font-bold">Story, Script & Video History</h1>
      <p className="mt-1 break-all text-xs text-gray-500">Cluster: {clusterId}</p>
      {error && <p className="mt-4 text-sm text-red-600">{error}</p>}
      {!history && !error && <p className="mt-4 text-sm text-gray-500">Đang tải…</p>}
      {history && (
        <div className="mt-6 grid gap-6 lg:grid-cols-3">
          <section className="rounded-xl border bg-white p-5 shadow-sm">
            <h2 className="font-bold">Stories ({history.stories.length})</h2>
            <div className="mt-3 space-y-3">
              {history.stories.map((story) => (
                <details key={story.story_generation_id} className="rounded-lg border p-3">
                  <summary className="cursor-pointer text-sm font-semibold">{story.story_generation_id}</summary>
                  <p className="mt-2 text-xs text-gray-500">{story.status} · FactSheet rev {story.fact_sheet_revision ?? '?'} · {time(story.created_at)}</p>
                  <pre className="mt-2 max-h-64 overflow-auto rounded bg-gray-50 p-3 text-xs">{JSON.stringify(story.story_plan_snapshot, null, 2)}</pre>
                </details>
              ))}
              {history.stories.length === 0 && <p className="text-sm text-gray-400">Chưa có story.</p>}
            </div>
          </section>
          <section className="rounded-xl border bg-white p-5 shadow-sm">
            <h2 className="font-bold">Scripts ({scriptGenerations.length})</h2>
            <div className="mt-3 space-y-3">
              {scriptGenerations.map((video) => (
                <div key={video.video_generation_id} className="rounded-lg border p-3">
                  <p className="text-sm font-semibold">Script v{video.script_snapshot?.version ?? '?'}</p>
                  <p className="mt-1 text-xs text-gray-500">
                    {video.script_snapshot?.scenes.length ?? 0} scenes · {time(video.script_ready_at)}
                  </p>
                  <p className="mt-1 break-all text-[11px] text-gray-400">Story {video.story_generation_id}</p>
                  <details className="mt-2">
                    <summary className="cursor-pointer text-xs font-medium text-blue-700">Xem narration</summary>
                    <div className="mt-2 max-h-64 space-y-2 overflow-auto">
                      {video.script_snapshot?.scenes.map((scene) => (
                        <div key={scene.scene_id} className="rounded bg-gray-50 p-2 text-xs">
                          <strong>Scene {scene.order}:</strong> {scene.narration}
                        </div>
                      ))}
                    </div>
                  </details>
                  <Link className="mt-3 inline-block text-xs font-semibold text-blue-700 hover:underline" to={`/clusters/${clusterId}/videos/${video.video_generation_id}`}>
                    Mở script detail →
                  </Link>
                </div>
              ))}
              {scriptGenerations.length === 0 && <p className="text-sm text-gray-400">Chưa có script.</p>}
            </div>
          </section>
          <section className="rounded-xl border bg-white p-5 shadow-sm">
            <h2 className="font-bold">Videos ({history.videos.length})</h2>
            <div className="mt-3 space-y-3">
              {history.videos.map((video) => (
                <div key={video.video_generation_id} className="rounded-lg border p-3">
                  <Link to={`/clusters/${clusterId}/videos/${video.video_generation_id}`} className="block hover:text-blue-700">
                    <p className="break-all text-sm font-semibold">{video.video_generation_id}</p>
                    <p className="mt-1 text-xs text-gray-500">{video.status} · {time(video.created_at)} · Story {video.story_generation_id}</p>
                  </Link>
                  <GenerationUpload clusterId={clusterId} video={video} channels={channels} onStarted={load} />
                </div>
              ))}
              {history.videos.length === 0 && <p className="text-sm text-gray-400">Chưa có video.</p>}
            </div>
          </section>
        </div>
      )}
    </main>
  )
}
