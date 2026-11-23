import { useCallback, useEffect, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import {
  ApiError,
  assignRecapChapters,
  cancelRecapGroup,
  getRecapGroup,
  getRecapVideoUrl,
  refreshRecapGroupStatus,
  removeRecapClusters,
  reopenRecapGroup,
  sendRecapGroup,
  setRecapOrder,
} from '../api'
import type { RecapGroup } from '../types'
import ActionButton from '../components/ActionButton'
import StatusBadge from '../components/StatusBadge'

type LoadState = { kind: 'loading' } | { kind: 'error'; message: string } | { kind: 'ready'; data: RecapGroup }

const STATUS_TONE: Record<RecapGroup['status'], 'gray' | 'blue' | 'green' | 'red' | 'amber'> = {
  draft: 'gray',
  sent: 'blue',
  rendering: 'amber',
  completed: 'green',
  failed: 'red',
  cancelled: 'red',
  merged: 'gray',
}

// Titles reach us HTML-escaped, sometimes twice ("&amp;apos;"). Decode until stable.
function decodeEntities(text?: string | null): string {
  let current = text ?? ''
  for (let i = 0; i < 3; i += 1) {
    const box = document.createElement('textarea')
    box.innerHTML = current
    if (box.value === current) break
    current = box.value
  }
  return current
}

function RecapVideo({ groupId }: { groupId: string }) {
  const [url, setUrl] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let cancelled = false
    getRecapVideoUrl(groupId)
      .then((next) => {
        if (!cancelled) setUrl(next)
      })
      .catch((err: unknown) => {
        if (!cancelled) setError(err instanceof ApiError ? err.message : 'Không lấy được link video.')
      })
    return () => {
      cancelled = true
    }
  }, [groupId])

  if (error) return <p className="mt-4 rounded-xl border border-red-200 bg-red-50 p-4 text-sm text-red-700">{error}</p>
  if (!url) return null
  return (
    <section className="mt-4 rounded-xl border border-gray-200 bg-white p-5 shadow-sm">
      <h2 className="font-bold text-gray-900">Video recap</h2>
      <video className="mt-3 w-full rounded-lg bg-black" src={url} controls preload="metadata" />
      <a href={url + '&download=1'} className="mt-2 inline-block text-xs text-gray-500 hover:underline">Tải về</a>
    </section>
  )
}

function formatDateTime(value?: string | null): string {
  if (!value) return '—'
  return new Date(value).toLocaleString('vi-VN', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' })
}

function formatDuration(seconds: number): string {
  const m = Math.floor(seconds / 60)
  const s = Math.round(seconds % 60)
  return `${m}:${String(s).padStart(2, '0')}`
}

export default function RecapGroupDetail() {
  const { groupId = '' } = useParams()
  const [state, setState] = useState<LoadState>({ kind: 'loading' })

  const load = useCallback(
    (silent = false) => {
      if (!silent) setState({ kind: 'loading' })
      return getRecapGroup(groupId)
        .then((data) => setState({ kind: 'ready', data }))
        .catch((err: unknown) => setState({ kind: 'error', message: err instanceof ApiError ? err.message : 'Không tải được recap.' }))
    },
    [groupId],
  )

  useEffect(() => {
    load()
  }, [load])

  if (state.kind === 'loading') {
    return (
      <main className="mx-auto max-w-5xl px-4 py-6">
        <p className="rounded-xl border border-gray-200 bg-white p-8 text-center text-sm text-gray-500">Đang tải…</p>
      </main>
    )
  }
  if (state.kind === 'error') {
    return (
      <main className="mx-auto max-w-5xl px-4 py-6">
        <Link to="/cluster-groups" className="text-sm text-gray-500 hover:text-red-600">← Quay lại danh sách group</Link>
        <p className="mt-4 rounded-xl border border-red-200 bg-red-50 p-8 text-center text-sm text-red-700">{state.message}</p>
      </main>
    )
  }

  const group = { ...state.data, members: state.data.members ?? [] }
  const inFlight = group.status === 'sent' || group.status === 'rendering'
  const orderedIds = group.members.map((m) => m.cluster_id)
  function move(clusterId: string, delta: -1 | 1, chapterId?: string | null) {
    // Move within its chapter: swap with the neighbour that shares the chapter.
    const inChapter = group.members.filter((m) => m.chapter_id === chapterId).map((m) => m.cluster_id)
    const at = inChapter.indexOf(clusterId)
    const other = inChapter[at + delta]
    if (other === undefined) return Promise.resolve()
    const next = [...orderedIds]
    const a = next.indexOf(clusterId)
    const b = next.indexOf(other)
    ;[next[a], next[b]] = [next[b], next[a]]
    return setRecapOrder(group.group_id, next).then(() => load(true))
  }
  const total = group.members.reduce((sum, m) => sum + (m.duration_seconds ?? 0), 0)

  return (
    <main className="mx-auto max-w-5xl px-4 py-6">
      <Link to="/cluster-groups" className="text-sm text-gray-500 hover:text-red-600">← Quay lại danh sách group</Link>

      <header className="mt-4 rounded-xl border border-gray-200 bg-white p-5 shadow-sm">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <div className="flex flex-wrap gap-2 text-xs">
              <StatusBadge label={group.status} tone={STATUS_TONE[group.status] ?? 'gray'} />
              <StatusBadge label="Recap tuần" tone="amber" />
              {group.week && <StatusBadge label={group.week} tone="gray" />}
            </div>
            <h1 className="mt-2 text-2xl font-bold text-gray-900">{group.title || group.group_id}</h1>
            <p className="mt-2 text-sm text-gray-500">
              {group.members.length} cluster · khoảng {formatDuration(total)} (chưa tính thẻ chương) · Tạo lúc {formatDateTime(group.created_at)}
            </p>
            {group.vimo?.composition_id && (
              <p className="mt-1 text-xs text-gray-500">
                vimo-ai: {group.vimo.status ?? '—'} · composition {group.vimo.composition_id} · gửi lúc {formatDateTime(group.vimo.sent_at)}
              </p>
            )}
            {group.vimo?.failure && (
              <p className="mt-2 rounded-lg bg-red-50 p-2 text-xs text-red-700">
                {group.vimo.failure.code}: {group.vimo.failure.message}
              </p>
            )}
          </div>
          <div className="flex w-44 shrink-0 flex-col gap-2">
            {group.status === 'draft' && (
              <ActionButton
                label="Gửi sang vimo-ai"
                pendingLabel="Đang gửi…"
                onRun={() => sendRecapGroup(group.group_id).then(() => load(true))}
              />
            )}
            {inFlight && (
              <>
                <ActionButton
                  label="Cập nhật trạng thái"
                  pendingLabel="Đang kiểm tra…"
                  onRun={() => refreshRecapGroupStatus(group.group_id).then(() => load(true))}
                />
                <ActionButton
                  label="Hủy"
                  pendingLabel="Đang hủy…"
                  variant="secondary"
                  onRun={() => cancelRecapGroup(group.group_id).then(() => load(true))}
                />
              </>
            )}
            {(group.status === 'failed' || group.status === 'cancelled') && (
              <ActionButton
                label="Mở lại để sửa"
                pendingLabel="Đang mở…"
                variant="secondary"
                onRun={() => reopenRecapGroup(group.group_id).then(() => load(true))}
              />
            )}
          </div>
        </div>
      </header>

      {group.status === 'completed' && <RecapVideo groupId={group.group_id} />}

      {group.chapters.map((chapter) => {
        const members = group.members.filter((m) => m.chapter_id === chapter.chapter_id)
        if (members.length === 0) return null
        return (
          <section key={chapter.chapter_id} className="mt-4 rounded-xl border border-gray-200 bg-white p-5 shadow-sm">
            <h2 className="font-bold text-gray-900">{chapter.title} ({members.length})</h2>
            <div className="mt-3 divide-y divide-gray-100">
              {members.map((member) => (
                <div key={member.cluster_id} className="flex flex-col gap-2 py-3 md:flex-row md:items-center md:justify-between">
                  <div>
                    {member.missing ? (
                      <span className="text-sm text-red-600">Cluster {member.cluster_id} không còn tồn tại</span>
                    ) : (
                      <Link to={`/clusters/${encodeURIComponent(member.cluster_id)}`} className="font-medium text-gray-900 hover:underline">
                        {decodeEntities(member.canonical_title)}
                      </Link>
                    )}
                    <p className="mt-1 text-xs text-gray-500">
                      {member.duration_seconds ? formatDuration(member.duration_seconds) : '—'}
                      {member.youtube_url && (
                        <>
                          {' · '}
                          <a href={member.youtube_url} target="_blank" rel="noreferrer" className="hover:underline">YouTube</a>
                        </>
                      )}
                    </p>
                  </div>
                  <div className="flex items-center gap-2 text-xs">
                    {member.source_changed && <StatusBadge label="nguồn đã đổi" tone="amber" />}
                    {group.status === 'draft' && (
                      <>
                        <select
                          aria-label="Chuyển chương"
                          className="rounded-lg border border-gray-300 px-2 py-1 text-xs"
                          value={member.chapter_id ?? ''}
                          onChange={(e) =>
                            assignRecapChapters(group.group_id, group.chapters, { [member.cluster_id]: e.target.value }).then(() => load(true))
                          }
                        >
                          {group.chapters.map((c) => (
                            <option key={c.chapter_id} value={c.chapter_id}>{c.title}</option>
                          ))}
                        </select>
                        <button
                          type="button"
                          aria-label="Lên"
                          disabled={members[0] === member}
                          className="rounded border border-gray-300 px-2 py-1 disabled:opacity-30"
                          onClick={() => move(member.cluster_id, -1, member.chapter_id)}
                        >
                          ↑
                        </button>
                        <button
                          type="button"
                          aria-label="Xuống"
                          disabled={members[members.length - 1] === member}
                          className="rounded border border-gray-300 px-2 py-1 disabled:opacity-30"
                          onClick={() => move(member.cluster_id, 1, member.chapter_id)}
                        >
                          ↓
                        </button>
                      </>
                    )}
                    {group.status === 'draft' && (
                      <div className="w-20">
                        <ActionButton
                          label="Gỡ"
                          pendingLabel="…"
                          variant="secondary"
                          onRun={() => removeRecapClusters(group.group_id, [member.cluster_id]).then(() => load(true))}
                        />
                      </div>
                    )}
                  </div>
                </div>
              ))}
            </div>
          </section>
        )
      })}
    </main>
  )
}
