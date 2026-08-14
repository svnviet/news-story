import { useEffect, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { ApiError, getClusterDetail } from '../api'
import type { ClusterDetail as ClusterDetailData } from '../types'
import StatusBadge from '../components/StatusBadge'

type LoadState =
  | { kind: 'loading' }
  | { kind: 'error'; message: string }
  | { kind: 'ready'; data: ClusterDetailData }

const LAYER_TITLES: Record<string, string> = {
  'fact-sheet': '2. Fact Sheet — LLM-backed fact extraction',
  script: '3. Script — Kịch bản & validation',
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

  useEffect(() => {
    setState({ kind: 'loading' })
    getClusterDetail(clusterId)
      .then((data) => setState({ kind: 'ready', data }))
      .catch((err: unknown) => setState({ kind: 'error', message: err instanceof ApiError ? err.message : 'Không tải được dữ liệu.' }))
  }, [clusterId])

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

  const { cluster, fact_sheet, script } = state.data

  return (
    <main className="mx-auto max-w-5xl px-4 py-6">
      <Link to={`/clusters/${clusterId}`} className="text-sm text-gray-500 hover:text-red-600">← {cluster.canonical_title}</Link>
      <h1 className="mt-2 text-2xl font-bold text-gray-900">{LAYER_TITLES[layer] ?? `Layer: ${layer}`}</h1>
      <CodeLayerPanel layer={layer} />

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
