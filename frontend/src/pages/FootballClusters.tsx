import { useEffect, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { ApiError, listFootballClusters } from '../api'
import type { FootballClustersResponse, FootballHandoff } from '../types'
import StatusBadge from '../components/StatusBadge'

const EVENT_TYPES: { id: string; label: string }[] = [
  { id: '', label: 'Tất cả' },
  { id: 'match', label: 'Trận đấu' },
  { id: 'transfer', label: 'Chuyển nhượng' },
  { id: 'injury', label: 'Chấn thương' },
]

const HANDOFF_LABEL: Record<string, { label: string; tone: 'green' | 'amber' | 'red' | 'gray' }> = {
  send: { label: 'Đăng được', tone: 'green' },
  send_with_caveats: { label: 'Đăng kèm cảnh báo', tone: 'amber' },
  reject: { label: 'Không đăng', tone: 'red' },
}

function formatDateTime(value?: string | null): string {
  if (!value) return '—'
  // The service sends UTC without a zone suffix.
  return new Date(value.endsWith('Z') ? value : `${value}Z`).toLocaleString('vi-VN', {
    day: '2-digit',
    month: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
  })
}

function handoffBadge(handoff: FootballHandoff) {
  const info = handoff ? HANDOFF_LABEL[handoff] : null
  return <StatusBadge label={info?.label ?? 'Chưa đánh giá'} tone={info?.tone ?? 'gray'} />
}

type LoadState =
  | { kind: 'loading' }
  | { kind: 'error'; message: string }
  | { kind: 'ready'; data: FootballClustersResponse }

// Read-only list of football clusters from news-nlp-sports, fetched through
// story-api (/story-intelligence/football/clusters).
export default function FootballClusters() {
  const [searchParams, setSearchParams] = useSearchParams()
  const page = Number(searchParams.get('page') ?? '1')
  const eventType = searchParams.get('event_type') ?? ''
  const order = searchParams.get('order') ?? 'recent'
  const [state, setState] = useState<LoadState>({ kind: 'loading' })

  useEffect(() => {
    let cancelled = false
    setState({ kind: 'loading' })
    listFootballClusters(page, eventType || undefined, order)
      .then((data) => {
        if (!cancelled) setState({ kind: 'ready', data })
      })
      .catch((err: unknown) => {
        if (!cancelled) setState({ kind: 'error', message: err instanceof ApiError ? err.message : 'Không tải được cluster bóng đá.' })
      })
    return () => {
      cancelled = true
    }
  }, [page, eventType, order])

  function update(changes: Record<string, string>) {
    const next = new URLSearchParams(searchParams)
    next.delete('page')
    for (const [key, value] of Object.entries(changes)) {
      if (value) next.set(key, value)
      else next.delete(key)
    }
    setSearchParams(next)
  }

  function goToPage(target: number) {
    const next = new URLSearchParams(searchParams)
    next.set('page', String(target))
    setSearchParams(next)
  }

  return (
    <main className="mx-auto max-w-[1600px] px-4 py-6">
      <div className="mb-6">
        <Link to="/" className="text-sm text-gray-500 hover:text-red-600">← Quay lại dashboard</Link>
        <h1 className="mt-2 text-2xl font-bold text-gray-900">Cluster · Bóng đá</h1>
        <p className="mt-1 text-sm text-gray-500">
          Dữ liệu từ dịch vụ bóng đá (news-nlp-sports), chỉ đọc. Đây là dữ liệu mới nhất, chưa phải bản đã release để đăng.
          {state.kind === 'ready' && state.data.cluster_version ? ` Phiên bản cụm: ${state.data.cluster_version}.` : ''}
        </p>
      </div>

      <div className="mb-3 flex flex-wrap items-center gap-2">
        {EVENT_TYPES.map((item) => (
          <button
            key={item.id || 'all'}
            type="button"
            className={`rounded-full border px-3 py-1 text-xs ${eventType === item.id ? 'border-gray-900 bg-gray-900 text-white' : 'border-gray-300 text-gray-600 hover:bg-gray-50'}`}
            onClick={() => update({ event_type: item.id })}
          >
            {item.label}
          </button>
        ))}
        <select
          aria-label="Sắp xếp"
          className="ml-auto rounded border border-gray-300 px-2 py-1 text-xs text-gray-700"
          value={order}
          onChange={(e) => update({ order: e.target.value === 'recent' ? '' : e.target.value })}
        >
          <option value="recent">Mới nhất</option>
          <option value="size">Nhiều bài nhất</option>
        </select>
      </div>

      {state.kind === 'loading' && <p className="rounded-xl border border-gray-200 bg-white p-8 text-center text-sm text-gray-500">Đang tải…</p>}
      {state.kind === 'error' && (
        <p className="rounded-xl border border-red-200 bg-red-50 p-8 text-center text-sm text-red-700">{state.message}</p>
      )}

      {state.kind === 'ready' && (
        <section className="overflow-hidden rounded-xl border border-gray-200 bg-white shadow-sm">
          <div className="overflow-x-auto">
            <table className="w-full min-w-[800px] border-collapse text-sm">
              <thead className="border-b border-gray-100 bg-gray-50">
                <tr>
                  <th scope="col" className="px-3 py-2 text-left font-semibold text-gray-500">Loại</th>
                  <th scope="col" className="px-3 py-2 text-left font-semibold text-gray-500">Tiêu đề</th>
                  <th scope="col" className="px-3 py-2 text-left font-semibold text-gray-500">Ngày</th>
                  <th scope="col" className="px-3 py-2 text-left font-semibold text-gray-500">Đánh giá</th>
                  <th scope="col" className="px-3 py-2 text-right font-semibold text-gray-500">Bài</th>
                  <th scope="col" className="px-3 py-2 text-left font-semibold text-gray-500">Bài đầu</th>
                  <th scope="col" className="px-3 py-2 text-left font-semibold text-gray-500">Bài cuối</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-100">
                {state.data.clusters.map((cluster) => (
                  <tr key={cluster.cluster_id}>
                    <td className="whitespace-nowrap px-3 py-2 text-gray-700">
                      {EVENT_TYPES.find((item) => item.id === cluster.event_type)?.label ?? cluster.event_type}
                    </td>
                    <td className="max-w-md px-3 py-2 font-medium text-gray-900">
                      {cluster.title || (cluster.teams.length > 0 ? cluster.teams.join(' vs ') : Object.values(cluster.key).join(' · ')) || cluster.cluster_id}
                    </td>
                    <td className="whitespace-nowrap px-3 py-2 text-gray-500">{cluster.event_date ?? '—'}</td>
                    <td className="whitespace-nowrap px-3 py-2">{handoffBadge(cluster.handoff)}</td>
                    <td className="whitespace-nowrap px-3 py-2 text-right text-gray-700">{cluster.member_count}</td>
                    <td className="whitespace-nowrap px-3 py-2 text-gray-500">{formatDateTime(cluster.first_published_at)}</td>
                    <td className="whitespace-nowrap px-3 py-2 text-gray-500">{formatDateTime(cluster.last_published_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            {state.data.clusters.length === 0 && (
              <p className="px-4 py-12 text-center text-sm text-gray-400">Chưa có cluster bóng đá nào.</p>
            )}
          </div>
          {state.data.total_pages > 1 && (
            <div className="flex items-center justify-between border-t border-gray-100 px-4 py-3 text-sm text-gray-600">
              <span>{state.data.total} cluster · trang {state.data.page}/{state.data.total_pages}</span>
              <div className="flex gap-2">
                <button type="button" disabled={state.data.page <= 1} className="rounded border border-gray-300 px-3 py-1 disabled:opacity-40" onClick={() => goToPage(state.data.page - 1)}>Trước</button>
                <button type="button" disabled={state.data.page >= state.data.total_pages} className="rounded border border-gray-300 px-3 py-1 disabled:opacity-40" onClick={() => goToPage(state.data.page + 1)}>Sau</button>
              </div>
            </div>
          )}
        </section>
      )}
    </main>
  )
}
