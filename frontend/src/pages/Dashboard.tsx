import { useEffect, useMemo, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { ApiError, assignClusterCategory, getDashboard, removeClusterCategory } from '../api'
import type { Cluster, DashboardResponse } from '../types'
import StatTile from '../components/StatTile'
import StatusBadge from '../components/StatusBadge'
import { usePersistedFilters } from '../hooks/usePersistedFilters'

// First editorial cluster-category (cluster_categories, seeded by the
// backend); the dashboard's per-row button toggles a cluster in/out of it.
const POLICY_CATEGORY = { id: 'chinh-sach', name: 'Chính sách' }

const TREND_TONE: Record<string, 'gray' | 'blue' | 'amber' | 'red'> = {
  normal: 'gray',
  rising: 'blue',
  trending: 'amber',
  hot: 'red',
  breaking: 'red',
}

const VIDEO_TONE: Record<string, 'gray' | 'blue' | 'green' | 'red'> = {
  DRAFT: 'gray',
  GENERATING: 'blue',
  SCRIPT_READY: 'blue',
  VIDEO_READY: 'green',
  UPLOADING: 'blue',
  PUBLISHED: 'green',
  VIDEO_FAILED: 'red',
  UPLOAD_FAILED: 'red',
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

// Sorts within the current (server-paginated) page only -- consistent with
// keeping pagination server-side rather than adding a server sort param.
type SortKey = 'title' | 'status' | 'trend' | 'category' | 'articles' | 'script' | 'video' | 'youtube' | 'last_added'

const SORT_LABELS: Record<SortKey, string> = {
  title: 'Tiêu đề',
  status: 'Trạng thái',
  trend: 'Trend',
  category: 'Chuyên mục',
  articles: 'Bài/Nguồn',
  script: 'Script',
  video: 'Video',
  youtube: 'YouTube',
  last_added: 'Tin mới nhất',
}

const SORT_ACCESSORS: Record<SortKey, (c: Cluster) => string | number> = {
  title: (c) => c.canonical_title.toLowerCase(),
  status: (c) => c.status,
  trend: (c) => c.trend.score,
  category: (c) => c.category_id ?? '',
  articles: (c) => c.article_count,
  script: (c) => c.script_status ?? '',
  video: (c) => c.video_created_at ?? '',
  youtube: (c) => c.youtube_published_at ?? '',
  last_added: (c) => c.last_added_at ?? '',
}

function compareValues(a: string | number, b: string | number): number {
  if (typeof a === 'number' && typeof b === 'number') return a - b
  return String(a).localeCompare(String(b))
}

export default function Dashboard() {
  const [params, setParams] = usePersistedFilters('dashboard-filters')
  const [state, setState] = useState<LoadState>({ kind: 'loading' })
  const [sortKey, setSortKey] = useState<SortKey>('trend')
  const [sortDir, setSortDir] = useState<'asc' | 'desc'>('desc')
  const navigate = useNavigate()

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
  const minArticles = params.get('min_articles') ?? ''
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
      min_articles: minArticles ? Number(minArticles) : undefined,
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
  }, [status, trendLevel, category, scriptStatus, dateFrom, dateTo, addedFrom, addedTo, minArticles, page])

  const sortedClusters = useMemo(() => {
    if (state.kind !== 'ready') return []
    const accessor = SORT_ACCESSORS[sortKey]
    const sorted = [...state.data.clusters].sort((a, b) => compareValues(accessor(a), accessor(b)))
    return sortDir === 'asc' ? sorted : sorted.reverse()
  }, [state, sortKey, sortDir])

  function updateParam(key: string, value: string) {
    const next = new URLSearchParams(params)
    if (value) next.set(key, value)
    else next.delete(key)
    next.delete('page')
    setParams(next)
  }

  async function togglePolicy(cluster: Cluster) {
    const inPolicy = (cluster.cluster_category_ids ?? []).includes(POLICY_CATEGORY.id)
    try {
      if (inPolicy) await removeClusterCategory(cluster.cluster_id, POLICY_CATEGORY.id)
      else await assignClusterCategory(cluster.cluster_id, POLICY_CATEGORY.id)
    } catch (err) {
      window.alert(err instanceof ApiError ? err.message : 'Không cập nhật được nhóm cluster.')
      return
    }
    setState((current) => {
      if (current.kind !== 'ready') return current
      const clusters = current.data.clusters.map((item) => {
        if (item.cluster_id !== cluster.cluster_id) return item
        const others = (item.cluster_category_ids ?? []).filter((id) => id !== POLICY_CATEGORY.id)
        return { ...item, cluster_category_ids: inPolicy ? others : [...others, POLICY_CATEGORY.id] }
      })
      return { kind: 'ready', data: { ...current.data, clusters } }
    })
  }

  function goToPage(target: number) {
    const next = new URLSearchParams(params)
    next.set('page', String(target))
    setParams(next)
  }

  function toggleSort(key: SortKey) {
    if (key === sortKey) setSortDir((dir) => (dir === 'asc' ? 'desc' : 'asc'))
    else {
      setSortKey(key)
      setSortDir('asc')
    }
  }

  function Th({ sortkey: key, align = 'left' }: { sortkey: SortKey; align?: 'left' | 'right' }) {
    const active = sortKey === key
    return (
      <th
        scope="col"
        className={`cursor-pointer select-none whitespace-nowrap px-3 py-2 font-semibold text-gray-500 hover:text-gray-900 ${align === 'right' ? 'text-right' : 'text-left'}`}
        onClick={() => toggleSort(key)}
      >
        {SORT_LABELS[key]}
        <span className="ml-1 inline-block w-3 text-gray-400">{active ? (sortDir === 'asc' ? '↑' : '↓') : ''}</span>
      </th>
    )
  }

  return (
    <main className="mx-auto max-w-[1600px] px-4 py-6">
      <div className="mb-6 flex items-center justify-between">
        <div>
          <p className="text-xs font-semibold uppercase tracking-wider text-blue-600">Tin360 Editorial</p>
          <h1 className="text-2xl font-bold text-gray-900">Story Intelligence</h1>
          <p className="mt-1 text-sm text-gray-500">Theo dõi cluster, fact sheet, script và ảnh cho từng câu chuyện.</p>
        </div>
        <div className="flex items-center gap-4">
          <Link to="/google-trends/review" className="text-sm text-blue-600 hover:underline">Google Trends review →</Link>
          <Link to="/jobs" className="text-sm text-blue-600 hover:underline">Hàng đợi xử lý →</Link>
          <Link to="/cluster-groups" className="text-sm text-blue-600 hover:underline">Cluster Groups →</Link>
          <Link to={`/cluster-categories/${POLICY_CATEGORY.id}`} className="text-sm text-blue-600 hover:underline">Cluster {POLICY_CATEGORY.name} →</Link>
          <Link to="/auto-publish" className="text-sm text-blue-600 hover:underline">Tự động đăng video →</Link>
          <Link to="/system-stats" className="text-sm text-blue-600 hover:underline">Thống kê hệ thống →</Link>
          <Link to="/traffic-stats" className="text-sm text-blue-600 hover:underline">Lượt truy cập →</Link>
        </div>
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

      <form className="mb-6 grid gap-3 rounded-xl border border-gray-200 bg-white p-4 shadow-sm md:grid-cols-8 lg:grid-cols-10" onSubmit={(e) => e.preventDefault()}>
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
        <label className="flex items-center gap-2 rounded-lg border border-gray-300 px-3 py-2 text-sm text-gray-500" title="Chỉ hiện cluster có từ N bài trở lên">
          Tối thiểu
          <input
            type="number"
            min={1}
            step={1}
            placeholder="Số bài"
            className="w-full text-gray-900 outline-none"
            value={minArticles}
            onChange={(e) => updateParam('min_articles', e.target.value)}
          />
        </label>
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
          <div className="overflow-x-auto">
            <table className="w-full min-w-[1100px] border-collapse text-sm">
              <thead className="border-b border-gray-100 bg-gray-50">
                <tr>
                  <Th sortkey="title" />
                  <Th sortkey="status" />
                  <Th sortkey="trend" />
                  <Th sortkey="category" />
                  <Th sortkey="articles" align="right" />
                  <Th sortkey="script" />
                  <Th sortkey="video" />
                  <Th sortkey="youtube" />
                  <Th sortkey="last_added" />
                  <th scope="col" className="px-3 py-2" />
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-100">
                {sortedClusters.map((cluster) => (
                  <tr
                    key={cluster.cluster_id}
                    className="cursor-pointer hover:bg-gray-50"
                    onClick={() => navigate(`/clusters/${encodeURIComponent(cluster.cluster_id)}`)}
                  >
                    <td className="max-w-xs px-3 py-2">
                      <Link to={`/clusters/${encodeURIComponent(cluster.cluster_id)}`} className="font-medium text-gray-900 hover:underline" onClick={(e) => e.stopPropagation()}>
                        {cluster.canonical_title}
                      </Link>
                    </td>
                    <td className="whitespace-nowrap px-3 py-2">
                      <StatusBadge label={cluster.status} tone="gray" />
                    </td>
                    <td className="whitespace-nowrap px-3 py-2">
                      <StatusBadge label={`${cluster.trend.level} · ${Math.round(cluster.trend.score)}`} tone={TREND_TONE[cluster.trend.level] ?? 'gray'} />
                    </td>
                    <td className="whitespace-nowrap px-3 py-2 text-gray-700">{cluster.category_id ?? 'chưa phân loại'}</td>
                    <td className="whitespace-nowrap px-3 py-2 text-right text-gray-700">{cluster.article_count} bài / {cluster.source_count} nguồn</td>
                    <td className="whitespace-nowrap px-3 py-2">
                      {cluster.script_status ? <StatusBadge label={cluster.script_status} tone="blue" /> : <span className="text-xs text-gray-400">—</span>}
                    </td>
                    <td className="whitespace-nowrap px-3 py-2">
                      {cluster.video_status ? (
                        <div className="flex flex-col gap-0.5">
                          <StatusBadge label={cluster.video_status} tone={VIDEO_TONE[cluster.video_status] ?? 'gray'} />
                          {cluster.video_created_at && <span className="text-[11px] text-gray-400">{formatDateTime(cluster.video_created_at)}</span>}
                        </div>
                      ) : (
                        <span className="text-xs text-gray-400">Chưa có video</span>
                      )}
                    </td>
                    <td className="whitespace-nowrap px-3 py-2">
                      {cluster.youtube_published_at ? (
                        <div className="flex flex-col gap-0.5">
                          <StatusBadge label="Đã đăng" tone="green" />
                          <span className="text-[11px] text-gray-400">{formatDateTime(cluster.youtube_published_at)}</span>
                        </div>
                      ) : (
                        <span className="text-xs text-gray-400">Chưa đăng</span>
                      )}
                    </td>
                    <td className="whitespace-nowrap px-3 py-2 text-gray-500">{formatDateTime(cluster.last_added_at)}</td>
                    <td className="whitespace-nowrap px-3 py-2 text-right">
                      {(cluster.cluster_category_ids ?? []).includes(POLICY_CATEGORY.id) ? (
                        <button
                          type="button"
                          title={`Bỏ khỏi nhóm ${POLICY_CATEGORY.name}`}
                          className="rounded border border-green-300 bg-green-50 px-2 py-1 text-xs text-green-700 hover:bg-green-100"
                          onClick={(e) => {
                            e.stopPropagation()
                            void togglePolicy(cluster)
                          }}
                        >
                          ✓ {POLICY_CATEGORY.name}
                        </button>
                      ) : (
                        <button
                          type="button"
                          className="rounded border border-gray-300 px-2 py-1 text-xs text-gray-600 hover:bg-gray-50"
                          onClick={(e) => {
                            e.stopPropagation()
                            void togglePolicy(cluster)
                          }}
                        >
                          + {POLICY_CATEGORY.name}
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            {sortedClusters.length === 0 && (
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
