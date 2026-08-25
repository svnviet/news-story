import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { ApiError, listJobs, requeueJob } from '../api'
import { JOB_QUEUES, type Job, type JobListResponse, type JobQueue } from '../types'
import StatusBadge, { type BadgeTone } from '../components/StatusBadge'
import { usePersistedFilters } from '../hooks/usePersistedFilters'

const QUEUE_LABELS: Record<JobQueue, string> = {
  cluster_jobs: 'Clustering',
  context_jobs: 'Context (fact sheet)',
  verification_jobs: 'Verification',
  script_jobs: 'Script',
  media_jobs: 'Media',
}

function statusTone(status: string): BadgeTone {
  if (status === 'failed') return 'red'
  if (status === 'completed' || status === 'published') return 'green'
  if (status === 'processing') return 'blue'
  return 'gray'
}

function formatDateTime(value?: string | null): string {
  if (!value) return '—'
  return new Date(value).toLocaleString('vi-VN', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' })
}

function identityOf(job: Job): string {
  return String(job.cluster_id ?? job.source_item_id ?? job._id)
}

type LoadState =
  | { kind: 'loading' }
  | { kind: 'error'; message: string }
  | { kind: 'ready'; data: JobListResponse }

export default function JobsList() {
  const [params, setParams] = usePersistedFilters('jobs-filters')
  const [state, setState] = useState<LoadState>({ kind: 'loading' })
  const [retrying, setRetrying] = useState<string | null>(null)

  const queue = (params.get('queue') as JobQueue) || 'cluster_jobs'
  const outcome = (params.get('outcome') as 'ok' | 'error' | '') || ''
  const sort = (params.get('sort') as 'queued_at' | 'finished_at') || 'queued_at'
  const direction = (params.get('direction') as 'asc' | 'desc') || 'desc'
  const page = Number(params.get('page') ?? '1')

  function load() {
    setState({ kind: 'loading' })
    listJobs({ queue, outcome: outcome || undefined, sort, direction, page })
      .then((data) => setState({ kind: 'ready', data }))
      .catch((err: unknown) => setState({ kind: 'error', message: err instanceof ApiError ? err.message : 'Không tải được danh sách job.' }))
  }

  useEffect(load, [queue, outcome, sort, direction, page])

  function updateParam(key: string, value: string) {
    const next = new URLSearchParams(params)
    if (value) next.set(key, value)
    else next.delete(key)
    next.delete('page')
    setParams(next)
  }

  function goToPage(target: number) {
    const next = new URLSearchParams(params)
    next.set('page', String(target))
    setParams(next)
  }

  async function handleRetry(job: Job) {
    setRetrying(job._id)
    try {
      await requeueJob(job.queue, job._id)
      load()
    } catch (err) {
      setState({ kind: 'error', message: err instanceof ApiError ? err.message : 'Không retry được job.' })
    } finally {
      setRetrying(null)
    }
  }

  return (
    <main className="mx-auto max-w-6xl px-4 py-6">
      <div className="mb-6 flex items-center justify-between">
        <div>
          <p className="text-xs font-semibold uppercase tracking-wider text-blue-600">Tin360 Editorial</p>
          <h1 className="text-2xl font-bold text-gray-900">Hàng đợi xử lý</h1>
          <p className="mt-1 text-sm text-gray-500">Theo dõi job của từng queue, lọc theo trạng thái, retry job lỗi.</p>
        </div>
        <Link to="/" className="text-sm text-blue-600 hover:underline">← Dashboard</Link>
      </div>

      <form className="mb-6 grid gap-3 rounded-xl border border-gray-200 bg-white p-4 shadow-sm sm:grid-cols-2 lg:grid-cols-5" onSubmit={(e) => e.preventDefault()}>
        <select className="rounded-lg border border-gray-300 px-3 py-2 text-sm" value={queue} onChange={(e) => updateParam('queue', e.target.value)}>
          {JOB_QUEUES.map((q) => (
            <option key={q} value={q}>{QUEUE_LABELS[q]}</option>
          ))}
        </select>
        <select className="rounded-lg border border-gray-300 px-3 py-2 text-sm" value={outcome} onChange={(e) => updateParam('outcome', e.target.value)}>
          <option value="">Tất cả trạng thái</option>
          <option value="ok">OK (không lỗi)</option>
          <option value="error">Error (lỗi)</option>
        </select>
        <select className="rounded-lg border border-gray-300 px-3 py-2 text-sm" value={sort} onChange={(e) => updateParam('sort', e.target.value)}>
          <option value="queued_at">Sắp xếp: ngày tạo</option>
          <option value="finished_at">Sắp xếp: ngày xử lý xong</option>
        </select>
        <select className="rounded-lg border border-gray-300 px-3 py-2 text-sm" value={direction} onChange={(e) => updateParam('direction', e.target.value)}>
          <option value="desc">Mới nhất trước</option>
          <option value="asc">Cũ nhất trước</option>
        </select>
        <button
          type="button"
          className="rounded-lg border border-gray-300 px-4 py-2 text-sm text-gray-600 hover:bg-gray-50"
          onClick={() => setParams(new URLSearchParams({ queue }))}
        >
          Xóa bộ lọc
        </button>
      </form>

      {state.kind === 'loading' && <p className="rounded-xl border border-gray-200 bg-white p-8 text-center text-sm text-gray-500">Đang tải…</p>}
      {state.kind === 'error' && (
        <p className="rounded-xl border border-red-200 bg-red-50 p-8 text-center text-sm text-red-700">{state.message}</p>
      )}

      {state.kind === 'ready' && (
        <section className="overflow-hidden rounded-xl border border-gray-200 bg-white shadow-sm">
          <div className="overflow-x-auto">
            <table className="w-full min-w-[900px] border-collapse text-sm">
              <thead className="border-b border-gray-100 bg-gray-50">
                <tr>
                  <th className="px-3 py-2 text-left font-semibold text-gray-500">Trạng thái</th>
                  <th className="px-3 py-2 text-left font-semibold text-gray-500">Cluster / Item</th>
                  <th className="px-3 py-2 text-right font-semibold text-gray-500">Lần thử</th>
                  <th className="px-3 py-2 text-left font-semibold text-gray-500">Ngày tạo</th>
                  <th className="px-3 py-2 text-left font-semibold text-gray-500">Ngày xử lý xong</th>
                  <th className="px-3 py-2 text-left font-semibold text-gray-500">Lỗi</th>
                  <th className="px-3 py-2 text-right font-semibold text-gray-500"></th>
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-100">
                {state.data.jobs.map((job) => (
                  <tr key={job._id} className="hover:bg-gray-50">
                    <td className="whitespace-nowrap px-3 py-2"><StatusBadge label={job.status} tone={statusTone(job.status)} /></td>
                    <td className="max-w-xs truncate px-3 py-2 font-mono text-xs text-gray-700">
                      <Link to={`/jobs/${job.queue}/${job._id}`} className="hover:underline">{identityOf(job)}</Link>
                    </td>
                    <td className="px-3 py-2 text-right text-gray-500">{job.attempts}</td>
                    <td className="whitespace-nowrap px-3 py-2 text-gray-500">{formatDateTime(job.queued_at)}</td>
                    <td className="whitespace-nowrap px-3 py-2 text-gray-500">{formatDateTime(job.finished_at)}</td>
                    <td className="max-w-xs truncate px-3 py-2 text-xs text-red-500" title={job.last_error ?? ''}>{job.last_error ?? '—'}</td>
                    <td className="whitespace-nowrap px-3 py-2 text-right">
                      {job.status === 'failed' && (
                        <button
                          onClick={() => handleRetry(job)}
                          disabled={retrying === job._id}
                          className="rounded-lg border border-gray-300 px-3 py-1 text-xs font-semibold text-gray-700 hover:bg-gray-50 disabled:cursor-not-allowed disabled:opacity-50"
                        >
                          {retrying === job._id ? 'Đang retry…' : 'Retry'}
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            {state.data.jobs.length === 0 && (
              <p className="px-4 py-12 text-center text-sm text-gray-400">Không có job nào khớp bộ lọc.</p>
            )}
          </div>

          {state.data.total_pages > 1 && (
            <div className="flex items-center justify-between border-t border-gray-100 px-4 py-3 text-xs text-gray-500">
              <span>Trang {state.data.page}/{state.data.total_pages} · {state.data.total} job</span>
              <div className="flex gap-2">
                <button
                  disabled={state.data.page <= 1}
                  onClick={() => goToPage(state.data.page - 1)}
                  className="rounded border border-gray-300 px-3 py-1 disabled:cursor-not-allowed disabled:opacity-50"
                >
                  ← Trước
                </button>
                <button
                  disabled={state.data.page >= state.data.total_pages}
                  onClick={() => goToPage(state.data.page + 1)}
                  className="rounded border border-gray-300 px-3 py-1 disabled:cursor-not-allowed disabled:opacity-50"
                >
                  Sau →
                </button>
              </div>
            </div>
          )}
        </section>
      )}
    </main>
  )
}
