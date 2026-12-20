import { useEffect, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { ApiError, listFootballClusters, listFootballStories, listFootballTeams, listFootballVideos } from '../api'
import type { FootballClustersResponse, FootballHandoff, FootballStoriesResponse, FootballTeam, FootballUploadStatus, FootballVideoRow, FootballVideosResponse } from '../types'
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

const ROLES: { id: string; label: string }[] = [
  { id: '', label: 'Mọi vai trò' },
  { id: 'participant', label: 'Đội thi đấu' },
  { id: 'club', label: 'CLB' },
  { id: 'origin', label: 'CLB cũ' },
  { id: 'destination', label: 'CLB mới' },
]

const ROLE_LABEL: Record<string, string> = Object.fromEntries(ROLES.filter((r) => r.id).map((r) => [r.id, r.label]))

// Teams of the latest cluster version, loaded once for the team dropdown.
function useTeams(): FootballTeam[] {
  const [teams, setTeams] = useState<FootballTeam[]>([])
  useEffect(() => {
    let cancelled = false
    listFootballTeams()
      .then((data) => { if (!cancelled) setTeams(data.teams) })
      .catch(() => { /* the dropdown just stays empty; the list still works */ })
    return () => { cancelled = true }
  }, [])
  return teams
}

function TeamSelect({ teams, value, onChange }: { teams: FootballTeam[]; value: string; onChange: (id: string) => void }) {
  return (
    <select
      aria-label="Đội bóng"
      className="rounded border border-gray-300 px-2 py-1 text-xs text-gray-700"
      value={value}
      onChange={(e) => onChange(e.target.value)}
    >
      <option value="">Tất cả đội</option>
      {value && !teams.some((t) => t.team_id === value) && <option value={value}>{value.replace('team:', '')}</option>}
      {teams.map((team) => (
        <option key={team.team_id} value={team.team_id}>{team.name} ({team.cluster_count})</option>
      ))}
    </select>
  )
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
function ClustersView() {
  const [searchParams, setSearchParams] = useSearchParams()
  const page = Number(searchParams.get('page') ?? '1')
  const eventType = searchParams.get('event_type') ?? ''
  const order = searchParams.get('order') ?? 'recent'
  const teamId = searchParams.get('team_id') ?? ''
  const role = searchParams.get('role') ?? ''
  const teams = useTeams()
  const [state, setState] = useState<LoadState>({ kind: 'loading' })

  useEffect(() => {
    let cancelled = false
    setState({ kind: 'loading' })
    listFootballClusters(page, eventType || undefined, order, teamId || undefined, role || undefined)
      .then((data) => {
        if (!cancelled) setState({ kind: 'ready', data })
      })
      .catch((err: unknown) => {
        if (!cancelled) setState({ kind: 'error', message: err instanceof ApiError ? err.message : 'Không tải được cluster bóng đá.' })
      })
    return () => {
      cancelled = true
    }
  }, [page, eventType, order, teamId, role])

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
    <>
      <p className="mb-3 text-sm text-gray-500">
        Dữ liệu mới nhất, chưa phải bản đã release để đăng.
        {state.kind === 'ready' && state.data.cluster_version ? ` Phiên bản cụm: ${state.data.cluster_version}.` : ''}
      </p>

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
        <TeamSelect teams={teams} value={teamId} onChange={(id) => update({ team_id: id, role: '' })} />
        {teamId && ROLES.map((item) => (
          <button
            key={item.id || 'any'}
            type="button"
            className={`rounded-full border px-3 py-1 text-xs ${role === item.id ? 'border-red-600 bg-red-600 text-white' : 'border-gray-300 text-gray-600 hover:bg-gray-50'}`}
            onClick={() => update({ role: item.id })}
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
                  {teamId && <th scope="col" className="px-3 py-2 text-left font-semibold text-gray-500">Vai trò</th>}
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
                      <Link to={`/football/clusters/${cluster.cluster_id}`} className="hover:text-red-600 hover:underline">
                        {cluster.title || (cluster.teams.length > 0 ? cluster.teams.join(' vs ') : Object.values(cluster.key).join(' · ')) || cluster.cluster_id}
                      </Link>
                    </td>
                    <td className="whitespace-nowrap px-3 py-2 text-gray-500">{cluster.event_date ?? '—'}</td>
                    <td className="whitespace-nowrap px-3 py-2">{handoffBadge(cluster.handoff)}</td>
                    {teamId && <td className="whitespace-nowrap px-3 py-2 text-gray-600">{(cluster.roles ?? []).map((r) => ROLE_LABEL[r] ?? r).join(', ') || '—'}</td>}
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
    </>
  )
}

const VALIDITY: { id: string; label: string }[] = [
  { id: '', label: 'Tất cả' },
  { id: 'valid', label: 'Còn hiệu lực' },
  { id: 'expired', label: 'Hết hạn' },
]

type StoriesState =
  | { kind: 'loading' }
  | { kind: 'error'; message: string }
  | { kind: 'ready'; data: FootballStoriesResponse }

// Released stories (/stories): the only ones that may be published, and only
// while validity is "valid".
function StoriesView() {
  const [searchParams, setSearchParams] = useSearchParams()
  const page = Number(searchParams.get('page') ?? '1')
  const validity = searchParams.get('validity') ?? ''
  const teamId = searchParams.get('team_id') ?? ''
  const teams = useTeams()
  const [state, setState] = useState<StoriesState>({ kind: 'loading' })

  useEffect(() => {
    let cancelled = false
    setState({ kind: 'loading' })
    listFootballStories(page, validity || undefined, teamId || undefined)
      .then((data) => {
        if (!cancelled) setState({ kind: 'ready', data })
      })
      .catch((err: unknown) => {
        if (!cancelled) setState({ kind: 'error', message: err instanceof ApiError ? err.message : 'Không tải được story bóng đá.' })
      })
    return () => {
      cancelled = true
    }
  }, [page, validity, teamId])

  function change(changes: Record<string, string>) {
    const next = new URLSearchParams(searchParams)
    for (const [key, value] of Object.entries(changes)) {
      if (value) next.set(key, value)
      else next.delete(key)
    }
    setSearchParams(next)
  }

  return (
    <>
      <p className="mb-3 text-sm text-gray-500">
        Story đã release từ dịch vụ bóng đá. Chỉ đăng story còn hiệu lực và luôn hiển thị cảnh báo.
      </p>
      <div className="mb-3 flex flex-wrap items-center gap-2">
        {VALIDITY.map((item) => (
          <button
            key={item.id || 'all'}
            type="button"
            className={`rounded-full border px-3 py-1 text-xs ${validity === item.id ? 'border-gray-900 bg-gray-900 text-white' : 'border-gray-300 text-gray-600 hover:bg-gray-50'}`}
            onClick={() => change({ validity: item.id, page: '' })}
          >
            {item.label}
          </button>
        ))}
        <TeamSelect teams={teams} value={teamId} onChange={(id) => change({ team_id: id, page: '' })} />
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
                  <th scope="col" className="px-3 py-2 text-left font-semibold text-gray-500">Tóm tắt</th>
                  <th scope="col" className="px-3 py-2 text-left font-semibold text-gray-500">Đánh giá</th>
                  <th scope="col" className="px-3 py-2 text-left font-semibold text-gray-500">Hiệu lực</th>
                  <th scope="col" className="px-3 py-2 text-left font-semibold text-gray-500">Hết hạn lúc</th>
                  <th scope="col" className="px-3 py-2 text-left font-semibold text-gray-500">Cảnh báo</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-100">
                {state.data.stories.map((story) => (
                  <tr key={story.cluster_id} className="align-top">
                    <td className="whitespace-nowrap px-3 py-2 text-gray-700">
                      {EVENT_TYPES.find((item) => item.id === story.event_type)?.label ?? story.event_type}
                    </td>
                    <td className="max-w-md px-3 py-2 font-medium text-gray-900">
                      <Link to={`/football/stories/${story.cluster_id}`} className="hover:text-red-600 hover:underline">{story.summary || story.cluster_id}</Link>
                    </td>
                    <td className="whitespace-nowrap px-3 py-2">{handoffBadge(story.handoff)}</td>
                    <td className="whitespace-nowrap px-3 py-2">
                      <StatusBadge label={story.validity === 'valid' ? 'Còn hiệu lực' : story.validity === 'expired' ? 'Hết hạn' : 'Chưa rõ'} tone={story.validity === 'valid' ? 'green' : story.validity === 'expired' ? 'red' : 'gray'} />
                    </td>
                    <td className="whitespace-nowrap px-3 py-2 text-gray-500">{formatDateTime(story.valid_until)}</td>
                    <td className="max-w-sm px-3 py-2 text-xs text-gray-600">
                      {story.caveats.length === 0 ? '—' : story.caveats.map((c) => <div key={c}>{c}</div>)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            {state.data.stories.length === 0 && <p className="px-4 py-12 text-center text-sm text-gray-400">Chưa có story nào.</p>}
          </div>
          {state.data.total_pages > 1 && (
            <div className="flex items-center justify-between border-t border-gray-100 px-4 py-3 text-sm text-gray-600">
              <span>{state.data.total} story · trang {state.data.page}/{state.data.total_pages}</span>
              <div className="flex gap-2">
                <button type="button" disabled={state.data.page <= 1} className="rounded border border-gray-300 px-3 py-1 disabled:opacity-40" onClick={() => change({ page: String(state.data.page - 1) })}>Trước</button>
                <button type="button" disabled={state.data.page >= state.data.total_pages} className="rounded border border-gray-300 px-3 py-1 disabled:opacity-40" onClick={() => change({ page: String(state.data.page + 1) })}>Sau</button>
              </div>
            </div>
          )}
        </section>
      )}
    </>
  )
}


const UPLOAD_STATUS: Record<FootballUploadStatus, { label: string; tone: 'green' | 'amber' | 'red' | 'gray' }> = {
  uploaded: { label: 'Đã upload', tone: 'green' },
  uploading: { label: 'Đang upload', tone: 'amber' },
  failed: { label: 'Upload lỗi', tone: 'red' },
  due: { label: 'Đến hạn, chờ đăng', tone: 'amber' },
  scheduled: { label: 'Dự kiến', tone: 'gray' },
  expired: { label: 'Quá hạn, không đăng', tone: 'red' },
}

const UPLOAD_FILTERS: { id: string; label: string }[] = [
  { id: '', label: 'Tất cả' },
  ...(Object.entries(UPLOAD_STATUS) as [FootballUploadStatus, { label: string }][]).map(([id, v]) => ({ id, label: v.label })),
]

function formatFullDateTime(value?: string | null): string {
  if (!value) return '—'
  const date = new Date(/(Z|[+-]\d\d:?\d\d)$/.test(value) ? value : `${value}Z`)
  return date.toLocaleString('vi-VN', { day: '2-digit', month: '2-digit', year: 'numeric', hour: '2-digit', minute: '2-digit' })
}

// Minutes between the scheduled time and the real upload (uploaded videos
// only): + is late, - is early.
function uploadDelay(video: FootballVideoRow) {
  if (video.upload_status !== 'uploaded' || !video.publish_at || !video.expected_upload_at) return <span className="text-gray-400">—</span>
  const at = (value: string) => new Date(/(Z|[+-]\d\d:?\d\d)$/.test(value) ? value : `${value}Z`).getTime()
  const minutes = Math.round((at(video.expected_upload_at) - at(video.publish_at)) / 60000)
  const abs = Math.abs(minutes)
  const text = abs >= 60 ? `${Math.floor(abs / 60)}h${String(abs % 60).padStart(2, '0')}` : `${abs} phút`
  if (abs < 2) return <span className="text-green-700">đúng hẹn</span>
  return minutes > 0
    ? <span className="text-amber-700">trễ {text}</span>
    : <span className="text-red-600">sớm {text}</span>
}

type VideosState =
  | { kind: 'loading' }
  | { kind: 'error'; message: string }
  | { kind: 'ready'; data: FootballVideosResponse }

// Every finished video with its YouTube state and the time it goes out
// (or went out): uploaded, uploading, failed, due, scheduled, expired.
function VideosView() {
  const [searchParams, setSearchParams] = useSearchParams()
  const page = Number(searchParams.get('page') ?? '1')
  const status = searchParams.get('status') ?? ''
  const [state, setState] = useState<VideosState>({ kind: 'loading' })

  useEffect(() => {
    let cancelled = false
    setState({ kind: 'loading' })
    listFootballVideos(page, status || undefined)
      .then((data) => {
        if (!cancelled) setState({ kind: 'ready', data })
      })
      .catch((err: unknown) => {
        if (!cancelled) setState({ kind: 'error', message: err instanceof ApiError ? err.message : 'Không tải được video bóng đá.' })
      })
    return () => {
      cancelled = true
    }
  }, [page, status])

  function change(changes: Record<string, string>) {
    const next = new URLSearchParams(searchParams)
    next.set('view', 'videos')
    for (const [key, value] of Object.entries(changes)) {
      if (value) next.set(key, value)
      else next.delete(key)
    }
    setSearchParams(next)
  }

  return (
    <>
      <p className="mb-3 text-sm text-gray-500">
        Video bóng đá đã dựng xong và thời điểm upload lên YouTube.
        {state.kind === 'ready' && state.data.channel_id ? ` Kênh: ${state.data.channel_id}.` : ''}
        {state.kind === 'ready' && state.data.next_upload_at ? ` Video tiếp theo đến giờ: ${formatFullDateTime(state.data.next_upload_at)}.` : ''}
      </p>
      {state.kind === 'ready' && !state.data.upload_enabled && (
        <p className="mb-3 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-800">
          Chưa có lịch auto-publish "football" nào đang bật, nên chưa video nào được tự upload dù đã đến giờ.
        </p>
      )}
      <div className="mb-3 flex flex-wrap items-center gap-2">
        {UPLOAD_FILTERS.map((item) => {
          const count = state.kind === 'ready' && item.id ? state.data.counts[item.id as FootballUploadStatus] : undefined
          return (
            <button
              key={item.id || 'all'}
              type="button"
              className={`rounded-full border px-3 py-1 text-xs ${status === item.id ? 'border-gray-900 bg-gray-900 text-white' : 'border-gray-300 text-gray-600 hover:bg-gray-50'}`}
              onClick={() => change({ status: item.id, page: '' })}
            >
              {item.label}{count ? ` (${count})` : ''}
            </button>
          )
        })}
      </div>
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
                  <th scope="col" className="px-3 py-2 text-left font-semibold text-gray-500">Video</th>
                  <th scope="col" className="px-3 py-2 text-left font-semibold text-gray-500">Loại</th>
                  <th scope="col" className="px-3 py-2 text-left font-semibold text-gray-500">Giờ đá</th>
                  <th scope="col" className="px-3 py-2 text-left font-semibold text-gray-500">Trạng thái</th>
                  <th scope="col" className="px-3 py-2 text-left font-semibold text-gray-500">Hẹn đăng</th>
                  <th scope="col" className="px-3 py-2 text-left font-semibold text-gray-500">Upload lúc</th>
                  <th scope="col" className="px-3 py-2 text-left font-semibold text-gray-500">Lệch so với hẹn</th>
                  <th scope="col" className="px-3 py-2 text-left font-semibold text-gray-500">Hạn đăng</th>
                  <th scope="col" className="px-3 py-2 text-left font-semibold text-gray-500">Dựng xong</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-100">
                {state.data.videos.map((video) => {
                  const info = UPLOAD_STATUS[video.upload_status]
                  return (
                    <tr key={video.video_project_id} className="align-top">
                      <td className="max-w-md px-3 py-2 font-medium text-gray-900">
                        {video.cluster_id ? (
                          <Link to={`/football/clusters/${video.cluster_id}`} className="hover:text-red-600 hover:underline">{video.title || video.match || video.video_project_id}</Link>
                        ) : (video.title || video.video_project_id)}
                        {video.match && video.title !== video.match && <div className="text-xs font-normal text-gray-500">{video.match}</div>}
                      </td>
                      <td className="whitespace-nowrap px-3 py-2 text-gray-600">{video.content_type ?? '—'}</td>
                      <td className="whitespace-nowrap px-3 py-2 text-gray-600">{formatFullDateTime(video.kickoff_utc)}</td>
                      <td className="px-3 py-2">
                        <StatusBadge label={info.label} tone={info.tone} />
                        {video.youtube_url && (
                          <a href={video.youtube_url} target="_blank" rel="noreferrer" className="ml-2 text-xs text-red-600 hover:underline">YouTube</a>
                        )}
                        {video.last_error && <div className="mt-1 max-w-xs truncate text-xs text-red-600" title={video.last_error}>{video.last_error}</div>}
                      </td>
                      <td className="whitespace-nowrap px-3 py-2 text-gray-600">{formatFullDateTime(video.publish_at)}</td>
                      <td className="whitespace-nowrap px-3 py-2 text-gray-700">
                        {video.upload_status === 'expired' ? '—' : formatFullDateTime(video.expected_upload_at)}
                        {video.upload_status === 'scheduled' && <span className="ml-1 text-xs text-gray-400">(dự kiến)</span>}
                      </td>
                      <td className="whitespace-nowrap px-3 py-2">{uploadDelay(video)}</td>
                      <td className="whitespace-nowrap px-3 py-2 text-gray-500">{formatFullDateTime(video.publish_expires_at)}</td>
                      <td className="whitespace-nowrap px-3 py-2 text-gray-500">{formatFullDateTime(video.completed_at)}</td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
            {state.data.videos.length === 0 && <p className="px-4 py-12 text-center text-sm text-gray-400">Chưa có video nào.</p>}
          </div>
          {state.data.total_pages > 1 && (
            <div className="flex items-center justify-between border-t border-gray-100 px-4 py-3 text-sm text-gray-600">
              <span>{state.data.total} video · trang {state.data.page}/{state.data.total_pages}</span>
              <div className="flex gap-2">
                <button type="button" disabled={state.data.page <= 1} className="rounded border border-gray-300 px-3 py-1 disabled:opacity-40" onClick={() => change({ page: String(state.data.page - 1) })}>Trước</button>
                <button type="button" disabled={state.data.page >= state.data.total_pages} className="rounded border border-gray-300 px-3 py-1 disabled:opacity-40" onClick={() => change({ page: String(state.data.page + 1) })}>Sau</button>
              </div>
            </div>
          )}
        </section>
      )}
    </>
  )
}

// Football page from news-nlp-sports via story-api: tabs for every cluster,
// every released story and every finished video.
export default function FootballClusters() {
  const [searchParams, setSearchParams] = useSearchParams()
  const requested = searchParams.get('view')
  const view = requested === 'stories' || requested === 'videos' ? requested : 'clusters'
  return (
    <main className="mx-auto max-w-[1600px] px-4 py-6">
      <div className="mb-4">
        <Link to="/" className="text-sm text-gray-500 hover:text-red-600">← Quay lại dashboard</Link>
        <div className="mt-2 flex items-baseline gap-4">
          <h1 className="text-2xl font-bold text-gray-900">Bóng đá</h1>
          <Link to="/football/guide" className="text-sm text-red-600 hover:underline">Giải thích các trạng thái</Link>
        </div>
      </div>
      <div className="mb-4 flex gap-2 border-b border-gray-200">
        {([['clusters', 'Cluster'], ['stories', 'Story'], ['videos', 'Video']] as const).map(([id, label]) => (
          <button
            key={id}
            type="button"
            className={`-mb-px border-b-2 px-4 py-2 text-sm font-medium ${view === id ? 'border-red-600 text-gray-900' : 'border-transparent text-gray-500 hover:text-gray-800'}`}
            onClick={() => setSearchParams(id === 'clusters' ? {} : { view: id })}
          >
            {label}
          </button>
        ))}
      </div>
      {view === 'stories' ? <StoriesView key="stories" /> : view === 'videos' ? <VideosView key="videos" /> : <ClustersView key="clusters" />}
    </main>
  )
}
