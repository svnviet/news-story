import { useCallback, useEffect, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { ApiError, generateFactSheet, generateScript, getClusterDetail, regenerateScript, validateScript } from '../api'
import type { ClusterDetail as ClusterDetailData } from '../types'
import LayerCard from '../components/LayerCard'
import ActionButton from '../components/ActionButton'
import StatusBadge from '../components/StatusBadge'
import VideoPipeline from '../components/VideoPipeline'

type LoadState =
  | { kind: 'loading' }
  | { kind: 'error'; message: string }
  | { kind: 'ready'; data: ClusterDetailData }

const SCRIPT_TONE: Record<string, 'green' | 'amber' | 'red' | 'blue'> = {
  approved: 'green',
  rendered: 'green',
  needs_rewrite: 'red',
  insufficient_data: 'red',
  draft: 'amber',
  needs_review: 'amber',
}

export default function ClusterDetail() {
  const { clusterId = '' } = useParams()
  const [state, setState] = useState<LoadState>({ kind: 'loading' })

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

  const { cluster, memberships, images, fact_sheet, script, video_job, verification } = state.data
  const canCreateVideo = Boolean(fact_sheet)

  return (
    <main className="mx-auto max-w-7xl px-4 py-6">
      <Link to="/" className="text-sm text-gray-500 hover:text-red-600">← Quay lại dashboard</Link>

      <header className="mt-4 rounded-xl border border-gray-200 bg-white p-5 shadow-sm">
        <div className="flex flex-wrap gap-2 text-xs">
          <StatusBadge label={cluster.status} tone="blue" />
          <StatusBadge label={cluster.category_id ?? 'chưa phân loại'} tone="gray" />
        </div>
        <h1 className="mt-2 text-2xl font-bold text-gray-900">{cluster.canonical_title}</h1>
        <p className="mt-2 text-sm text-gray-500">
          {cluster.source_count} nguồn · {cluster.article_count} bài · Cập nhật{' '}
          {cluster.last_activity_at ? new Date(cluster.last_activity_at).toLocaleString('vi-VN') : '—'}
        </p>
      </header>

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
          subtext={`Cohesion ${verification.average_pair_similarity.toFixed(2)} · ${verification.member_count} bài`}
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
          title="Script"
          badgeLabel={script ? script.status.toUpperCase() : 'NOT GENERATED'}
          badgeTone={script ? SCRIPT_TONE[script.status] ?? 'amber' : 'gray'}
          code="scripting/script_service.py · ScriptService"
          to={script ? `/clusters/${cluster.cluster_id}/layer/script` : undefined}
        >
          {script ? (
            <div className="flex gap-1">
              <ActionButton className="flex-1" label="Tạo lại" pendingLabel="Đang tạo…" onRun={() => regenerateScript(script.project_id).then(() => load(true))} />
              <ActionButton
                className="flex-1"
                variant="secondary"
                label="Kiểm tra"
                pendingLabel="Đang kiểm tra…"
                onRun={() => validateScript(script.project_id).then(() => load(true))}
              />
            </div>
          ) : fact_sheet ? (
            <ActionButton label="Tạo kịch bản" pendingLabel="Đang tạo…" onRun={() => generateScript(fact_sheet._id).then(() => load(true))} />
          ) : (
            <p className="text-xs text-gray-400">Cần Fact Sheet trước.</p>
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
      </section>

      <section className="mt-4 flex flex-col gap-3">
        <VideoPipeline clusterId={cluster.cluster_id} videoJob={video_job} canCreate={canCreateVideo} onChanged={() => load(true)} />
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
                <p className="mt-1 text-xs text-gray-500">
                  {item.source_id} · {item.published_at ? new Date(item.published_at).toLocaleString('vi-VN') : '—'}
                </p>
              </div>
              <div className="text-xs text-gray-500 md:text-right">
                <div>Similarity {item.similarity_score.toFixed(2)}</div>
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

      <section className="mt-4 grid gap-4 lg:grid-cols-2">
        <div className="rounded-xl border border-gray-200 bg-white p-5 shadow-sm">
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
        </div>

        <div className="rounded-xl border border-gray-200 bg-white p-5 shadow-sm">
          <div className="flex items-center justify-between">
            <h2 className="font-bold">Kịch bản nháp</h2>
            {script && (
              <span className={`rounded-full px-2 py-1 text-xs ${script.validation.passed ? 'bg-green-50 text-green-700' : 'bg-red-50 text-red-700'}`}>
                {script.status}
              </span>
            )}
          </div>
          {script ? (
            script.status === 'insufficient_data' ? (
              <div className="mt-4 rounded-lg border border-amber-200 bg-amber-50 p-4 text-sm text-amber-800">
                Chưa đủ dữ kiện có nghĩa để tạo kịch bản. Hệ thống sẽ chờ thêm nguồn hoặc fact được xác nhận.
              </div>
            ) : (
              <>
                <div className="mt-4 whitespace-pre-line rounded-lg bg-gray-50 p-4 text-sm leading-6">{script.content.full_script}</div>
                <div className="mt-3 text-xs text-gray-500">
                  Originality: {script.validation.passed ? 'passed' : script.validation.reason} · Similarity{' '}
                  {(script.validation.max_similarity ?? 0).toFixed(2)} · {script.citations.length} citations
                </div>
              </>
            )
          ) : (
            <p className="mt-4 text-sm text-gray-500">Chưa có kịch bản. Dùng nút ở thẻ "3. Script" phía trên để tạo.</p>
          )}
        </div>
      </section>
    </main>
  )
}
