import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { ApiError, getSystemStats } from '../api'
import type { SystemStats } from '../types'
import StatTile from '../components/StatTile'

type LoadState =
  | { kind: 'loading' }
  | { kind: 'error'; message: string }
  | { kind: 'ready'; data: SystemStats }

function formatDateTime(value?: string | null): string {
  if (!value) return '—'
  return new Date(value).toLocaleString('vi-VN', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit', second: '2-digit' })
}

// A `by_status`-shaped map has no fixed enum -- whatever statuses actually
// exist right now are what gets rendered, so a new pipeline stage/status
// shows up here without a frontend change.
function Breakdown({ title, counts, total }: { title: string; counts: Record<string, number>; total?: number }) {
  const entries = Object.entries(counts).sort((a, b) => b[1] - a[1])
  return (
    <section className="rounded-xl border border-gray-200 bg-white p-4 shadow-sm">
      <div className="mb-3 flex items-baseline justify-between">
        <h2 className="text-sm font-semibold text-gray-700">{title}</h2>
        {total !== undefined && <span className="text-xs text-gray-400">Tổng: {total}</span>}
      </div>
      {entries.length === 0 ? (
        <p className="text-xs text-gray-400">Chưa có dữ liệu.</p>
      ) : (
        <ul className="space-y-1.5">
          {entries.map(([status, count]) => (
            <li key={status} className="flex items-center justify-between text-sm">
              <span className="text-gray-600">{status}</span>
              <span className="font-semibold text-gray-900">{count}</span>
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}

export default function SystemStats() {
  const [state, setState] = useState<LoadState>({ kind: 'loading' })

  function load() {
    setState({ kind: 'loading' })
    getSystemStats()
      .then((data) => setState({ kind: 'ready', data }))
      .catch((err: unknown) =>
        setState({ kind: 'error', message: err instanceof ApiError ? err.message : 'Không tải được thống kê hệ thống.' }),
      )
  }

  useEffect(() => {
    load()
  }, [])

  return (
    <main className="mx-auto max-w-[1400px] px-4 py-6">
      <div className="mb-6 flex items-center justify-between">
        <div>
          <Link to="/" className="text-sm text-gray-500 hover:text-red-600">← Quay lại dashboard</Link>
          <h1 className="mt-2 text-2xl font-bold text-gray-900">Thống kê hệ thống</h1>
          <p className="mt-1 text-sm text-gray-500">
            Snapshot vận hành toàn hệ thống (cluster, group, video, publish, hàng đợi) -- xem services/system_stats_service.py (backend).
          </p>
        </div>
        {state.kind === 'ready' && (
          <div className="text-right">
            <button
              onClick={load}
              className="rounded-lg border border-gray-300 bg-white px-3 py-1.5 text-sm font-medium text-gray-700 hover:bg-gray-50"
            >
              Làm mới
            </button>
            <p className="mt-1 text-xs text-gray-400">Cập nhật lúc {formatDateTime(state.data.generated_at)}</p>
          </div>
        )}
      </div>

      {state.kind === 'loading' && <p className="rounded-xl border border-gray-200 bg-white p-8 text-center text-sm text-gray-500">Đang tải…</p>}
      {state.kind === 'error' && (
        <p className="rounded-xl border border-red-200 bg-red-50 p-8 text-center text-sm text-red-700">{state.message}</p>
      )}

      {state.kind === 'ready' && (
        <>
          <div className="mb-6 grid grid-cols-2 gap-4 sm:grid-cols-3 lg:grid-cols-6">
            <StatTile label="Tổng cluster" value={state.data.clusters.total} />
            <StatTile label="Đã gộp thành group" value={state.data.clusters.materialized_groups} tone="text-blue-600" />
            <StatTile label="Cluster đã bị fold" value={state.data.clusters.folded_into_group} tone="text-gray-500" />
            <StatTile label="Video job" value={state.data.video_jobs.total} />
            <StatTile label="Published hôm nay" value={state.data.publications.published_today} tone="text-green-600" />
            <StatTile
              label="Schedule đang bật"
              value={`${state.data.auto_publish.schedules_enabled}/${state.data.auto_publish.schedules_total}`}
              tone="text-blue-600"
            />
          </div>

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
            <Breakdown title="Cluster theo trạng thái" counts={state.data.clusters.by_status} total={state.data.clusters.total} />
            <Breakdown title="Cluster Group theo trạng thái" counts={state.data.cluster_groups.by_status} />
            <Breakdown title="Video job theo trạng thái" counts={state.data.video_jobs.by_status} total={state.data.video_jobs.total} />
            <Breakdown title="Publication theo trạng thái" counts={state.data.publications.by_status} />
            <Breakdown title="Slot auto-publish hôm nay" counts={state.data.auto_publish.slots_today_by_status} />
          </div>

          <h2 className="mb-3 mt-6 text-sm font-semibold text-gray-700">Hàng đợi xử lý pipeline</h2>
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
            {Object.entries(state.data.job_queues).map(([queue, counts]) => (
              <Breakdown key={queue} title={queue} counts={counts} />
            ))}
          </div>
        </>
      )}
    </main>
  )
}
