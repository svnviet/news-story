import { useEffect, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { ApiError, listClusterGroups, listRecapGroups } from '../api'
import type { ClusterGroup, ClusterGroupStatus, ClusterGroupType, RecapGroup } from '../types'
import StatusBadge from '../components/StatusBadge'
import { usePersistedFilters } from '../hooks/usePersistedFilters'

const STATUS_TONE: Record<ClusterGroupStatus, 'gray' | 'blue' | 'green' | 'red'> = {
  proposed: 'blue',
  approved: 'blue',
  materialized: 'green',
  rejected: 'red',
}

const GROUP_TYPE_LABEL: Record<ClusterGroupType, string> = {
  same_event: 'Cùng sự kiện',
  topic_series: 'Chuỗi chủ đề',
}

function formatDateTime(value?: string | null): string {
  if (!value) return '—'
  return new Date(value).toLocaleString('vi-VN', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' })
}

// The page lists two kinds of rows: cluster groups and weekly recaps.
type TypeFilter = ClusterGroupType | 'weekly_recap' | ''

const RECAP_STATUSES = ['draft', 'sent', 'rendering', 'completed', 'failed', 'cancelled']

const RECAP_STATUS_TONE: Record<RecapGroup['status'], 'gray' | 'blue' | 'green' | 'red' | 'amber'> = {
  draft: 'gray',
  sent: 'blue',
  rendering: 'amber',
  completed: 'green',
  failed: 'red',
  cancelled: 'red',
  merged: 'gray',
}

type LoadState =
  | { kind: 'loading' }
  | { kind: 'error'; message: string }
  | { kind: 'ready'; data: ClusterGroup[]; recaps: RecapGroup[] }

export default function ClusterGroups() {
  const [params, setParams] = usePersistedFilters('cluster-groups-filters')
  const [state, setState] = useState<LoadState>({ kind: 'loading' })
  const navigate = useNavigate()
  const status = (params.get('status') ?? '') as ClusterGroupStatus | ''
  const groupType = (params.get('group_type') ?? '') as TypeFilter

  useEffect(() => {
    let cancelled = false
    setState({ kind: 'loading' })
    // Recap statuses differ from cluster-group statuses: a recap-only status
    // hides cluster groups, a cluster-group-only status hides recaps.
    const recapStatus = RECAP_STATUSES.includes(status) ? status : ''
    const wantGroups = groupType !== 'weekly_recap' && !recapStatus
    const wantRecaps = (groupType === '' || groupType === 'weekly_recap') && (status === '' || recapStatus !== '')
    Promise.all([
      wantGroups ? listClusterGroups(status, groupType as ClusterGroupType | '') : Promise.resolve([] as ClusterGroup[]),
      wantRecaps ? listRecapGroups(recapStatus as RecapGroup['status'] | '') : Promise.resolve([] as RecapGroup[]),
    ])
      .then(([data, recaps]) => {
        if (!cancelled) setState({ kind: 'ready', data, recaps })
      })
      .catch((err: unknown) => {
        if (!cancelled) setState({ kind: 'error', message: err instanceof ApiError ? err.message : 'Không tải được danh sách group.' })
      })
    return () => {
      cancelled = true
    }
  }, [status, groupType])

  function updateStatus(value: string) {
    const next = new URLSearchParams(params)
    if (value) next.set('status', value)
    else next.delete('status')
    setParams(next)
  }

  function updateGroupType(value: string) {
    const next = new URLSearchParams(params)
    if (value) next.set('group_type', value)
    else next.delete('group_type')
    setParams(next)
  }

  return (
    <main className="mx-auto max-w-[1600px] px-4 py-6">
      <div className="mb-6 flex items-center justify-between">
        <div>
          <Link to="/" className="text-sm text-gray-500 hover:text-red-600">← Quay lại dashboard</Link>
          <h1 className="mt-2 text-2xl font-bold text-gray-900">Cluster Groups</h1>
          <p className="mt-1 text-sm text-gray-500">
            Nhóm nhiều cluster cùng sự kiện lại để dựng 1 video dài -- xem pipeline/grouping/ (backend).
          </p>
        </div>
      </div>

      <form className="mb-6 flex gap-3 rounded-xl border border-gray-200 bg-white p-4 shadow-sm" onSubmit={(e) => e.preventDefault()}>
        <select className="rounded-lg border border-gray-300 px-3 py-2 text-sm" value={status} onChange={(e) => updateStatus(e.target.value)}>
          <option value="">Tất cả trạng thái</option>
          <option value="proposed">Proposed (chờ duyệt)</option>
          <option value="approved">Approved</option>
          <option value="materialized">Materialized (đã gộp)</option>
          <option value="rejected">Rejected</option>
          <option value="draft">Recap: draft</option>
          <option value="rendering">Recap: đang dựng</option>
          <option value="completed">Recap: hoàn tất</option>
          <option value="failed">Recap: lỗi</option>
        </select>
        <select className="rounded-lg border border-gray-300 px-3 py-2 text-sm" value={groupType} onChange={(e) => updateGroupType(e.target.value)}>
          <option value="">Tất cả loại</option>
          <option value="same_event">Cùng sự kiện</option>
          <option value="topic_series">Chuỗi chủ đề</option>
          <option value="weekly_recap">Recap tuần</option>
        </select>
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
                  <th scope="col" className="px-3 py-2 text-left font-semibold text-gray-500">Sự kiện</th>
                  <th scope="col" className="px-3 py-2 text-left font-semibold text-gray-500">Trạng thái</th>
                  <th scope="col" className="px-3 py-2 text-left font-semibold text-gray-500">Loại</th>
                  <th scope="col" className="px-3 py-2 text-left font-semibold text-gray-500">Chuyên mục</th>
                  <th scope="col" className="px-3 py-2 text-right font-semibold text-gray-500">Số cluster</th>
                  <th scope="col" className="px-3 py-2 text-left font-semibold text-gray-500">Tạo lúc</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-100">
                {state.recaps.map((recap) => (
                  <tr
                    key={recap.group_id}
                    className="cursor-pointer hover:bg-gray-50"
                    onClick={() => navigate(`/recap-groups/${encodeURIComponent(recap.group_id)}`)}
                  >
                    <td className="max-w-md px-3 py-2">
                      <Link
                        to={`/recap-groups/${encodeURIComponent(recap.group_id)}`}
                        className="font-medium text-gray-900 hover:underline"
                        onClick={(e) => e.stopPropagation()}
                      >
                        {recap.title || recap.group_id}
                      </Link>
                    </td>
                    <td className="whitespace-nowrap px-3 py-2">
                      <StatusBadge label={recap.status} tone={RECAP_STATUS_TONE[recap.status] ?? 'gray'} />
                    </td>
                    <td className="whitespace-nowrap px-3 py-2">
                      <StatusBadge label="Recap tuần" tone="amber" />
                    </td>
                    <td className="whitespace-nowrap px-3 py-2 text-gray-700">{recap.week ?? '—'}</td>
                    <td className="whitespace-nowrap px-3 py-2 text-right text-gray-700">{(recap.members ?? recap.items ?? []).length}</td>
                    <td className="whitespace-nowrap px-3 py-2 text-gray-500">{formatDateTime(recap.created_at)}</td>
                  </tr>
                ))}
                {state.data.map((group) => (
                  <tr
                    key={group.group_id}
                    className="cursor-pointer hover:bg-gray-50"
                    onClick={() => navigate(`/cluster-groups/${encodeURIComponent(group.group_id)}`)}
                  >
                    <td className="max-w-md px-3 py-2">
                      <Link
                        to={`/cluster-groups/${encodeURIComponent(group.group_id)}`}
                        className="font-medium text-gray-900 hover:underline"
                        onClick={(e) => e.stopPropagation()}
                      >
                        {group.canonical_title || group.group_id}
                      </Link>
                    </td>
                    <td className="whitespace-nowrap px-3 py-2">
                      <StatusBadge label={group.status} tone={STATUS_TONE[group.status] ?? 'gray'} />
                    </td>
                    <td className="whitespace-nowrap px-3 py-2">
                      <StatusBadge
                        label={GROUP_TYPE_LABEL[group.group_type ?? 'same_event']}
                        tone={group.group_type === 'topic_series' ? 'blue' : 'gray'}
                      />
                    </td>
                    <td className="whitespace-nowrap px-3 py-2 text-gray-700">{group.category_id ?? 'chưa phân loại'}</td>
                    <td className="whitespace-nowrap px-3 py-2 text-right text-gray-700">{group.member_cluster_ids.length}</td>
                    <td className="whitespace-nowrap px-3 py-2 text-gray-500">{formatDateTime(group.created_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            {state.data.length + state.recaps.length === 0 && (
              <p className="px-4 py-12 text-center text-sm text-gray-400">
                Chưa có group nào. Vào trang chi tiết 1 cluster và bấm &quot;Đề xuất gộp sự kiện&quot; để tạo đề xuất đầu tiên.
              </p>
            )}
          </div>
        </section>
      )}
    </main>
  )
}
