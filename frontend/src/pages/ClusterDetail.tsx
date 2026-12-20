import { useCallback, useEffect, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { ApiError, generateFactSheet, generateScriptPlan, getClusterDetail, proposeClusterGroup } from '../api'
import type { ClusterDetail as ClusterDetailData } from '../types'
import LayerCard from '../components/LayerCard'
import ActionButton from '../components/ActionButton'
import StatusBadge from '../components/StatusBadge'
import VideoPipeline from '../components/VideoPipeline'
import { formatScore } from '../format'

type LoadState =
  | { kind: 'loading' }
  | { kind: 'error'; message: string }
  | { kind: 'ready'; data: ClusterDetailData }

const SCRIPT_PLAN_TONE: Record<string, 'green' | 'amber' | 'red' | 'blue'> = {
  READY_FOR_WRITER: 'green',
  NEEDS_REVIEW: 'amber',
  INSUFFICIENT: 'red',
}

export default function ClusterDetail() {
  const { clusterId = '' } = useParams()
  const [state, setState] = useState<LoadState>({ kind: 'loading' })
  const navigate = useNavigate()

  const load = useCallback(
    (silent = false) => {
      if (!silent) setState({ kind: 'loading' })
      return getClusterDetail(clusterId)
        .then((data) => setState({ kind: 'ready', data }))
        .catch((err: unknown) => setState({ kind: 'error', message: err instanceof ApiError ? err.message : 'Không tải được cluster.' }))
    },
    [clusterId],
  )

  useEffect(() => {
    load()
  }, [load])

  const videoStatus = state.kind === 'ready' ? state.data.video_job?.status : undefined
  useEffect(() => {
    if (videoStatus !== 'GENERATING' && videoStatus !== 'UPLOADING') return
    const timer = window.setInterval(() => load(true), 5000)
    return () => window.clearInterval(timer)
  }, [videoStatus, load])

  if (state.kind === 'loading') {
    return <main className="mx-auto max-w-7xl px-4 py-6"><p className="rounded-xl border border-gray-200 bg-white p-8 text-center text-sm text-gray-500">Đang tải…</p></main>
  }
  if (state.kind === 'error') {
    return (
      <main className="mx-auto max-w-7xl px-4 py-6">
        <Link to="/" className="text-sm text-gray-500 hover:text-red-600">← Quay lại dashboard</Link>
        <p className="mt-4 rounded-xl border border-red-200 bg-red-50 p-8 text-center text-sm text-red-700">{state.message}</p>
      </main>
    )
  }

  const { cluster, memberships, landing_url, cta_link, images, fact_sheet, script_plan, video_job, publications = [], verification } = state.data
  const canCreateVideo = Boolean(fact_sheet)

  return (
    <main className="mx-auto max-w-7xl px-4 py-6">
      <Link to="/" className="text-sm text-gray-500 hover:text-red-600">← Quay lại dashboard</Link>

      <header className="mt-4 rounded-xl border border-gray-200 bg-white p-5 shadow-sm">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <div className="flex flex-wrap gap-2 text-xs">
              <StatusBadge label={cluster.status} tone="blue" />
              <StatusBadge label={cluster.category_id ?? 'chưa phân loại'} tone="gray" />
            </div>
            <h1 className="mt-2 text-2xl font-bold text-gray-900">{cluster.canonical_title}</h1>
            <p className="mt-2 text-sm text-gray-500">
              {cluster.source_count} nguồn · {cluster.article_count} bài · Cập nhật{' '}
              {cluster.last_activity_at ? new Date(cluster.last_activity_at).toLocaleString('vi-VN') : '—'}
            </p>
            {cta_link && (
              <p className="mt-2 text-xs text-gray-500">
                Link CTA (trong mô tả video):{' '}
                <a href={cta_link} target="_blank" rel="noopener noreferrer" className="font-mono text-blue-600 hover:underline">
                  {cta_link}
                </a>
              </p>
            )}
          </div>
          <div className="flex shrink-0 flex-col items-stretch gap-2">
            {landing_url && (
              <a
                href={landing_url}
                target="_blank"
                rel="noopener noreferrer"
                className="rounded-lg bg-red-600 px-4 py-2 text-center text-sm font-semibold text-white hover:bg-red-700"
              >
                Mở trên Tin360 ↗
              </a>
            )}
            <ActionButton
              label="Đề xuất gộp sự kiện"
              pendingLabel="Đang tìm cluster liên quan…"
              variant="secondary"
              onRun={() =>
                proposeClusterGroup(cluster.cluster_id).then((group) =>
                  navigate(`/cluster-groups/${encodeURIComponent(group.group_id)}`),
                )
              }
            />
          </div>
        </div>
      </header>

      {cluster.possible_followup_of && cluster.possible_followup_of.length > 0 && (
        <section className="mt-4 rounded-xl border border-amber-200 bg-amber-50 p-4">
          <p className="text-sm font-semibold text-amber-800">
            ⚠ Có thể là diễn biến tiếp theo của sự kiện cũ
          </p>
          <p className="mt-1 text-xs text-amber-700">
            pipeline/grouping/followup_matcher.py phát hiện cluster này có thể trùng với (các) cluster đã đóng dưới đây -- chỉ là gợi ý, không tự động chặn hay gộp gì.
          </p>
          <ul className="mt-3 divide-y divide-amber-100">
            {cluster.possible_followup_of.map((flag) => (
              <li key={flag.cluster_id} className="flex flex-wrap items-center gap-2 py-2 text-sm">
                <Link to={`/clusters/${encodeURIComponent(flag.cluster_id)}`} className="font-medium text-gray-900 hover:underline">
                  {flag.cluster_id}
                </Link>
                <StatusBadge label={`score ${formatScore(flag.score)}`} tone="blue" />
                {flag.reason_codes.map((code) => (
                  <StatusBadge key={code} label={code} tone="gray" />
                ))}
              </li>
            ))}
          </ul>
        </section>
      )}

      <section className="mt-4 grid gap-3 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-6">
        <LayerCard
          step={1}
          title="Clustering"
          badgeLabel="DONE"
          badgeTone="green"
          subtext={`${memberships.length} bài viết`}
          code="clustering/cluster_service.py · ClusterService"
        />

        <LayerCard
          step={2}
          title="Verification"
          badgeLabel={verification.review_required ? 'CẦN REVIEW' : 'OK'}
          badgeTone={verification.review_required ? 'red' : 'green'}
          subtext={`Cohesion ${formatScore(verification.average_pair_similarity)} · ${verification.member_count} bài`}
          code="pipeline/verification/worker.py · VerificationWorker"
          to={`/clusters/${cluster.cluster_id}/layer/verification`}
        />

        <LayerCard
          step={3}
          title="Fact Sheet"
          badgeLabel={fact_sheet ? fact_sheet.status.toUpperCase() : 'NOT GENERATED'}
          badgeTone={fact_sheet ? 'blue' : 'gray'}
          code="facts/fact_sheet_service.py · FactSheetService"
          to={fact_sheet ? `/clusters/${cluster.cluster_id}/layer/fact-sheet` : undefined}
        >
          <ActionButton
            label={fact_sheet ? 'Tạo lại' : 'Tạo Fact Sheet'}
            pendingLabel="Đang tạo…"
            onRun={() => generateFactSheet(cluster.cluster_id).then(() => load(true))}
          />
        </LayerCard>

        <LayerCard
          step={4}
          title="Editorial Plan"
          badgeLabel={script_plan ? script_plan.status : 'NOT GENERATED'}
          badgeTone={script_plan ? SCRIPT_PLAN_TONE[script_plan.status] ?? 'amber' : 'gray'}
          code="scripting/script_planner.py · ScriptPlanner"
          to={script_plan ? `/clusters/${cluster.cluster_id}/layer/script-plan` : undefined}
        >
          {fact_sheet ? (
            <ActionButton
              label={script_plan ? 'Tạo lại' : 'Tạo Editorial Plan'}
              pendingLabel="Đang tạo…"
              onRun={() => generateScriptPlan(cluster.cluster_id).then(() => load(true))}
            />
          ) : (
            <p className="text-xs text-gray-400">Cần Fact Sheet trước.</p>
          )}
          {fact_sheet && (
            <Link
              to={`/clusters/${cluster.cluster_id}/story-structure-review`}
              className="mt-2 block text-center text-[11px] font-semibold text-purple-600 hover:text-purple-800"
            >
              Xem thử Story Structure (thử nghiệm) →
            </Link>
          )}
        </LayerCard>

        <LayerCard
          step={5}
          title="Ảnh"
          badgeLabel={`${images.length} ảnh`}
          badgeTone={images.length > 0 ? 'green' : 'gray'}
          code="images/collector.py · ClusterImageCollector"
        >
          <p className="text-[11px] text-gray-400">Thu thập tự động, chưa có nút trigger.</p>
        </LayerCard>

        <LayerCard
          step={6}
          title="Định dạng Video & Story"
          badgeLabel="NOT SELECTED"
          badgeTone="gray"
          code="scripting/story_builder.py · StoryBuilder"
          to={fact_sheet ? `/clusters/${cluster.cluster_id}/facts` : undefined}
        />
      </section>

      <section className="mt-4 flex flex-col gap-3">
        <VideoPipeline clusterId={cluster.cluster_id} videoJob={video_job} canCreate={canCreateVideo} onChanged={() => load(true)} />
      </section>

      <section className="mt-4 rounded-xl border border-gray-200 bg-white p-5 shadow-sm">
        <h2 className="font-bold text-gray-900">Nền tảng đã đăng</h2>
        {publications.length === 0 ? (
          <p className="mt-2 text-sm text-gray-400">Cluster chưa được gửi tới nền tảng nào.</p>
        ) : (
          <div className="mt-3 divide-y divide-gray-100">
            {publications.map((publication) => (
              <div key={publication.publication_id} className="flex flex-wrap items-center justify-between gap-3 py-3 text-sm">
                <div>
                  <span className="font-semibold capitalize text-gray-900">{publication.platform}</span>
                  {publication.destination_id && <span className="ml-2 text-xs text-gray-400">{publication.destination_id}</span>}
                  <p className="mt-1 text-xs text-gray-400">{publication.attempts} lần thử</p>
                </div>
                <div className="flex items-center gap-3">
                  {publication.last_error && <span className="max-w-xs truncate text-xs text-red-500">{publication.last_error}</span>}
                  {publication.public_url && <a href={publication.public_url} target="_blank" rel="noopener noreferrer" className="text-xs text-blue-600 hover:underline">Mở bài đăng ↗</a>}
                  <StatusBadge
                    label={publication.status.toUpperCase()}
                    tone={publication.status === 'published' ? 'green' : publication.status === 'failed' ? 'red' : 'blue'}
                  />
                </div>
              </div>
            ))}
          </div>
        )}
      </section>

      <section className="mt-4 rounded-xl border border-gray-200 bg-white p-5 shadow-sm">
        <h2 className="font-bold text-gray-900">Bài viết trong cluster</h2>
        <div className="mt-3 divide-y divide-gray-100">
          {memberships.map((item, index) => (
            <div key={index} className="flex flex-col gap-2 py-3 md:flex-row md:justify-between">
              <div>
                <a href={item.canonical_url} target="_blank" rel="noopener noreferrer" className="font-medium hover:text-red-600">
                  {item.title_raw}
                </a>
                {item.source_item_id && (verification.fact_disabled_source_item_ids ?? []).includes(String(item.source_item_id)) && (
                  <span
                    className="ml-2 rounded border border-amber-300 bg-amber-50 px-1.5 py-0.5 text-[11px] text-amber-700"
                    title="Bài vẫn thuộc cluster nhưng không đóng góp fact (điểm khớp với các bài khác thấp hơn ngưỡng fact)"
                  >
                    Tắt fact
                  </span>
                )}
                <p className="mt-1 text-xs text-gray-500">
                  {item.source_id} · {item.published_at ? new Date(item.published_at).toLocaleString('vi-VN') : '—'}
                </p>
                {item.via_cluster_id && (
                  <p className="mt-0.5 text-xs text-gray-400">
                    Từ cụm tin:{' '}
                    <Link to={`/clusters/${encodeURIComponent(item.via_cluster_id)}`} className="hover:underline">
                      {item.via_cluster_title || item.via_cluster_id}
                    </Link>
                  </p>
                )}
              </div>
              <div className="text-xs text-gray-500 md:text-right">
                <div>Similarity {formatScore(item.similarity_score)}</div>
                <div>{item.assignment_status}</div>
              </div>
            </div>
          ))}
          {memberships.length === 0 && <p className="py-6 text-sm text-gray-400">Chưa có bài viết nào.</p>}
        </div>
      </section>

      <section className="mt-4 rounded-xl border border-gray-200 bg-white p-5 shadow-sm">
        <div className="flex items-center justify-between">
          <h2 className="font-bold text-gray-900">Ảnh ({images.length})</h2>
          <span className="text-xs text-gray-400">Kho ảnh cho video - chưa duyệt quyền sử dụng</span>
        </div>
        <div className="mt-3 grid grid-cols-2 gap-3 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-6">
          {images.map((image, index) => (
            <div key={index} className="overflow-hidden rounded-lg border border-gray-200">
              <img src={image.image_url} alt={image.description ?? ''} loading="lazy" className="h-28 w-full object-cover" />
              <div className="p-2">
                <p className="truncate text-xs text-gray-600" title={image.description ?? ''}>{image.description || '—'}</p>
                <div className="mt-1 flex items-center justify-between text-[10px] uppercase text-gray-400">
                  <span>{image.source_id}</span>
                  <span className={`rounded px-1.5 py-0.5 ${image.rights_status === 'unknown' ? 'bg-amber-50 text-amber-700' : 'bg-green-50 text-green-700'}`}>
                    {image.rights_status}
                  </span>
                </div>
              </div>
            </div>
          ))}
          {images.length === 0 && <p className="col-span-full text-sm text-gray-400">Chưa có ảnh nào được thu thập cho cluster này.</p>}
        </div>
      </section>

      <section className="mt-4 rounded-xl border border-gray-200 bg-white p-5 shadow-sm">
        <div className="flex items-center justify-between">
          <h2 className="font-bold">Fact sheet</h2>
          {fact_sheet && <span className="text-xs text-gray-500">Revision {fact_sheet.revision} · {fact_sheet.status}</span>}
        </div>
        {fact_sheet ? (
          <>
            <h3 className="mt-4 text-xs font-semibold uppercase text-green-700">Đã xác nhận</h3>
            {fact_sheet.confirmed_facts.length > 0 ? (
              fact_sheet.confirmed_facts.map((fact) => (
                <div key={fact.fact_id} className="mt-2 rounded-lg bg-green-50 p-3 text-sm">
                  <p>{fact.sentence}</p>
                  <p className="mt-1 text-xs text-green-700">{fact.independent_source_count ?? 0} nguồn · {fact.fact_id}</p>
                </div>
              ))
            ) : (
              <p className="mt-2 text-sm text-gray-400">Chưa có.</p>
            )}
            <h3 className="mt-4 text-xs font-semibold uppercase text-amber-700">Một nguồn</h3>
            {fact_sheet.single_source_facts.length > 0 ? (
              fact_sheet.single_source_facts.map((fact) => (
                <div key={fact.fact_id} className="mt-2 rounded-lg bg-amber-50 p-3 text-sm">
                  <p>{fact.sentence}</p>
                  <p className="mt-1 text-xs text-amber-700">{fact.fact_id}</p>
                </div>
              ))
            ) : (
              <p className="mt-2 text-sm text-gray-400">Chưa có.</p>
            )}
            {fact_sheet.conflicting_facts.map((conflict, index) => (
              <div key={index} className="mt-3 rounded-lg bg-red-50 p-3 text-sm text-red-800">Mâu thuẫn: {conflict.field}</div>
            ))}
          </>
        ) : (
          <p className="mt-4 text-sm text-gray-500">Chưa tạo fact sheet.</p>
        )}
      </section>
    </main>
  )
}
