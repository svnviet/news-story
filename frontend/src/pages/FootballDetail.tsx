import { useEffect, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { ApiError, getFootballCluster, getFootballStory, getFootballVideoFileUrl, listFootballClusterVideos } from '../api'
import StatusBadge from '../components/StatusBadge'
import { CONFIDENCE, CONTENT_STATUS, EVENT_TYPES, FACT_STATUS, HANDOFF, MEMBER_STAGE, VALIDITY, lookup } from '../footballGlossary'
import type { GlossaryEntry } from '../footballGlossary'

/* eslint-disable @typescript-eslint/no-explicit-any */
type Data = Record<string, any>

function fmt(value?: string | null): string {
  if (!value) return '—'
  return new Date(value.endsWith('Z') ? value : `${value}Z`).toLocaleString('vi-VN', {
    day: '2-digit', month: '2-digit', year: 'numeric', hour: '2-digit', minute: '2-digit',
  })
}

function Badge({ list, value, fallback }: { list: GlossaryEntry[]; value?: string | null; fallback?: string }) {
  const entry = lookup(list, value)
  return <StatusBadge label={entry?.label ?? fallback ?? (value || '—')} tone={entry?.tone ?? 'gray'} />
}

function Card({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="mb-6 overflow-hidden rounded-xl border border-gray-200 bg-white shadow-sm">
      <h2 className="border-b border-gray-100 px-4 py-3 font-semibold text-gray-900">{title}</h2>
      <div className="p-4 text-sm text-gray-700">{children}</div>
    </section>
  )
}

function Caveats({ items }: { items?: string[] }) {
  if (!items || items.length === 0) return <p className="text-gray-400">Không có cảnh báo.</p>
  return <ul className="list-disc space-y-1 pl-5 text-amber-800">{items.map((c) => <li key={c}>{c}</li>)}</ul>
}

function Json({ value }: { value: unknown }) {
  return <pre className="max-h-64 overflow-auto rounded bg-gray-50 p-2 text-xs text-gray-600">{JSON.stringify(value, null, 2)}</pre>
}

function Members({ members }: { members: any[] }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[700px] border-collapse text-sm">
        <thead className="border-b border-gray-100 bg-gray-50 text-left text-gray-500">
          <tr>
            <th className="px-3 py-2 font-semibold">Bài viết</th>
            <th className="px-3 py-2 font-semibold">Nguồn</th>
            <th className="px-3 py-2 font-semibold">Đăng lúc</th>
            <th className="px-3 py-2 font-semibold">Thể loại</th>
            <th className="px-3 py-2 font-semibold">Giai đoạn</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-gray-100">
          {members.map((m) => (
            <tr key={m.item_id}>
              <td className="max-w-md px-3 py-2">
                <a href={m.url} target="_blank" rel="noreferrer" className="font-medium text-gray-900 hover:text-red-600 hover:underline">{m.title}</a>
              </td>
              <td className="whitespace-nowrap px-3 py-2 text-gray-600">{m.source_id}</td>
              <td className="whitespace-nowrap px-3 py-2 text-gray-500">{fmt(m.published_at)}</td>
              <td className="whitespace-nowrap px-3 py-2 text-gray-600">{m.article_category ?? '—'}</td>
              <td className="whitespace-nowrap px-3 py-2"><Badge list={MEMBER_STAGE} value={m.article_stage} /></td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

function Facts({ factsheet }: { factsheet: Data }) {
  const facts: any[] = factsheet.facts ?? []
  return (
    <>
      <div className="overflow-x-auto">
        <table className="w-full min-w-[600px] border-collapse text-sm">
          <thead className="border-b border-gray-100 bg-gray-50 text-left text-gray-500">
            <tr>
              <th className="px-3 py-2 font-semibold">Loại fact</th>
              <th className="px-3 py-2 font-semibold">Giá trị</th>
              <th className="px-3 py-2 font-semibold">Trạng thái</th>
              <th className="px-3 py-2 font-semibold">Độ tin cậy</th>
              <th className="px-3 py-2 font-semibold">Nguồn</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-gray-100">
            {facts.map((f) => (
              <tr key={f.fact_id}>
                <td className="whitespace-nowrap px-3 py-2 text-gray-600">{f.fact_type}</td>
                <td className="px-3 py-2 font-medium text-gray-900">{typeof f.value === 'object' ? JSON.stringify(f.value) : String(f.value ?? '—')}</td>
                <td className="whitespace-nowrap px-3 py-2"><Badge list={FACT_STATUS} value={f.status} /></td>
                <td className="whitespace-nowrap px-3 py-2"><Badge list={CONFIDENCE} value={f.confidence_level} /></td>
                <td className="px-3 py-2 text-xs text-gray-500">{(f.source_ids ?? []).join(', ') || '—'}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {facts.length === 0 && <p className="py-4 text-center text-gray-400">Chưa có fact nào.</p>}
      </div>
      {(factsheet.unresolved_facts?.length ?? 0) > 0 && (
        <div className="mt-4"><h3 className="mb-1 font-medium text-gray-900">Fact chưa giải quyết</h3><Json value={factsheet.unresolved_facts} /></div>
      )}
      {(factsheet.rejected_claims?.length ?? 0) > 0 && (
        <div className="mt-4"><h3 className="mb-1 font-medium text-gray-900">Claim bị loại</h3><Json value={factsheet.rejected_claims} /></div>
      )}
      {(factsheet.missing_information?.length ?? 0) > 0 && (
        <div className="mt-4"><h3 className="mb-1 font-medium text-gray-900">Thông tin còn thiếu</h3><Json value={factsheet.missing_information} /></div>
      )}
    </>
  )
}

function Header({ title, handoff, validity, eventType, back }: { title: string; handoff?: string | null; validity?: string | null; eventType?: string; back: string }) {
  return (
    <div className="mb-6">
      <Link to={back} className="text-sm text-gray-500 hover:text-red-600">← Quay lại danh sách</Link>
      <h1 className="mt-2 text-2xl font-bold text-gray-900">{title}</h1>
      <div className="mt-2 flex flex-wrap items-center gap-2">
        <span className="text-sm text-gray-500">{lookup(EVENT_TYPES, eventType)?.label ?? eventType}</span>
        <Badge list={HANDOFF} value={handoff} />
        {validity !== undefined && <Badge list={VALIDITY} value={validity} />}
        <Link to="/football/guide" className="text-xs text-red-600 hover:underline">Các trạng thái nghĩa là gì?</Link>
      </div>
    </div>
  )
}

const PUBLICATION: Record<string, { label: string; tone: 'gray' | 'amber' | 'green' | 'red' }> = {
  reserved: { label: 'Chuẩn bị đăng', tone: 'amber' },
  uploading: { label: 'Đang đăng YouTube', tone: 'amber' },
  published: { label: 'Đã đăng YouTube', tone: 'green' },
  failed: { label: 'Đăng lỗi', tone: 'red' },
}

// The finished video of one content item: player plus where it stands on YouTube.
function ItemVideo({ video }: { video?: Data }) {
  if (!video) return <span className="text-gray-400">Chưa có video</span>
  const pub = video.publication
  const state = pub ? PUBLICATION[pub.status] : undefined
  return (
    <div className="w-56 space-y-1">
      <video className="w-full rounded-lg border border-gray-200 bg-black" controls preload="none" src={getFootballVideoFileUrl(video.file_path)} />
      <div className="flex flex-wrap items-center gap-2 text-xs text-gray-500">
        <span>Xong {fmt(video.completed_at)}</span>
        {state ? <StatusBadge label={state.label} tone={state.tone} /> : <span>Chưa đăng</span>}
        {!pub?.youtube_url && video.schedule?.publish_at && <span>Hẹn đăng {fmt(video.schedule.publish_at)}</span>}
        {pub?.youtube_url && <a href={pub.youtube_url} target="_blank" rel="noreferrer" className="text-red-600 hover:underline">Mở trên YouTube</a>}
      </div>
      {pub?.status === 'failed' && pub.last_error && <p className="break-words text-xs text-red-700">{String(pub.last_error).slice(0, 200)}</p>}
    </div>
  )
}

// Videos planned/produced for the cluster (news-nlp-sports /content), in match
// order. Loaded on its own so a failure here never hides the cluster.
function ClusterVideos({ clusterId }: { clusterId: string }) {
  const [state, setState] = useState<{ kind: 'loading' } | { kind: 'error'; message: string } | { kind: 'ready'; total: number; items: Data[] }>({ kind: 'loading' })
  useEffect(() => {
    let cancelled = false
    setState({ kind: 'loading' })
    listFootballClusterVideos(clusterId)
      .then((data) => { if (!cancelled) setState({ kind: 'ready', total: data.total, items: data.items }) })
      .catch((err: unknown) => { if (!cancelled) setState({ kind: 'error', message: err instanceof ApiError ? err.message : 'Không tải được danh sách video.' }) })
    return () => { cancelled = true }
  }, [clusterId])

  const title = state.kind === 'ready' ? `Video liên quan (${state.total})` : 'Video liên quan'
  return (
    <Card title={title}>
      {state.kind === 'loading' && <p className="text-gray-500">Đang tải…</p>}
      {state.kind === 'error' && <p className="text-red-700">{state.message}</p>}
      {state.kind === 'ready' && state.items.length === 0 && <p className="text-gray-400">Cluster này chưa có video nào.</p>}
      {state.kind === 'ready' && state.items.length > 0 && (
        <div className="overflow-x-auto">
          <table className="w-full min-w-[900px] border-collapse text-sm">
            <thead className="border-b border-gray-100 bg-gray-50 text-left text-gray-500">
              <tr>
                <th className="px-3 py-2 font-semibold">#</th>
                <th className="px-3 py-2 font-semibold">Video</th>
                <th className="px-3 py-2 font-semibold">Định dạng</th>
                <th className="px-3 py-2 font-semibold">Giai đoạn</th>
                <th className="px-3 py-2 font-semibold">Thứ tự</th>
                <th className="px-3 py-2 font-semibold">Thời lượng</th>
                <th className="px-3 py-2 font-semibold">Trạng thái</th>
                <th className="px-3 py-2 font-semibold">Video đã làm</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-gray-100">
              {state.items.map((item, index) => (
                <tr key={item.id ?? index}>
                  <td className="px-3 py-2 text-gray-500">{item.position ?? index + 1}</td>
                  <td className="px-3 py-2">
                    <div className="font-medium text-gray-900">{item.title || item.code || item.content_type || '—'}</div>
                    {item.id && <div className="font-mono text-xs text-gray-400">{item.id}</div>}
                  </td>
                  <td className="whitespace-nowrap px-3 py-2 text-gray-600">{item.format ?? '—'}</td>
                  <td className="whitespace-nowrap px-3 py-2"><Badge list={MEMBER_STAGE} value={item.stage} /></td>
                  <td className="whitespace-nowrap px-3 py-2 text-gray-600">{item.sequence ?? '—'}</td>
                  <td className="whitespace-nowrap px-3 py-2 text-gray-600">
                    {item.min_seconds != null || item.max_seconds != null ? `${item.min_seconds ?? '?'}–${item.max_seconds ?? '?'} giây` : '—'}
                  </td>
                  <td className="whitespace-nowrap px-3 py-2"><Badge list={CONTENT_STATUS} value={item.status} /></td>
                  <td className="px-3 py-2"><ItemVideo video={item.video} /></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Card>
  )
}

function ClusterView({ data }: { data: Data }) {
  const cluster = data.cluster ?? {}
  const plan = data.story_plan
  const key = cluster.key ?? {}
  return (
    <>
      <Header title={cluster.title || cluster.cluster_id} handoff={cluster.handoff} eventType={cluster.event_type} back="/football" />
      <Card title="Thông tin cluster">
        <dl className="grid grid-cols-[10rem_1fr] gap-y-1">
          <dt className="text-gray-500">Mã cluster</dt><dd className="font-mono text-xs">{cluster.cluster_id}</dd>
          <dt className="text-gray-500">Khóa sự kiện</dt><dd>{Object.entries(key).map(([k, v]) => `${k}: ${String(v).replace(/team:/g, '')}`).join(' · ') || '—'}</dd>
          <dt className="text-gray-500">Số bài</dt><dd>{cluster.member_count}</dd>
          <dt className="text-gray-500">Bài đầu tiên</dt><dd>{fmt(cluster.first_published_at)}</dd>
          <dt className="text-gray-500">Bài mới nhất</dt><dd>{fmt(cluster.last_published_at)}</dd>
          <dt className="text-gray-500">Phiên bản cụm</dt><dd className="font-mono text-xs">{data.cluster_version}</dd>
        </dl>
        {plan && (
          <p className="mt-3">
            <Link to={`/football/stories/${cluster.cluster_id}`} className="text-red-600 hover:underline">Xem story của cluster này →</Link>
          </p>
        )}
      </Card>
      {(data.conflicts?.length ?? 0) > 0 && <Card title="Mâu thuẫn giữa các nguồn"><Json value={data.conflicts} /></Card>}
      {plan && (
        <Card title="Cảnh báo của story"><Caveats items={plan.caveats} /></Card>
      )}
      <ClusterVideos clusterId={cluster.cluster_id} />
      <Card title={`Bài trong cluster (${(data.members ?? []).length})`}><Members members={data.members ?? []} /></Card>
    </>
  )
}

function StoryView({ data }: { data: Data }) {
  const story = data.story ?? {}
  const evaluation = data.evaluation?.story_evaluation ?? {}
  const dims = evaluation.dimensions ?? {}
  const title = story.title_candidates?.[0] ?? story.central_story?.summary ?? story.cluster_id
  return (
    <>
      <Header title={title} handoff={story.handoff} validity={story.validity} eventType={story.central_story?.event_type} back="/football?view=stories" />
      <Card title="Thông tin story">
        <dl className="grid grid-cols-[10rem_1fr] gap-y-1">
          <dt className="text-gray-500">Mã cluster</dt><dd className="font-mono text-xs">{story.cluster_id}</dd>
          <dt className="text-gray-500">Tóm tắt</dt><dd>{story.central_story?.summary ?? '—'}</dd>
          <dt className="text-gray-500">Góc tiếp cận</dt><dd>{story.editorial_angle?.description ?? '—'}</dd>
          <dt className="text-gray-500">Tạo lúc</dt><dd>{fmt(story.created_at)}</dd>
          <dt className="text-gray-500">Hết hạn lúc</dt><dd>{fmt(story.valid_until)}</dd>
          <dt className="text-gray-500">Phiên bản xử lý</dt><dd className="font-mono text-xs">{story.processor_version}</dd>
        </dl>
        {(story.title_candidates?.length ?? 0) > 1 && (
          <div className="mt-3"><div className="text-gray-500">Tiêu đề gợi ý</div><ul className="list-disc pl-5">{story.title_candidates.map((t: string) => <li key={t}>{t}</li>)}</ul></div>
        )}
        <p className="mt-3"><Link to={`/football/clusters/${story.cluster_id}`} className="text-red-600 hover:underline">Xem cluster và các bài nguồn →</Link></p>
      </Card>
      <Card title="Cảnh báo"><Caveats items={story.caveats} /></Card>
      {(story.unresolved_questions?.length ?? 0) > 0 && (
        <Card title="Câu hỏi chưa giải quyết"><ul className="list-disc space-y-1 pl-5">{story.unresolved_questions.map((q: any, i: number) => <li key={i}>{typeof q === 'string' ? q : JSON.stringify(q)}</li>)}</ul></Card>
      )}
      <Card title="Vì sao có đánh giá này">
        <dl className="grid grid-cols-[14rem_1fr] gap-y-1">
          <dt className="text-gray-500">Trạng thái đủ điều kiện</dt><dd>{evaluation.status ?? story.story_eligibility?.status ?? '—'}</dd>
          <dt className="text-gray-500">Mã lý do</dt><dd>{(evaluation.reason_codes ?? story.story_eligibility?.reason_codes ?? []).join(', ') || '—'}</dd>
          <dt className="text-gray-500">Fact có căn cứ</dt><dd>{dims.supported_facts ?? '—'}</dd>
          <dt className="text-gray-500">Fact chưa giải quyết</dt><dd>{dims.unresolved_facts ?? '—'}</dd>
          <dt className="text-gray-500">Thông tin còn thiếu</dt><dd>{dims.missing_information ?? '—'}</dd>
          <dt className="text-gray-500">Nguồn độc lập</dt><dd>{dims.independent_origins ?? '—'}</dd>
          <dt className="text-gray-500">Mốc thời gian</dt><dd>{dims.timeline_entries ?? '—'}</dd>
          <dt className="text-gray-500">Trình tự thời gian</dt><dd>{dims.chronology ?? '—'}</dd>
        </dl>
      </Card>
      <Card title={`Factsheet (${(data.factsheet?.facts ?? []).length} fact)`}><Facts factsheet={data.factsheet ?? {}} /></Card>
    </>
  )
}

type State = { kind: 'loading' } | { kind: 'error'; message: string } | { kind: 'ready'; data: Data }

// Detail of one football cluster (/football/clusters/:id) or released story
// (/football/stories/:id), both fetched through story-api.
export default function FootballDetail() {
  const { kind, clusterId = '' } = useParams()
  const isStory = kind === 'stories'
  const [state, setState] = useState<State>({ kind: 'loading' })

  useEffect(() => {
    let cancelled = false
    setState({ kind: 'loading' })
    ;(isStory ? getFootballStory(clusterId) : getFootballCluster(clusterId))
      .then((data) => { if (!cancelled) setState({ kind: 'ready', data }) })
      .catch((err: unknown) => {
        if (cancelled) return
        const missing = err instanceof ApiError && err.status === 404
        setState({ kind: 'error', message: missing ? (isStory ? 'Không có story đã release cho cluster này (chưa được đánh giá hoặc đã đổi phiên bản).' : 'Không tìm thấy cluster (mã đổi khi dịch vụ nâng phiên bản).') : 'Không tải được dữ liệu.' })
      })
    return () => { cancelled = true }
  }, [isStory, clusterId])

  return (
    <main className="mx-auto max-w-5xl px-4 py-6">
      {state.kind === 'loading' && <p className="rounded-xl border border-gray-200 bg-white p-8 text-center text-sm text-gray-500">Đang tải…</p>}
      {state.kind === 'error' && (
        <>
          <Link to="/football" className="text-sm text-gray-500 hover:text-red-600">← Quay lại danh sách</Link>
          <p className="mt-3 rounded-xl border border-red-200 bg-red-50 p-8 text-center text-sm text-red-700">{state.message}</p>
        </>
      )}
      {state.kind === 'ready' && (isStory ? <StoryView data={state.data} /> : <ClusterView data={state.data} />)}
    </main>
  )
}
