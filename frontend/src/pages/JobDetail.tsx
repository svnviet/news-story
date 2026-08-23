import { useCallback, useEffect, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { ApiError, getJob, requeueJob } from '../api'
import type { Job, JobQueue } from '../types'
import StatusBadge, { type BadgeTone } from '../components/StatusBadge'

type LoadState =
  | { kind: 'loading' }
  | { kind: 'error'; message: string }
  | { kind: 'ready'; data: Job }

function statusTone(status: string): BadgeTone {
  if (status === 'failed') return 'red'
  if (status === 'completed' || status === 'published') return 'green'
  if (status === 'processing') return 'blue'
  return 'gray'
}

function formatDateTime(value?: string | null): string {
  if (!value) return '—'
  return new Date(value).toLocaleString('vi-VN', { day: '2-digit', month: '2-digit', year: 'numeric', hour: '2-digit', minute: '2-digit', second: '2-digit' })
}

// Fields already rendered explicitly above -- everything else on the doc
// (queue-specific extras) is dumped as raw JSON below instead of listed
// field-by-field, since each queue's payload shape differs.
const KNOWN_FIELDS = new Set([
  '_id', 'queue', 'status', 'priority', 'attempts', 'queued_at', 'started_at',
  'finished_at', 'updated_at', 'result', 'last_error', 'cluster_id', 'source_item_id',
])

export default function JobDetail() {
  const { queue = '', jobId = '' } = useParams()
  const [state, setState] = useState<LoadState>({ kind: 'loading' })
  const [retrying, setRetrying] = useState(false)

  const load = useCallback(() => {
    setState({ kind: 'loading' })
    getJob(queue as JobQueue, jobId)
      .then((data) => setState({ kind: 'ready', data }))
      .catch((err: unknown) => setState({ kind: 'error', message: err instanceof ApiError ? err.message : 'Không tải được job.' }))
  }, [queue, jobId])

  useEffect(load, [load])

  async function handleRetry() {
    setRetrying(true)
    try {
      await requeueJob(queue as JobQueue, jobId)
      load()
    } catch (err) {
      setState({ kind: 'error', message: err instanceof ApiError ? err.message : 'Không retry được job.' })
    } finally {
      setRetrying(false)
    }
  }

  if (state.kind === 'loading') return <p className="mx-auto max-w-3xl px-4 py-8 text-center text-sm text-gray-500">Đang tải…</p>
  if (state.kind === 'error') {
    return (
      <main className="mx-auto max-w-3xl px-4 py-6">
        <Link to="/jobs" className="mb-4 inline-block text-sm text-blue-600 hover:underline">← Hàng đợi</Link>
        <p className="rounded-xl border border-red-200 bg-red-50 p-8 text-center text-sm text-red-700">{state.message}</p>
      </main>
    )
  }

  const job = state.data
  const extra = Object.fromEntries(Object.entries(job).filter(([key]) => !KNOWN_FIELDS.has(key)))

  return (
    <main className="mx-auto max-w-3xl px-4 py-6">
      <Link to="/jobs" className="mb-4 inline-block text-sm text-blue-600 hover:underline">← Hàng đợi</Link>

      <div className="mb-6 flex items-start justify-between gap-3">
        <div>
          <p className="text-xs font-semibold uppercase tracking-wider text-blue-600">{job.queue}</p>
          <h1 className="mt-1 font-mono text-lg font-bold text-gray-900">{job._id}</h1>
          <div className="mt-2"><StatusBadge label={job.status} tone={statusTone(job.status)} /></div>
        </div>
        {job.status === 'failed' && (
          <button
            onClick={handleRetry}
            disabled={retrying}
            className="rounded-lg bg-gray-900 px-4 py-2 text-sm font-semibold text-white disabled:cursor-not-allowed disabled:opacity-40"
          >
            {retrying ? 'Đang retry…' : 'Retry'}
          </button>
        )}
      </div>

      <div className="grid grid-cols-2 gap-3 rounded-xl border border-gray-200 bg-white p-4 shadow-sm sm:grid-cols-3">
        <div>
          <p className="text-xs text-gray-500">Lần thử</p>
          <p className="mt-1 font-semibold text-gray-900">{job.attempts}</p>
        </div>
        <div>
          <p className="text-xs text-gray-500">Priority</p>
          <p className="mt-1 font-semibold text-gray-900">{job.priority}</p>
        </div>
        {job.cluster_id && (
          <div>
            <p className="text-xs text-gray-500">Cluster</p>
            <Link to={`/clusters/${encodeURIComponent(String(job.cluster_id))}`} className="mt-1 block truncate font-mono text-xs text-blue-600 hover:underline">
              {job.cluster_id}
            </Link>
          </div>
        )}
        {job.source_item_id && (
          <div>
            <p className="text-xs text-gray-500">Source item</p>
            <p className="mt-1 truncate font-mono text-xs text-gray-700">{job.source_item_id}</p>
          </div>
        )}
        <div>
          <p className="text-xs text-gray-500">Ngày tạo</p>
          <p className="mt-1 text-gray-900">{formatDateTime(job.queued_at)}</p>
        </div>
        <div>
          <p className="text-xs text-gray-500">Bắt đầu chạy</p>
          <p className="mt-1 text-gray-900">{formatDateTime(job.started_at)}</p>
        </div>
        <div>
          <p className="text-xs text-gray-500">Xử lý xong</p>
          <p className="mt-1 text-gray-900">{formatDateTime(job.finished_at)}</p>
        </div>
      </div>

      {job.last_error && (
        <div className="mt-4 rounded-xl border border-red-200 bg-red-50 p-4">
          <p className="text-xs font-semibold uppercase text-red-700">Lỗi</p>
          <pre className="mt-2 whitespace-pre-wrap break-all text-xs text-red-700">{job.last_error}</pre>
        </div>
      )}

      {job.result != null && (
        <div className="mt-4 rounded-xl border border-gray-200 bg-white p-4 shadow-sm">
          <p className="text-xs font-semibold uppercase text-gray-500">Result</p>
          <pre className="mt-2 max-h-96 overflow-auto rounded-lg bg-gray-50 p-3 text-xs text-gray-700">{JSON.stringify(job.result, null, 2)}</pre>
        </div>
      )}

      {Object.keys(extra).length > 0 && (
        <div className="mt-4 rounded-xl border border-gray-200 bg-white p-4 shadow-sm">
          <p className="text-xs font-semibold uppercase text-gray-500">Thông tin khác</p>
          <pre className="mt-2 max-h-96 overflow-auto rounded-lg bg-gray-50 p-3 text-xs text-gray-700">{JSON.stringify(extra, null, 2)}</pre>
        </div>
      )}
    </main>
  )
}
