import { useCallback, useEffect, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { generateStoryStructurePreview, getScriptPlan, getStoryStructurePreview } from '../api'
import type { ScriptPlan, StoryStructurePreview } from '../types'
import ActionButton from '../components/ActionButton'
import StatusBadge from '../components/StatusBadge'

const STATUS_TONE: Record<string, 'green' | 'amber' | 'red' | 'blue' | 'gray'> = {
  READY_FOR_WRITER: 'green',
  NEEDS_REVIEW: 'amber',
  INSUFFICIENT: 'red',
  ERROR: 'red',
}

const CERTAINTY_TONE: Record<string, 'green' | 'amber' | 'red' | 'blue' | 'gray'> = {
  corroborated: 'green',
  single_source: 'blue',
  attributed: 'blue',
  disputed: 'red',
  uncertain: 'amber',
}

const ROLE_LABELS: Record<string, string> = {
  problem: 'Problem',
  action: 'Action',
  impact: 'Impact',
  latest_development: 'Latest development',
  timeline: 'Timeline',
  context: 'Context',
  headline_fact: 'Headline fact',
  significance: 'Significance',
  core_event: 'Core event',
  supporting_details: 'Supporting details',
}

export default function StoryStructureReview() {
  const { clusterId = '' } = useParams()
  const [scriptPlan, setScriptPlan] = useState<ScriptPlan | null | 'loading'>('loading')
  const [preview, setPreview] = useState<StoryStructurePreview | null | 'loading'>('loading')

  const load = useCallback(() => {
    getScriptPlan(clusterId)
      .then(setScriptPlan)
      .catch(() => setScriptPlan(null))
    getStoryStructurePreview(clusterId)
      .then(setPreview)
      .catch(() => setPreview(null))
  }, [clusterId])

  useEffect(() => {
    load()
  }, [load])

  return (
    <main className="mx-auto max-w-6xl px-4 py-6">
      <Link to={`/clusters/${clusterId}`} className="text-sm text-gray-500 hover:text-red-600">← Quay lại cluster</Link>

      <header className="mt-4 rounded-xl border border-purple-200 bg-purple-50 p-5">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <p className="text-xs font-semibold uppercase tracking-wide text-purple-700">Shadow pipeline · review-only</p>
            <h1 className="mt-1 text-xl font-bold text-gray-900">So sánh Editorial Plan: hiện tại vs Story Structure (đề xuất)</h1>
            <p className="mt-2 max-w-3xl text-sm text-gray-600">
              Trang này chỉ đọc. Pipeline mới chạy song song, ghi vào bảng riêng — không ảnh hưởng ScriptPlan production ở bên trái, cũng không có gì trong luồng tạo video đọc từ đây.
            </p>
          </div>
          <ActionButton
            label={preview && preview !== 'loading' ? 'Tạo lại bản xem trước' : 'Tạo bản xem trước'}
            pendingLabel="Đang phân tích…"
            onRun={() => generateStoryStructurePreview(clusterId).then(setPreview)}
          />
        </div>
      </header>

      <div className="mt-4 grid gap-4 lg:grid-cols-2">
        {/* LEFT: current production ScriptPlan */}
        <section className="rounded-xl border border-gray-200 bg-white p-5 shadow-sm">
          <div className="flex items-center justify-between">
            <h2 className="font-bold text-gray-900">Hiện tại (production)</h2>
            <span className="rounded-full border border-emerald-300 bg-emerald-50 px-2 py-0.5 text-[10px] font-semibold uppercase text-emerald-700">Không đổi</span>
          </div>
          {scriptPlan === 'loading' && <p className="mt-4 text-sm text-gray-400">Đang tải…</p>}
          {scriptPlan === null && <p className="mt-4 text-sm text-gray-400">Chưa có Editorial Plan cho cluster này.</p>}
          {scriptPlan && scriptPlan !== 'loading' && (
            <>
              <div className="mt-3 flex flex-wrap items-center gap-2 text-xs">
                <StatusBadge label={scriptPlan.status} tone={STATUS_TONE[scriptPlan.status] ?? 'gray'} />
                <span className="text-gray-500">template {scriptPlan.template_id}</span>
              </div>
              <div className="mt-3 divide-y divide-gray-100">
                {scriptPlan.sections.map((section) => (
                  <div key={section.section} className="py-2">
                    <p className="text-xs font-semibold uppercase text-gray-500">{section.section}</p>
                    {section.items.map((item, index) => (
                      <div key={item.fact_id ?? index} className="mt-1 flex items-start gap-2 text-sm">
                        <StatusBadge label={item.certainty} tone={CERTAINTY_TONE[item.certainty] ?? 'gray'} />
                        <p>{item.sentence_raw}</p>
                      </div>
                    ))}
                  </div>
                ))}
              </div>
            </>
          )}
        </section>

        {/* RIGHT: new shadow pipeline preview */}
        <section className="rounded-xl border border-purple-200 bg-white p-5 shadow-sm">
          <div className="flex items-center justify-between">
            <h2 className="font-bold text-gray-900">Story Structure (đề xuất)</h2>
            <span className="rounded-full border border-purple-300 bg-purple-50 px-2 py-0.5 text-[10px] font-semibold uppercase text-purple-700">Mới · Shadow</span>
          </div>

          {preview === 'loading' && <p className="mt-4 text-sm text-gray-400">Đang tải…</p>}
          {preview === null && (
            <p className="mt-4 text-sm text-gray-400">Chưa có bản xem trước — bấm "Tạo bản xem trước" ở trên.</p>
          )}
          {preview && preview !== 'loading' && (
            <>
              <div className="mt-3 flex flex-wrap items-center gap-2 text-xs">
                <StatusBadge label={preview.status} tone={STATUS_TONE[preview.status] ?? 'gray'} />
                {preview.selected_structure && <span className="font-medium text-gray-700">{preview.selected_structure.name}</span>}
              </div>

              {preview.status === 'ERROR' && (
                <p className="mt-3 rounded-lg bg-red-50 p-3 text-sm text-red-700">{preview.error}</p>
              )}

              {preview.content_analysis && (
                <div className="mt-3 flex flex-wrap gap-2 text-[11px]">
                  <span className={`rounded px-2 py-0.5 ${preview.content_analysis.has_action ? 'bg-blue-50 text-blue-700' : 'bg-gray-50 text-gray-400'}`}>action</span>
                  <span className={`rounded px-2 py-0.5 ${preview.content_analysis.has_consequence ? 'bg-blue-50 text-blue-700' : 'bg-gray-50 text-gray-400'}`}>consequence</span>
                  <span className={`rounded px-2 py-0.5 ${preview.content_analysis.has_conflict ? 'bg-blue-50 text-blue-700' : 'bg-gray-50 text-gray-400'}`}>conflict</span>
                  <span className={`rounded px-2 py-0.5 ${preview.content_analysis.has_timeline ? 'bg-blue-50 text-blue-700' : 'bg-gray-50 text-gray-400'}`}>timeline</span>
                  <span className="rounded bg-gray-50 px-2 py-0.5 text-gray-500">{preview.content_analysis.eligible_fact_count} fact đạt content-value</span>
                </div>
              )}

              {preview.candidate_structures.length > 0 && (
                <div className="mt-3">
                  <p className="text-xs font-semibold uppercase text-gray-500">Candidate structures</p>
                  <div className="mt-1 flex flex-wrap gap-2">
                    {preview.candidate_structures.map((s) => (
                      <span
                        key={s.id}
                        className={`rounded-full border px-2 py-0.5 text-[11px] ${
                          preview.selected_structure?.id === s.id
                            ? 'border-purple-400 bg-purple-100 font-semibold text-purple-800'
                            : 'border-gray-200 bg-gray-50 text-gray-500'
                        }`}
                      >
                        {s.name}{s.is_fallback ? ' (fallback)' : ''}
                      </span>
                    ))}
                  </div>
                </div>
              )}

              <div className="mt-3 divide-y divide-gray-100">
                {Object.entries(preview.roles).map(([roleId, value]) => {
                  const items = Array.isArray(value) ? value : [value]
                  if (items.length === 0) return null
                  return (
                    <div key={roleId} className="py-2">
                      <p className="text-xs font-semibold uppercase text-purple-700">{ROLE_LABELS[roleId] ?? roleId}</p>
                      {items.map((item, index) => (
                        <div key={item.fact_id ?? index} className="mt-1 flex items-start gap-2 text-sm">
                          <StatusBadge label={item.certainty} tone={CERTAINTY_TONE[item.certainty] ?? 'gray'} />
                          <p>{item.sentence_raw}</p>
                        </div>
                      ))}
                    </div>
                  )
                })}
              </div>

              {preview.duration && (
                <div className={`mt-3 rounded-lg p-3 text-xs ${preview.duration.exceeds_max ? 'bg-amber-50 text-amber-800' : 'bg-gray-50 text-gray-500'}`}>
                  <p className="font-semibold">
                    Ước tính {preview.duration.estimated_seconds}s (gợi ý {preview.duration.preferred_seconds}s, tối đa khuyến nghị {preview.duration.max_seconds}s)
                  </p>
                  {preview.duration.exceeds_max && (
                    <p className="mt-1">
                      Vượt thời lượng gợi ý — nhưng <strong>không có fact nào bị cắt</strong>: giữ đủ nội dung để câu chuyện mạch lạc quan trọng hơn vừa khít thời lượng. Writer/Vimo AI sẽ tự cân đối nhịp đọc.
                    </p>
                  )}
                </div>
              )}
            </>
          )}
        </section>
      </div>
    </main>
  )
}
