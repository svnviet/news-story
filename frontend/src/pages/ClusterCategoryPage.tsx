import { useEffect, useState } from 'react'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { ApiError, listCategoryClusters, removeClusterCategory } from '../api'
import type { CategoryClustersResponse, ClusterPackage } from '../types'
import StatusBadge from '../components/StatusBadge'

function formatDateTime(value?: string | null): string {
  if (!value) return '—'
  return new Date(value).toLocaleString('vi-VN', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' })
}

const PACKAGES: { id: ClusterPackage; label: string }[] = [
  { id: 'gov', label: 'Văn bản gov' },
  { id: 'football', label: 'Bóng đá toàn cầu' },
]
const PACKAGE_TONE: Record<ClusterPackage, string> = {
  gov: 'bg-red-50 text-red-700 border-red-200',
  football: 'bg-green-50 text-green-700 border-green-200',
  other: 'bg-gray-50 text-gray-600 border-gray-200',
}

type LoadState =
  | { kind: 'loading' }
  | { kind: 'error'; message: string }
  | { kind: 'ready'; data: CategoryClustersResponse }

// One page for every editorial cluster-category (/cluster-categories/:id);
// "Chính sách" is the first. A gov cluster is rooted in a government document;
// the news clusters about it are listed under it as "Tin liên quan".
export default function ClusterCategoryPage() {
  const { categoryId = '' } = useParams()
  const [searchParams, setSearchParams] = useSearchParams()
  const page = Number(searchParams.get('page') ?? '1')
  const pkg = searchParams.get('package') ?? ''
  const [state, setState] = useState<LoadState>({ kind: 'loading' })
  const [reload, setReload] = useState(0)
  const [removing, setRemoving] = useState<string | null>(null)
  const [actionError, setActionError] = useState<string | null>(null)
  const navigate = useNavigate()

  useEffect(() => {
    let cancelled = false
    setState({ kind: 'loading' })
    listCategoryClusters(categoryId, page, pkg || undefined)
      .then((data) => {
        if (!cancelled) setState({ kind: 'ready', data })
      })
      .catch((err: unknown) => {
        if (!cancelled) setState({ kind: 'error', message: err instanceof ApiError ? err.message : 'Không tải được danh sách cluster.' })
      })
    return () => {
      cancelled = true
    }
  }, [categoryId, page, pkg, reload])

  async function remove(clusterId: string) {
    setRemoving(clusterId)
    setActionError(null)
    try {
      await removeClusterCategory(clusterId, categoryId)
      setReload((value) => value + 1)
    } catch (err) {
      setActionError(err instanceof ApiError ? err.message : 'Không bỏ được cluster khỏi nhóm.')
    } finally {
      setRemoving(null)
    }
  }

  function selectPackage(target: string) {
    const next = new URLSearchParams(searchParams)
    next.delete('page')
    if (target) next.set('package', target)
    else next.delete('package')
    setSearchParams(next)
  }

  function goToPage(target: number) {
    const next = new URLSearchParams(searchParams)
    next.set('page', String(target))
    setSearchParams(next)
  }

  const title = state.kind === 'ready' ? state.data.category.name : categoryId

  return (
    <main className="mx-auto max-w-[1600px] px-4 py-6">
      <div className="mb-6">
        <Link to="/" className="text-sm text-gray-500 hover:text-red-600">← Quay lại dashboard</Link>
        <h1 className="mt-2 text-2xl font-bold text-gray-900">Cluster · {title}</h1>
        <p className="mt-1 text-sm text-gray-500">
          Mỗi cluster gốc là một văn bản của cơ quan nhà nước; các cụm tin báo nói về văn bản đó hiện ở mục &quot;Tin liên quan&quot;.
        </p>
      </div>

      {state.kind === 'loading' && <p className="rounded-xl border border-gray-200 bg-white p-8 text-center text-sm text-gray-500">Đang tải…</p>}
      {state.kind === 'error' && (
        <p className="rounded-xl border border-red-200 bg-red-50 p-8 text-center text-sm text-red-700">{state.message}</p>
      )}
      {actionError && <p className="mb-4 rounded-xl border border-red-200 bg-red-50 p-3 text-sm text-red-700">{actionError}</p>}

      {state.kind === 'ready' && (
        <div className="mb-3 flex flex-wrap gap-2">
          <button
            type="button"
            className={`rounded-full border px-3 py-1 text-xs ${pkg === '' ? 'border-gray-900 bg-gray-900 text-white' : 'border-gray-300 text-gray-600 hover:bg-gray-50'}`}
            onClick={() => selectPackage('')}
          >
            Tất cả · {Object.values(state.data.packages ?? {}).reduce((sum, n) => sum + n, 0)}
          </button>
          {PACKAGES.filter((item) => (state.data.packages?.[item.id] ?? 0) > 0 || pkg === item.id).map((item) => (
            <button
              key={item.id}
              type="button"
              className={`rounded-full border px-3 py-1 text-xs ${pkg === item.id ? 'border-gray-900 bg-gray-900 text-white' : 'border-gray-300 text-gray-600 hover:bg-gray-50'}`}
              onClick={() => selectPackage(item.id)}
            >
              {item.label} · {state.data.packages?.[item.id] ?? 0}
            </button>
          ))}
        </div>
      )}

      {state.kind === 'ready' && (
        <section className="overflow-hidden rounded-xl border border-gray-200 bg-white shadow-sm">
          <div className="overflow-x-auto">
            <table className="w-full min-w-[900px] border-collapse text-sm">
              <thead className="border-b border-gray-100 bg-gray-50">
                <tr>
                  <th scope="col" className="px-3 py-2 text-left font-semibold text-gray-500">Loại</th>
                  <th scope="col" className="px-3 py-2 text-left font-semibold text-gray-500">Tiêu đề</th>
                  <th scope="col" className="px-3 py-2 text-left font-semibold text-gray-500">Trạng thái</th>
                  <th scope="col" className="px-3 py-2 text-left font-semibold text-gray-500">Chuyên mục</th>
                  <th scope="col" className="px-3 py-2 text-right font-semibold text-gray-500">Bài/Nguồn</th>
                  <th scope="col" className="px-3 py-2 text-left font-semibold text-gray-500">Hoạt động cuối</th>
                  <th scope="col" className="px-3 py-2 text-left font-semibold text-gray-500">Gán lúc</th>
                  <th scope="col" className="px-3 py-2" />
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-100">
                {state.data.clusters.map((cluster) => (
                  <tr
                    key={cluster.cluster_id}
                    className="cursor-pointer hover:bg-gray-50"
                    onClick={() => navigate(`/clusters/${encodeURIComponent(cluster.cluster_id)}`)}
                  >
                    <td className="whitespace-nowrap px-3 py-2">
                      <span className={`rounded border px-2 py-0.5 text-xs ${PACKAGE_TONE[cluster.package] ?? PACKAGE_TONE.other}`}>
                        {PACKAGES.find((item) => item.id === cluster.package)?.label ?? 'Khác'}
                      </span>
                    </td>
                    <td className="max-w-md px-3 py-2">
                      <Link
                        to={`/clusters/${encodeURIComponent(cluster.cluster_id)}`}
                        className="font-medium text-gray-900 hover:underline"
                        onClick={(e) => e.stopPropagation()}
                      >
                        {cluster.canonical_title || cluster.cluster_id}
                      </Link>
                      {cluster.video_ready === false && (
                        <span
                          className="ml-2 rounded border border-amber-300 bg-amber-50 px-1.5 py-0.5 text-[11px] text-amber-700"
                          title={cluster.video_blocker ?? 'Chưa đủ fact để làm video'}
                        >
                          Thiếu nội dung
                        </span>
                      )}
                      {cluster.package === 'gov' && (
                        <p className="mt-0.5 text-xs text-gray-500">
                          {cluster.gov_document_numbers.join(', ')} · {cluster.member_count} cụm tin liên quan
                        </p>
                      )}
                      {cluster.related?.length > 0 && (
                        <details className="mt-1 text-xs" onClick={(e) => e.stopPropagation()}>
                          <summary className="cursor-pointer text-gray-500 hover:text-gray-700">
                            Tin liên quan ({cluster.member_count})
                          </summary>
                          <ul className="mt-1 space-y-0.5 border-l-2 border-gray-100 pl-3">
                            {cluster.related.map((item) => (
                              <li key={item.cluster_id}>
                                <Link
                                  to={`/clusters/${encodeURIComponent(item.cluster_id)}`}
                                  className="text-gray-700 hover:underline"
                                >
                                  {item.canonical_title || item.cluster_id}
                                </Link>
                                <span className="ml-1 text-gray-400">
                                  · {item.article_count} bài / {item.source_count} nguồn
                                </span>
                              </li>
                            ))}
                            {cluster.member_count > cluster.related.length && (
                              <li className="text-gray-400">… và {cluster.member_count - cluster.related.length} cụm khác</li>
                            )}
                          </ul>
                        </details>
                      )}
                    </td>
                    <td className="whitespace-nowrap px-3 py-2">
                      <StatusBadge label={cluster.status ?? '—'} tone="gray" />
                    </td>
                    <td className="whitespace-nowrap px-3 py-2 text-gray-700">{cluster.category_id ?? 'chưa phân loại'}</td>
                    <td className="whitespace-nowrap px-3 py-2 text-right text-gray-700">{cluster.article_count} bài / {cluster.source_count} nguồn</td>
                    <td className="whitespace-nowrap px-3 py-2 text-gray-500">{formatDateTime(cluster.last_activity_at)}</td>
                    <td className="whitespace-nowrap px-3 py-2 text-gray-500">{formatDateTime(cluster.assigned_at)}</td>
                    <td className="whitespace-nowrap px-3 py-2 text-right">
                      <button
                        type="button"
                        disabled={removing === cluster.cluster_id}
                        className="rounded border border-gray-300 px-2 py-1 text-xs text-gray-600 hover:bg-gray-50 disabled:opacity-50"
                        onClick={(e) => {
                          e.stopPropagation()
                          void remove(cluster.cluster_id)
                        }}
                      >
                        Bỏ khỏi nhóm
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            {state.data.clusters.length === 0 && (
              <p className="px-4 py-12 text-center text-sm text-gray-400">
                Chưa có cluster nào trong nhóm này.
              </p>
            )}
          </div>

          {state.data.total_pages > 1 && (
            <div className="flex items-center justify-between border-t border-gray-100 px-4 py-3 text-xs text-gray-500">
              <span>
                Trang {state.data.page}/{state.data.total_pages} · {state.data.total} cluster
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
