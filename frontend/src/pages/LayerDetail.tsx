import { useCallback, useEffect, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { ApiError, getClusterDetail, recalculateVerification, removeMembership } from '../api'
import type { ClusterDetail as ClusterDetailData } from '../types'
import StatusBadge from '../components/StatusBadge'
import ActionButton from '../components/ActionButton'
import SourceItemPicker from '../components/SourceItemPicker'

type LoadState =
  | { kind: 'loading' }
  | { kind: 'error'; message: string }
  | { kind: 'ready'; data: ClusterDetailData }

const LAYER_TITLES: Record<string, string> = {
  verification: '2. Verification — Kiểm tra độ gắn kết cluster & trend',
  'fact-sheet': '3. Fact Sheet — LLM-backed fact extraction',
  script: '4. Script — Kịch bản & validation',
}

interface ScriptCitation {
  script_segment?: string
  fact_id?: string
  source_item_ids?: string[]
}

interface CodeUnit {
  path: string
  symbol: string
  role: string
}

const CODE_LAYERS: Record<string, { units: CodeUnit[]; note: string }> = {
  verification: {
    units: [
      { path: 'pipeline/verification/worker.py', symbol: 'VerificationWorker', role: 'Layer 4: kiểm tra cluster + tính trend, chạy giữa Clustering và Fact Sheet' },
      { path: 'pipeline/clustering/cluster_service.py', symbol: 'ClusterService.evaluate_cluster()', role: 'tính cohesion theo cặp, phát hiện thành viên không được hỗ trợ' },
      { path: 'repositories/clustering_feedback_repository.py', symbol: 'ClusteringFeedbackRepository', role: 'ghi nhãn add/remove thủ công vào database ML riêng (vn-news-story-ml) — chỉ lưu trữ, không dùng để tự chỉnh ngưỡng' },
    ],
    note: 'Thêm/xoá bài viết ở đây là quyết định thủ công cao nhất — không chỉnh AUTO_MERGE_THRESHOLD/CLUSTER_COHESION_THRESHOLD.',
  },
  'fact-sheet': {
    units: [
      { path: 'facts/fact_sheet_service.py', symbol: 'FactSheetService', role: 'điều phối sinh fact sheet, kiểm tra content_hash để tránh gọi lại LLM' },
      { path: 'facts/llm_fact_extractor.py', symbol: 'LLMFactExtractor', role: 'một lần gọi LLM/cluster: nhận diện + gộp fact trùng nguồn' },
      { path: 'facts/llm_fact_grounder.py', symbol: 'ground_extraction()', role: 'chống bịa: chỉ giữ fact có trích dẫn nguyên văn khớp evidence' },
    ],
    note: 'Layer 5 tự động (context_jobs) — không có nút trigger thủ công trên UI, worker chạy nền khi cluster có thay đổi.',
  },
  script: {
    units: [
      { path: 'scripting/script_service.py', symbol: 'ScriptService', role: 'điều phối tạo / kiểm tra script' },
      { path: 'scripting/script_renderer.py · script_context_builder.py · script_template.py', symbol: '—', role: 'render câu theo template YAML từ Fact Sheet' },
      { path: 'scripting/originality_validator.py', symbol: 'OriginalityValidator', role: 'kiểm tra copy/trùng lặp trước khi duyệt' },
    ],
    note: 'Đọc Fact Sheet (bước 2) làm nguồn duy nhất.',
  },
}

function CodeLayerPanel({ layer }: { layer: string }) {
  const info = CODE_LAYERS[layer]
  if (!info) return null
  return (
    <section className="mt-4 rounded-xl border border-gray-200 bg-gray-900 p-5 text-gray-100 shadow-sm">
      <h2 className="text-xs font-semibold uppercase tracking-wide text-gray-400">Code layer</h2>
      <div className="mt-3 flex flex-col gap-2 font-mono text-xs">
        {info.units.map((unit) => (
          <div key={unit.path} className="flex flex-col gap-0.5 sm:flex-row sm:items-baseline sm:gap-2">
            <span className="text-emerald-400">story_intelligence/{unit.path}</span>
            {unit.symbol !== '—' && <span className="text-sky-300">{unit.symbol}</span>}
            <span className="text-gray-400">— {unit.role}</span>
          </div>
        ))}
      </div>
      <p className="mt-3 border-t border-gray-700 pt-3 text-xs leading-relaxed text-amber-300">{info.note}</p>
    </section>
  )
}

export default function LayerDetail() {
  const { clusterId = '', layer = '' } = useParams()
  const [state, setState] = useState<LoadState>({ kind: 'loading' })

  const load = useCallback(
    (silent = false) => {
      if (!silent) setState({ kind: 'loading' })
      return getClusterDetail(clusterId)
        .then((data) => setState({ kind: 'ready', data }))
        .catch((err: unknown) => setState({ kind: 'error', message: err instanceof ApiError ? err.message : 'Không tải được dữ liệu.' }))
    },
    [clusterId],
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
        <Link to={`/clusters/${clusterId}`} className="text-sm text-gray-500 hover:text-red-600">← Quay lại cluster</Link>
        <p className="mt-4 rounded-xl border border-red-200 bg-red-50 p-8 text-center text-sm text-red-700">{state.message}</p>
      </main>
    )
  }

  const { cluster, memberships, fact_sheet, script, verification } = state.data

  return (
    <main className="mx-auto max-w-5xl px-4 py-6">
      <Link to={`/clusters/${clusterId}`} className="text-sm text-gray-500 hover:text-red-600">← {cluster.canonical_title}</Link>
      <h1 className="mt-2 text-2xl font-bold text-gray-900">{LAYER_TITLES[layer] ?? `Layer: ${layer}`}</h1>
      <CodeLayerPanel layer={layer} />

      {layer === 'verification' && (
        <>
          <section className="mt-4 rounded-xl border border-gray-200 bg-white p-5 shadow-sm">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex flex-wrap items-center gap-2 text-xs">
                <StatusBadge label={verification.review_required ? 'CẦN REVIEW' : 'OK'} tone={verification.review_required ? 'red' : 'green'} />
                <span className="text-gray-500">
                  {verification.member_count} bài · {verification.pair_count} cặp · avg {verification.average_pair_similarity.toFixed(2)} · min{' '}
                  {verification.minimum_pair_similarity.toFixed(2)}
                </span>
              </div>
              <ActionButton
                className="w-40"
                label="Chạy lại kiểm tra"
                pendingLabel="Đang kiểm tra…"
                onRun={() => recalculateVerification(cluster.cluster_id).then(() => load(true))}
              />
            </div>
            {verification.reason_codes.length > 0 && (
              <div className="mt-3 rounded-lg bg-red-50 p-3 text-sm text-red-800">
                Lý do cần review: {verification.reason_codes.join(', ')}
              </div>
            )}
          </section>

          <section className="mt-4 rounded-xl border border-gray-200 bg-white p-5 shadow-sm">
            <h2 className="font-bold text-gray-900">Bài viết trong cluster ({memberships.length})</h2>
            <div className="mt-3 divide-y divide-gray-100">
              {memberships.map((item) => {
                const unsupported = item.source_item_id && verification.unsupported_source_item_ids.includes(item.source_item_id)
                return (
                  <div key={item.source_item_id ?? item.canonical_url} className="flex flex-col gap-2 py-3 md:flex-row md:items-center md:justify-between">
                    <div className="min-w-0">
                      <a href={item.canonical_url} target="_blank" rel="noopener noreferrer" className="font-medium hover:text-red-600">
                        {item.title_raw}
                      </a>
                      <p className="mt-1 text-xs text-gray-500">
                        {item.source_id} · similarity {item.similarity_score.toFixed(2)}
                        {unsupported && <span className="ml-2 text-red-600">· không được hỗ trợ bởi bài nào khác</span>}
                      </p>
                    </div>
                    <ActionButton
                      className="w-32 shrink-0"
                      variant="secondary"
                      label="Xoá khỏi cluster"
                      pendingLabel="Đang xoá…"
                      onRun={() => removeMembership(cluster.cluster_id, item.source_item_id ?? '').then(() => load(true))}
                    />
                  </div>
                )
              })}
              {memberships.length === 0 && <p className="py-6 text-sm text-gray-400">Chưa có bài viết nào.</p>}
            </div>
          </section>

          <section className="mt-4 rounded-xl border border-gray-200 bg-white p-5 shadow-sm">
            <h2 className="font-bold text-gray-900">Thêm bài viết vào cluster</h2>
            <div className="mt-3">
              <SourceItemPicker clusterId={cluster.cluster_id} onAdded={() => load(true)} />
            </div>
          </section>
        </>
      )}

      {layer === 'fact-sheet' && (
        <>
          {!fact_sheet ? (
            <section className="mt-4 rounded-xl border border-gray-200 bg-white p-5 shadow-sm">
              <p className="rounded-lg bg-amber-50 p-4 text-sm text-amber-800">
                Chưa tạo fact sheet — bấm "Tạo Fact Sheet" ở thẻ "2. Fact Sheet" trên trang cluster trước.
              </p>
            </section>
          ) : (
            <>
              <section className="mt-4 rounded-xl border border-gray-200 bg-white p-5 shadow-sm">
                <div className="flex flex-wrap items-center gap-2 text-xs">
                  <StatusBadge label={fact_sheet.status} tone="blue" />
                  <span className="text-gray-500">Revision {fact_sheet.revision}</span>
                </div>
              </section>

              <section className="mt-4 rounded-xl border border-gray-200 bg-white p-5 shadow-sm">
                <h2 className="text-xs font-semibold uppercase text-green-700">Đã xác nhận ({fact_sheet.confirmed_facts.length})</h2>
                {fact_sheet.confirmed_facts.length > 0 ? (
                  fact_sheet.confirmed_facts.map((fact) => (
                    <div key={fact.fact_id} className="mt-2 rounded-lg bg-green-50 p-3 text-sm">
                      <p>{fact.sentence}</p>
                      <p className="mt-1 text-xs text-green-700">{fact.independent_source_count ?? 0} nguồn độc lập · {fact.fact_id}</p>
                    </div>
                  ))
                ) : (
                  <p className="mt-2 text-sm text-gray-400">Chưa có.</p>
                )}

                <h2 className="mt-5 text-xs font-semibold uppercase text-amber-700">Một nguồn ({fact_sheet.single_source_facts.length})</h2>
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

                <h2 className="mt-5 text-xs font-semibold uppercase text-red-700">Mâu thuẫn ({fact_sheet.conflicting_facts.length})</h2>
                {fact_sheet.conflicting_facts.length > 0 ? (
                  fact_sheet.conflicting_facts.map((conflict, index) => (
                    <div key={index} className="mt-2 rounded-lg bg-red-50 p-3 text-sm text-red-800">
                      Các nguồn không thống nhất về: {conflict.field}
                    </div>
                  ))
                ) : (
                  <p className="mt-2 text-sm text-gray-400">Không có.</p>
                )}
              </section>
            </>
          )}
        </>
      )}

      {layer === 'script' && (
        <>
          {!script ? (
            <section className="mt-4 rounded-xl border border-gray-200 bg-white p-5 shadow-sm">
              <p className="rounded-lg bg-amber-50 p-4 text-sm text-amber-800">
                Chưa có kịch bản — cần Fact Sheet trước, sau đó bấm "Tạo kịch bản" ở thẻ "3. Script" trên trang cluster.
              </p>
            </section>
          ) : (
            <>
              <section className="mt-4 rounded-xl border border-gray-200 bg-white p-5 shadow-sm">
                <div className="flex flex-wrap items-center gap-2 text-xs">
                  <StatusBadge label={script.status} tone={script.validation.passed ? 'green' : 'red'} />
                  {script.validation.max_similarity !== undefined && (
                    <span className="text-gray-500">Similarity {script.validation.max_similarity.toFixed(2)}</span>
                  )}
                  <span className="text-gray-500">{script.citations.length} citations</span>
                </div>
                {script.status === 'insufficient_data' ? (
                  <div className="mt-4 rounded-lg border border-amber-200 bg-amber-50 p-4 text-sm text-amber-800">
                    Chưa đủ dữ kiện có nghĩa để tạo kịch bản. Hệ thống sẽ chờ thêm nguồn hoặc fact được xác nhận.
                  </div>
                ) : (
                  <div className="mt-4 whitespace-pre-line rounded-lg bg-gray-50 p-4 text-sm leading-6">{script.content.full_script}</div>
                )}
              </section>

              {!script.validation.passed && (
                <section className="mt-4 rounded-xl border border-red-200 bg-red-50 p-5 shadow-sm">
                  <h2 className="font-bold text-red-800">Vì sao chưa qua validation</h2>
                  <p className="mt-2 text-sm text-red-800">{script.validation.reason ?? 'Không rõ lý do — chạy lại "Kiểm tra" để cập nhật.'}</p>
                  {script.validation.errors && script.validation.errors.length > 0 && (
                    <ul className="mt-2 list-disc space-y-1 pl-5 text-sm text-red-800">
                      {script.validation.errors.map((error, index) => (
                        <li key={index}>{error}</li>
                      ))}
                    </ul>
                  )}
                </section>
              )}

              <section className="mt-4 rounded-xl border border-gray-200 bg-white p-5 shadow-sm">
                <h2 className="font-bold text-gray-900">Citations ({script.citations.length})</h2>
                <p className="text-xs text-gray-400">Mỗi câu trong kịch bản phải map về một fact_id, và fact_id map về nguồn.</p>
                {script.citations.length > 0 ? (
                  <div className="mt-2 divide-y divide-gray-100">
                    {(script.citations as ScriptCitation[]).map((citation, index) => (
                      <div key={index} className="py-2 text-sm">
                        <span className="font-medium">{citation.script_segment ?? `citation ${index + 1}`}</span>
                        <span className="text-gray-500"> · fact {citation.fact_id ?? '—'} · {citation.source_item_ids?.length ?? 0} nguồn</span>
                      </div>
                    ))}
                  </div>
                ) : (
                  <p className="mt-2 text-sm text-gray-400">Không có citation nào.</p>
                )}
              </section>
            </>
          )}
        </>
      )}
    </main>
  )
}
