import { useCallback, useEffect, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { ApiError, getClusterDetail, recalculateVerification, removeMembership } from '../api'
import type { ClusterDetail as ClusterDetailData } from '../types'
import StatusBadge from '../components/StatusBadge'
import ActionButton from '../components/ActionButton'
import SourceItemPicker from '../components/SourceItemPicker'
import { formatScore } from '../format'

type LoadState =
  | { kind: 'loading' }
  | { kind: 'error'; message: string }
  | { kind: 'ready'; data: ClusterDetailData }

const LAYER_TITLES: Record<string, string> = {
  verification: '2. Verification — Kiểm tra độ gắn kết cluster & trend',
  'fact-sheet': '3. Fact Sheet — Trích xuất fact theo câu (local, không LLM)',
  'script-plan': '4. Editorial Plan — Chọn nội dung cho LLM writer',
}

const SCRIPT_PLAN_STATUS_TONE: Record<string, 'green' | 'amber' | 'red' | 'blue' | 'gray'> = {
  READY_FOR_WRITER: 'green',
  NEEDS_REVIEW: 'amber',
  INSUFFICIENT: 'red',
}

const CERTAINTY_TONE: Record<string, 'green' | 'amber' | 'red' | 'blue' | 'gray'> = {
  corroborated: 'green',
  single_source: 'blue',
  attributed: 'blue',
  disputed: 'red',
  uncertain: 'amber',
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
      { path: 'facts/fact_sheet_service.py', symbol: 'FactSheetService', role: 'điều phối sinh fact sheet, kiểm tra content_hash để tránh sinh lại không cần thiết' },
      { path: 'facts/local_fact_extractor.py', symbol: 'LocalFactExtractor', role: 'mỗi câu evidence = 1 fact riêng, nguyên văn — không gộp trùng nguồn, không LLM' },
      { path: 'facts/llm_fact_grounder.py', symbol: 'ground_extraction()', role: 'chống bịa: chỉ giữ fact có trích dẫn nguyên văn khớp evidence' },
    ],
    note: 'Chạy tự động (context_jobs, nền) mỗi khi cluster đổi, hoặc bấm "Tạo lại" ở thẻ "3. Fact Sheet" trên trang cluster để chạy ngay.',
  },
  'script-plan': {
    units: [
      { path: 'scripting/script_planner.py', symbol: 'ScriptPlanner', role: 'chọn fact theo section, gán certainty/attribution, cắt theo duration budget — không viết câu' },
      { path: 'scripting/script_context_builder.py', symbol: 'ScriptContextBuilder', role: 'suy ra main_event/key_details/explanation từ Fact Sheet' },
      { path: 'scripting/script_template.py', symbol: 'ScriptTemplateLoader', role: 'merge base template + category overlay (chỉ đổi instruction, không đổi cấu trúc)' },
    ],
    note: 'Đây là plan, chưa phải script cuối — LLM writer (viết câu tiếng Việt thật) chạy ở news-vimo-ai, ngoài repo này.',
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

  const { cluster, memberships, fact_sheet, script_plan, verification } = state.data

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
                  {verification.member_count} bài · {verification.pair_count} cặp · avg {formatScore(verification.average_pair_similarity)} · min{' '}
                  {formatScore(verification.minimum_pair_similarity)}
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
                        {item.source_id} · similarity {formatScore(item.similarity_score)}
                        {unsupported && <span className="ml-2 text-red-600">· không được hỗ trợ bởi bài nào khác</span>}
                      </p>
                    </div>
                    {item.via_cluster_id ? (
                      <span className="w-32 shrink-0 text-xs text-gray-400" title="Bài thuộc cụm tin liên quan, xoá ở cụm đó">
                        (thuộc cụm liên quan)
                      </span>
                    ) : item.source_item_id ? (
                      <ActionButton
                        className="w-32 shrink-0"
                        variant="secondary"
                        label="Xoá khỏi cluster"
                        pendingLabel="Đang xoá…"
                        onRun={() => removeMembership(cluster.cluster_id, item.source_item_id!).then(() => load(true))}
                      />
                    ) : (
                      <span className="w-32 shrink-0 text-xs text-gray-400" title="Bài viết này thiếu source_item_id, không xoá được">
                        (thiếu ID)
                      </span>
                    )}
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
                  {fact_sheet.event?.category_id && <span className="text-gray-500">· {fact_sheet.event.category_id}</span>}
                  {fact_sheet.event?.started_at && (
                    <span className="text-gray-500">· bắt đầu {new Date(fact_sheet.event.started_at).toLocaleString('vi-VN')}</span>
                  )}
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

              <section className="mt-4 rounded-xl border border-gray-200 bg-white p-5 shadow-sm">
                <h2 className="text-xs font-semibold uppercase text-gray-500">Timeline ({fact_sheet.timeline.length})</h2>
                {fact_sheet.timeline.length > 0 ? (
                  <ol className="mt-2 space-y-2 border-l-2 border-gray-200 pl-4">
                    {fact_sheet.timeline.map((entry, index) => (
                      <li key={index} className="text-sm">
                        <span className="font-medium text-gray-700">{entry.date}</span>
                        <span className="text-gray-600"> — {entry.description}</span>
                      </li>
                    ))}
                  </ol>
                ) : (
                  <p className="mt-2 text-sm text-gray-400">Không có mốc thời gian nào được nhận diện.</p>
                )}

                <h2 className="mt-5 text-xs font-semibold uppercase text-purple-700">Chưa chốt ({fact_sheet.unknowns.length})</h2>
                {fact_sheet.unknowns.length > 0 ? (
                  fact_sheet.unknowns.map((unknown, index) => (
                    <div key={index} className="mt-2 rounded-lg bg-purple-50 p-3 text-sm">
                      <p className="text-purple-900">{unknown.sentence}</p>
                      {unknown.note && <p className="mt-1 text-xs text-purple-700">{unknown.note}</p>}
                    </div>
                  ))
                ) : (
                  <p className="mt-2 text-sm text-gray-400">Không có.</p>
                )}

                <h2 className="mt-5 text-xs font-semibold uppercase text-gray-500">Nguồn ({fact_sheet.source_summary.length})</h2>
                {fact_sheet.source_summary.length > 0 ? (
                  <div className="mt-2 divide-y divide-gray-100">
                    {fact_sheet.source_summary.map((source, index) => {
                      const membership = memberships.find((m) => m.source_item_id === source.source_item_id)
                      return (
                        <div key={index} className="py-2 text-sm">
                          {membership ? (
                            <a href={membership.canonical_url} target="_blank" rel="noopener noreferrer" className="font-medium hover:text-red-600">
                              {membership.title_raw}
                            </a>
                          ) : (
                            <span className="font-medium text-gray-700">{source.source_item_id}</span>
                          )}
                          <p className="mt-1 text-xs text-gray-500">
                            {source.source_id} · {source.contribution}
                          </p>
                        </div>
                      )
                    })}
                  </div>
                ) : (
                  <p className="mt-2 text-sm text-gray-400">Chưa có.</p>
                )}
              </section>
            </>
          )}
        </>
      )}

      {layer === 'script-plan' && (
        <>
          {!script_plan ? (
            <section className="mt-4 rounded-xl border border-gray-200 bg-white p-5 shadow-sm">
              <p className="rounded-lg bg-amber-50 p-4 text-sm text-amber-800">
                Chưa có Editorial Plan — cần Fact Sheet trước, sau đó bấm "Tạo Editorial Plan" ở thẻ "4. Editorial Plan" trên trang cluster.
              </p>
            </section>
          ) : (
            <>
              <section className="mt-4 rounded-xl border border-gray-200 bg-white p-5 shadow-sm">
                <div className="flex flex-wrap items-center gap-2 text-xs">
                  <StatusBadge label={script_plan.status} tone={SCRIPT_PLAN_STATUS_TONE[script_plan.status] ?? 'gray'} />
                  <span className="text-gray-500">
                    template {script_plan.template_id}
                    {script_plan.category_id && <> · category {script_plan.category_id}</>}
                  </span>
                  <span className="text-gray-500">
                    ưu tiên {script_plan.duration.preferred_seconds}s · đề xuất {script_plan.duration.recommended_seconds}s
                  </span>
                </div>
              </section>

              {script_plan.sections.map((section) => (
                <section key={section.section} className="mt-4 rounded-xl border border-gray-200 bg-white p-5 shadow-sm">
                  <h2 className="font-bold text-gray-900">{section.section}</h2>
                  {section.instruction && <p className="mt-1 text-xs text-gray-400">{section.instruction}</p>}
                  {section.items.length > 0 ? (
                    <div className="mt-3 divide-y divide-gray-100">
                      {section.items.map((item, index) => (
                        <div key={item.fact_id ?? index} className="py-2 text-sm">
                          <div className="flex flex-wrap items-center gap-2">
                            <StatusBadge label={item.certainty} tone={CERTAINTY_TONE[item.certainty] ?? 'gray'} />
                            {item.attribution && <span className="text-xs text-gray-500">theo {item.attribution.speaker}</span>}
                          </div>
                          <p className="mt-1">{item.sentence_raw}</p>
                          <p className="mt-1 text-xs text-gray-400">
                            {item.fact_id ?? '—'} · {item.source_ids.length} nguồn
                          </p>
                        </div>
                      ))}
                    </div>
                  ) : (
                    <p className="mt-2 text-sm text-gray-400">Không có nội dung.</p>
                  )}
                </section>
              ))}

              {script_plan.excluded.length > 0 && (
                <section className="mt-4 rounded-xl border border-amber-200 bg-amber-50 p-5 shadow-sm">
                  <h2 className="font-bold text-amber-800">Fact bị loại ({script_plan.excluded.length})</h2>
                  <div className="mt-2 divide-y divide-amber-100">
                    {script_plan.excluded.map((entry, index) => (
                      <div key={index} className="py-2 text-sm text-amber-800">
                        {entry.fact_id ?? '—'} · {entry.section} · {entry.reason}
                      </div>
                    ))}
                  </div>
                </section>
              )}

              <section className="mt-4 rounded-xl border border-gray-200 bg-white p-5 shadow-sm">
                <h2 className="font-bold text-gray-900">Constraints</h2>
                <ul className="mt-2 list-disc space-y-1 pl-5 text-sm text-gray-700">
                  {script_plan.constraints.map((constraint, index) => (
                    <li key={index}>{constraint}</li>
                  ))}
                </ul>
              </section>
            </>
          )}
        </>
      )}
    </main>
  )
}
