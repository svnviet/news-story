import { useEffect, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { ApiError, getDashboard } from '../api'
import type { DashboardResponse } from '../types'
import StatTile from '../components/StatTile'
import StatusBadge from '../components/StatusBadge'

const TREND_TONE: Record<string, 'gray' | 'blue' | 'amber' | 'red'> = {
  normal: 'gray',
  rising: 'blue',
  trending: 'amber',
  hot: 'red',
  breaking: 'red',
}

type LoadState =
  | { kind: 'loading' }
  | { kind: 'error'; message: string }
  | { kind: 'ready'; data: DashboardResponse }

function isoDate(date: Date): string {
  return date.toISOString().slice(0, 10)
}

// Default range shown/queried when the URL carries no date_from/date_to --
// mirrors the backend's own default (services/dashboard_service.py::
// _resolve_date_range): the last 1 day.
function defaultDateTo(): string {
  return isoDate(new Date())
}
function defaultDateFrom(): string {
  return isoDate(new Date(Date.now() - 24 * 60 * 60 * 1000))
}

function formatDateTime(value?: string | null): string {
  if (!value) return '—'
  return new Date(value).toLocaleString('vi-VN', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' })
}

export default function Dashboard() {
  const [params, setParams] = useSearchParams()
  const [state, setState] = useState<LoadState>({ kind: 'loading' })

  const status = params.get('status') ?? ''
  const trendLevel = params.get('trend_level') ?? ''
  const category = params.get('category') ?? ''
  const scriptStatus = params.get('script_status') ?? ''
  const dateFrom = params.get('date_from') ?? defaultDateFrom()
  const dateTo = params.get('date_to') ?? defaultDateTo()
  // Separate from date_from/date_to (article publish-date range): filters
  // by when a member last joined the cluster. Off by default (no fallback
  // to a 1-day window) -- matches the backend's own default.
  const addedFrom = params.get('added_from') ?? ''
  const addedTo = params.get('added_to') ?? ''
  const page = Number(params.get('page') ?? '1')

  useEffect(() => {
    let cancelled = false
    setState({ kind: 'loading' })
    getDashboard({
      status,
      trend_level: trendLevel,
      category,
      script_status: scriptStatus,
      date_from: dateFrom,
      date_to: dateTo,
      added_from: addedFrom,
      added_to: addedTo,
      page,
    })
      .then((data) => {
        if (!cancelled) setState({ kind: 'ready', data })
      })
      .catch((err: unknown) => {
        if (!cancelled) setState({ kind: 'error', message: err instanceof ApiError ? err.message : 'Không tải được dashboard.' })
      })
    return () => {
      cancelled = true
    }
  }, [status, trendLevel, category, scriptStatus, dateFrom, dateTo, addedFrom, addedTo, page])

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

  return (
    <main className="mx-auto max-w-7xl px-4 py-6">
      <div className="mb-6 flex items-center justify-between">
        <div>
          <p className="text-xs font-semibold uppercase tracking-wider text-blue-600">Tin360 Editorial</p>
          <h1 className="text-2xl font-bold text-gray-900">Story Intelligence</h1>
          <p className="mt-1 text-sm text-gray-500">Theo dõi cluster, fact sheet, script và ảnh cho từng câu chuyện.</p>
        </div>
        <Link to="/auto-publish" className="text-sm text-blue-600 hover:underline">Tự động đăng video →</Link>
      </div>

      {state.kind === 'ready' && (
        <section className="mb-6 grid grid-cols-2 gap-3 md:grid-cols-3 lg:grid-cols-9">
          {([
            ['Chưa xử lý', state.data.stats.unprocessed, 'text-slate-700'],
            ['Tổng cluster', state.data.stats.clusters, 'text-blue-600'],
            ['Đang phát triển', state.data.stats.developing, 'text-blue-600'],
            ['Trending', state.data.stats.trending, 'text-red-600'],
            ['Cần review', state.data.stats.review, 'text-amber-600'],
            ['Category review', state.data.stats.category_review, 'text-orange-600'],
            ['Script draft', state.data.stats.script_draft, 'text-slate-700'],
            ['Script cần sửa', state.data.stats.script_review, 'text-amber-600'],
            ['Script thiếu dữ liệu', state.data.stats.script_insufficient, 'text-red-600'],
          ] as const).map(([label, value, tone]) => (
            <StatTile key={label} label={label} value={value} tone={tone} />
          ))}
        </section>
      )}

      <form className="mb-6 grid gap-3 rounded-xl border border-gray-200 bg-white p-4 shadow-sm md:grid-cols-7 lg:grid-cols-9" onSubmit={(e) => e.preventDefault()}>
        <select className="rounded-lg border border-gray-300 px-3 py-2 text-sm" value={status} onChange={(e) => updateParam('status', e.target.value)}>
          <option value="">Tất cả trạng thái</option>
          <option value="developing">Developing</option>
          <option value="active">Active</option>
          <option value="closed">Closed</option>
          <option value="merged">Merged</option>
        </select>
        <select className="rounded-lg border border-gray-300 px-3 py-2 text-sm" value={trendLevel} onChange={(e) => updateParam('trend_level', e.target.value)}>
          <option value="">Tất cả trend</option>
          <option value="normal">Normal</option>
          <option value="rising">Rising</option>
          <option value="trending">Trending</option>
          <option value="hot">Hot</option>
          <option value="breaking">Breaking</option>
        </select>
        <select className="rounded-lg border border-gray-300 px-3 py-2 text-sm" value={category} onChange={(e) => updateParam('category', e.target.value)}>
          <option value="">Tất cả danh mục</option>
          {state.kind === 'ready' && state.data.categories.map((value) => (
            <option key={value} value={value}>{value}</option>
          ))}
        </select>
        <select className="rounded-lg border border-gray-300 px-3 py-2 text-sm" value={scriptStatus} onChange={(e) => updateParam('script_status', e.target.value)}>
          <option value="">Tất cả script status</option>
          <option value="draft">Draft</option>
          <option value="needs_rewrite">Needs rewrite</option>
          <option value="insufficient_data">Insufficient data</option>
          <option value="not_generated">Not generated</option>
        </select>
        <label className="flex items-center gap-2 rounded-lg border border-gray-300 px-3 py-2 text-sm text-gray-500" title="Lọc theo published_at của các bài trong cluster">
          Ngày đăng từ
          <input
            type="date"
            className="w-full text-gray-900 outline-none"
            value={dateFrom}
            max={dateTo}
            onChange={(e) => updateParam('date_from', e.target.value)}
          />
        </label>
        <label className="flex items-center gap-2 rounded-lg border border-gray-300 px-3 py-2 text-sm text-gray-500" title="Lọc theo published_at của các bài trong cluster">
          đến
          <input
            type="date"
            className="w-full text-gray-900 outline-none"
            value={dateTo}
            min={dateFrom}
            onChange={(e) => updateParam('date_to', e.target.value)}
          />
        </label>
        <label className="flex items-center gap-2 rounded-lg border border-gray-300 px-3 py-2 text-sm text-gray-500" title="Lọc theo thời điểm bài viết mới nhất được thêm vào cluster">
          Tin thêm vào từ
          <input
            type="date"
            className="w-full text-gray-900 outline-none"
            value={addedFrom}
            max={addedTo || undefined}
            onChange={(e) => updateParam('added_from', e.target.value)}
          />
        </label>
        <label className="flex items-center gap-2 rounded-lg border border-gray-300 px-3 py-2 text-sm text-gray-500" title="Lọc theo thời điểm bài viết mới nhất được thêm vào cluster">
          đến
          <input
            type="date"
            className="w-full text-gray-900 outline-none"
            value={addedTo}
            min={addedFrom || undefined}
            onChange={(e) => updateParam('added_to', e.target.value)}
          />
        </label>
        <button
          type="button"
          className="rounded-lg border border-gray-300 px-4 py-2 text-sm text-gray-600 hover:bg-gray-50"
          onClick={() => setParams(new URLSearchParams())}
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
          <div className="divide-y divide-gray-100">
            {state.data.clusters.map((cluster) => (
              <Link
                key={cluster.cluster_id}
                to={`/clusters/${encodeURIComponent(cluster.cluster_id)}`}
                className="flex flex-col gap-2 px-4 py-3 hover:bg-gray-50 md:flex-row md:items-center md:justify-between"
              >
                <div>
                  <p className="font-medium text-gray-900">{cluster.canonical_title}</p>
                  <p className="mt-1 text-xs text-gray-500">
                    {cluster.source_count} nguồn · {cluster.article_count} bài · {cluster.category_id ?? 'chưa phân loại'}
                  </p>
                  <p className="mt-1 text-xs text-gray-400">
                    Tin đầu vào cluster: {formatDateTime(cluster.first_added_at)} · Tin mới nhất: {formatDateTime(cluster.last_added_at)}
                  </p>
                </div>
                <div className="flex flex-wrap items-center gap-2 text-xs">
                  <StatusBadge label={cluster.status} tone="gray" />
                  <StatusBadge label={cluster.trend.level} tone={TREND_TONE[cluster.trend.level] ?? 'gray'} />
                  {cluster.script_status && <StatusBadge label={`script: ${cluster.script_status}`} tone="blue" />}
                </div>
              </Link>
            ))}
            {state.data.clusters.length === 0 && (
              <p className="px-4 py-12 text-center text-sm text-gray-400">Không có cluster nào khớp bộ lọc.</p>
            )}
          </div>

          {state.data.total_pages > 1 && (
            <div className="flex items-center justify-between border-t border-gray-100 px-4 py-3 text-xs text-gray-500">
              <span>
                Trang {state.data.page}/{state.data.total_pages} · {state.data.total_clusters} cluster
              </span>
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
