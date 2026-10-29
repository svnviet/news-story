import { useCallback, useEffect, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { ApiError, approveClusterGroup, getClusterGroup, rejectClusterGroup } from '../api'
import type { ClusterGroup, ClusterGroupStatus, ClusterGroupType } from '../types'
import ActionButton from '../components/ActionButton'
import StatusBadge from '../components/StatusBadge'
import { formatScore } from '../format'

type LoadState =
  | { kind: 'loading' }
  | { kind: 'error'; message: string }
  | { kind: 'ready'; data: ClusterGroup }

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

export default function ClusterGroupDetail() {
  const { groupId = '' } = useParams()
  const [state, setState] = useState<LoadState>({ kind: 'loading' })
  const navigate = useNavigate()

  const load = useCallback(
    (silent = false) => {
      if (!silent) setState({ kind: 'loading' })
      return getClusterGroup(groupId)
        .then((data) => setState({ kind: 'ready', data }))
        .catch((err: unknown) => setState({ kind: 'error', message: err instanceof ApiError ? err.message : 'Không tải được group.' }))
    },
    [groupId],
  )

  useEffect(() => {
    load()
  }, [load])

  if (state.kind === 'loading') {
    return <main className="mx-auto max-w-5xl px-4 py-6"><p className="rounded-xl border border-gray-200 bg-white p-8 text-center text-sm text-gray-500">Đang tải…</p></main>
  }
  if (state.kind === 'error') {
    return (
      <main className="mx-auto max-w-5xl px-4 py-6">
        <Link to="/cluster-groups" className="text-sm text-gray-500 hover:text-red-600">← Quay lại danh sách group</Link>
        <p className="mt-4 rounded-xl border border-red-200 bg-red-50 p-8 text-center text-sm text-red-700">{state.message}</p>
      </main>
    )
  }

  const group = state.data
  const scoreByCluster = new Map(group.match_details.map((m) => [m.cluster_id, m]))

  return (
    <main className="mx-auto max-w-5xl px-4 py-6">
      <Link to="/cluster-groups" className="text-sm text-gray-500 hover:text-red-600">← Quay lại danh sách group</Link>

      <header className="mt-4 rounded-xl border border-gray-200 bg-white p-5 shadow-sm">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <div className="flex flex-wrap gap-2 text-xs">
              <StatusBadge label={group.status} tone={STATUS_TONE[group.status] ?? 'gray'} />
              <StatusBadge
                label={GROUP_TYPE_LABEL[group.group_type ?? 'same_event']}
                tone={group.group_type === 'topic_series' ? 'blue' : 'gray'}
              />
              <StatusBadge label={group.category_id ?? 'chưa phân loại'} tone="gray" />
            </div>
            <h1 className="mt-2 text-2xl font-bold text-gray-900">{group.canonical_title || group.group_id}</h1>
            <p className="mt-2 text-sm text-gray-500">
              {group.member_cluster_ids.length} cluster · Tạo lúc {formatDateTime(group.created_at)}
            </p>
          </div>
          {group.status === 'proposed' && (
            <div className="flex shrink-0 gap-2">
              <ActionButton
                label="Duyệt và gộp"
                pendingLabel="Đang gộp…"
                onRun={() => approveClusterGroup(group.group_id).then(() => load(true))}
              />
              <ActionButton
                label="Từ chối"
                pendingLabel="Đang xử lý…"
                variant="secondary"
                onRun={() => rejectClusterGroup(group.group_id).then(() => load(true))}
              />
            </div>
          )}
          {group.materialized_cluster_id && (
            <button
              type="button"
              onClick={() => navigate(`/clusters/${encodeURIComponent(group.materialized_cluster_id as string)}`)}
              className="shrink-0 rounded-lg bg-gray-900 px-4 py-2 text-sm font-semibold text-white hover:bg-black"
            >
              Xem cluster tổng hợp →
            </button>
          )}
        </div>
      </header>

      <section className="mt-4 rounded-xl border border-gray-200 bg-white p-5 shadow-sm">
        <h2 className="font-bold text-gray-900">Cluster thành viên ({group.members.length})</h2>
        <div className="mt-3 divide-y divide-gray-100">
          {group.members.map((member) => {
            const match = scoreByCluster.get(member.cluster_id)
            const isSeed = member.cluster_id === group.seed_cluster_id
            return (
              <div key={member.cluster_id} className="flex flex-col gap-2 py-3 md:flex-row md:items-center md:justify-between">
                <div>
                  {member.missing ? (
                    <span className="text-sm text-red-600">Cluster {member.cluster_id} không còn tồn tại</span>
                  ) : (
                    <Link to={`/clusters/${encodeURIComponent(member.cluster_id)}`} className="font-medium text-gray-900 hover:underline">
                      {member.canonical_title}
                    </Link>
                  )}
                  <p className="mt-1 text-xs text-gray-500">
                    {member.category_id ?? 'chưa phân loại'} · {member.article_count ?? '—'} bài · {member.status ?? '—'}
                  </p>
                </div>
                <div className="flex items-center gap-2 text-xs">
                  {isSeed ? (
                    <StatusBadge label="Seed" tone="gray" />
                  ) : match ? (
                    <>
                      <StatusBadge label={`score ${formatScore(match.score)}`} tone="blue" />
                      {match.reason_codes.map((code) => (
                        <StatusBadge key={code} label={code} tone="gray" />
                      ))}
                    </>
                  ) : null}
                </div>
              </div>
            )
          })}
          {group.members.length === 0 && <p className="py-6 text-sm text-gray-400">Chưa có cluster thành viên.</p>}
        </div>
      </section>
    </main>
  )
}
