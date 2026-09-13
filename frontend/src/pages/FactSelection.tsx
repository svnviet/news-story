import { useEffect, useMemo, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { ApiError, generateScriptPlan, getClusterDetail, getFactSelection, listAutoPublishTemplates, previewStoryPlan, saveFactSelection } from '../api'
import type { AvailableTemplate, ClusterDetail, FactSheet, LegacyFact, ScriptPlan } from '../types'
import ActionButton from '../components/ActionButton'

type LoadState =
  | { kind: 'loading' }
  | { kind: 'error'; message: string }
  | { kind: 'ready'; data: ClusterDetail }

type SaveSelectionState =
  | { kind: 'idle' }
  | { kind: 'saving' }
  | { kind: 'saved' }
  | { kind: 'error'; message: string }

function allFactIds(factSheet: FactSheet): string[] {
  return [...factSheet.confirmed_facts, ...factSheet.single_source_facts].map((f) => f.fact_id)
}

// The rule-based ScriptPlanner is the pipeline's own confirmed recommendation
// for the given template (section limits, duration budget, main_event
// scoring, ...) -- default to exactly what it picked, not "everything" and
// not a stale story_plan_preview from a possibly different template.
function planSelectedFactIds(plan: ScriptPlan): Set<string> {
  const ids = new Set<string>()
  for (const section of plan.sections) {
    for (const item of section.items) {
      if (item.fact_id) ids.add(item.fact_id)
    }
  }
  return ids
}

function exclusionReasons(plan: ScriptPlan): Map<string, string> {
  const reasons = new Map<string, string>()
  for (const entry of plan.excluded) {
    if (entry.fact_id && !reasons.has(entry.fact_id)) reasons.set(entry.fact_id, entry.reason)
  }
  return reasons
}

function TemplatePicker({ templateId, onChange }: { templateId: string; onChange: (templateId: string) => void }) {
  const [templates, setTemplates] = useState<AvailableTemplate[] | null>(null)

  useEffect(() => {
    listAutoPublishTemplates().then(setTemplates).catch(() => setTemplates([]))
  }, [])

  if (!templates || templates.length <= 1) return null

  return (
    <select
      className="rounded-lg border border-gray-300 px-3 py-2 text-sm"
      value={templateId}
      onChange={(e) => onChange(e.target.value)}
    >
      {templates.map((template) => (
        <option key={template.template_id} value={template.template_id}>
          {template.name}
        </option>
      ))}
    </select>
  )
}

function FactGroup({
  label,
  tone,
  facts,
  selected,
  reasons,
  onToggle,
}: {
  label: string
  tone: string
  facts: LegacyFact[]
  selected: Set<string>
  reasons: Map<string, string>
  onToggle: (factId: string) => void
}) {
  if (facts.length === 0) return null
  return (
    <section className="rounded-xl border border-gray-200 bg-white p-4 shadow-sm">
      <h2 className={`text-xs font-semibold uppercase ${tone}`}>{label} ({facts.length})</h2>
      <div className="mt-2 divide-y divide-gray-100">
        {facts.map((fact) => (
          <label key={fact.fact_id} className="flex items-start gap-3 py-2 text-sm hover:bg-gray-50">
            <input
              type="checkbox"
              className="mt-1"
              checked={selected.has(fact.fact_id)}
              onChange={() => onToggle(fact.fact_id)}
            />
            <span className={selected.has(fact.fact_id) ? 'text-gray-900' : 'text-gray-400 line-through'}>
              {fact.sentence}
              {typeof fact.independent_source_count === 'number' && (
                <span className="ml-2 text-[11px] font-normal text-gray-400">
                  ({fact.independent_source_count} nguồn)
                </span>
              )}
              {!selected.has(fact.fact_id) && reasons.has(fact.fact_id) && (
                <span className="ml-2 text-[11px] font-normal text-amber-600 no-underline">
                  — pipeline loại: {reasons.get(fact.fact_id)}
                </span>
              )}
            </span>
          </label>
        ))}
      </div>
    </section>
  )
}

export default function FactSelection() {
  const { clusterId = '' } = useParams()
  const [state, setState] = useState<LoadState>({ kind: 'loading' })
  const [templateId, setTemplateId] = useState('short-news')
  const [templateInitialized, setTemplateInitialized] = useState(false)
  const [plan, setPlan] = useState<ScriptPlan | null>(null)
  const [planError, setPlanError] = useState<string | null>(null)
  const [selected, setSelected] = useState<Set<string>>(new Set())
  // One-shot: restore the previously saved fact selection on first load
  // instead of clobbering it with the pipeline's default recommendation
  // (see the effect below) -- a manual pick the editor already saved
  // should survive reopening this page, same as templateId already does.
  const [selectionRestored, setSelectionRestored] = useState(false)
  const [saveSelectionState, setSaveSelectionState] = useState<SaveSelectionState>({ kind: 'idle' })

  useEffect(() => {
    let cancelled = false
    setState({ kind: 'loading' })
    getClusterDetail(clusterId)
      .then((data) => {
        if (cancelled) return
        setState({ kind: 'ready', data })
        if (!templateInitialized) {
          setTemplateId(data.video_job?.template_id ?? 'short-news')
          setTemplateInitialized(true)
        }
      })
      .catch((err: unknown) => {
        if (!cancelled) setState({ kind: 'error', message: err instanceof ApiError ? err.message : 'Không tải được cluster.' })
      })
    return () => {
      cancelled = true
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps -- templateInitialized is a one-shot guard, not a real dependency
  }, [clusterId])

  const factSheet = state.kind === 'ready' ? state.data.fact_sheet : null

  // Rebuild the pipeline's rule-based recommendation whenever the template
  // changes -- different templates have different section limits/duration
  // budgets, so which facts the rules actually keep genuinely differs.
  // Selection priority when a template loads: 1) a fact-selection explicitly
  // saved for this exact (cluster, template) pair -- see "Lưu lựa chọn"
  // below; 2) on first load only, whatever the last *submitted* story used
  // (selectionRestored guard); 3) the pipeline's own recommendation.
  useEffect(() => {
    if (!factSheet || !templateInitialized) return
    let cancelled = false
    setPlanError(null)
    setSaveSelectionState({ kind: 'idle' })
    Promise.all([
      generateScriptPlan(clusterId, templateId),
      getFactSelection(clusterId, templateId).catch(() => null),
    ])
      .then(([generatedPlan, savedSelection]) => {
        if (cancelled) return
        setPlan(generatedPlan)
        if (savedSelection && savedSelection.fact_ids.length > 0) {
          setSelected(new Set(savedSelection.fact_ids))
        } else if (!selectionRestored) {
          const savedFacts = (state.kind === 'ready' ? state.data.video_job?.story_plan_preview?.story_plan.facts : undefined) ?? []
          setSelected(savedFacts.length > 0 ? new Set(savedFacts.map((fact) => fact.fact_id)) : planSelectedFactIds(generatedPlan))
        } else {
          setSelected(planSelectedFactIds(generatedPlan))
        }
        setSelectionRestored(true)
      })
      .catch((err: unknown) => {
        if (!cancelled) setPlanError(err instanceof ApiError ? err.message : 'Không lấy được đề xuất từ pipeline.')
      })
    return () => {
      cancelled = true
    }
  }, [clusterId, templateId, templateInitialized, factSheet?.revision])

  const reasons = useMemo(() => (plan ? exclusionReasons(plan) : new Map<string, string>()), [plan])
  const selectedCount = selected.size
  const totalCount = useMemo(() => (factSheet ? allFactIds(factSheet).length : 0), [factSheet])

  function toggle(factId: string) {
    setSaveSelectionState({ kind: 'idle' })
    setSelected((prev) => {
      const next = new Set(prev)
      if (next.has(factId)) next.delete(factId)
      else next.add(factId)
      return next
    })
  }

  return (
    <main className="mx-auto max-w-4xl p-4 md:p-8">
      <Link className="text-sm text-blue-700 hover:underline" to={`/clusters/${clusterId}`}>← Cluster detail</Link>
      <h1 className="mt-3 text-2xl font-bold">Tạo story chi tiết</h1>
      <p className="mt-1 break-all text-xs text-gray-500">Cluster: {clusterId}</p>

      {state.kind === 'loading' && <p className="mt-6 text-sm text-gray-500">Đang tải…</p>}
      {state.kind === 'error' && <p className="mt-6 text-sm text-red-600">{state.message}</p>}

      {state.kind === 'ready' && !factSheet && (
        <p className="mt-6 text-sm text-amber-600">Cluster chưa có Fact Sheet.</p>
      )}

      {state.kind === 'ready' && factSheet && (
        <>
          <div className="mt-4 flex flex-wrap items-center justify-between gap-3 rounded-lg border border-gray-200 bg-gray-50 px-3 py-2 text-xs text-gray-600">
            <div className="flex items-center gap-2">
              <span>Định dạng:</span>
              <TemplatePicker templateId={templateId} onChange={setTemplateId} />
            </div>
            <span>Đã chọn {selectedCount}/{totalCount} fact — mặc định theo đúng lựa chọn của pipeline (ScriptPlanner) cho định dạng này.</span>
            <div className="flex gap-2">
              <button type="button" className="text-blue-700 hover:underline" onClick={() => { setSaveSelectionState({ kind: 'idle' }); setSelected(new Set(allFactIds(factSheet))) }}>
                Chọn tất cả
              </button>
              <button
                type="button"
                className="text-blue-700 hover:underline"
                onClick={() => { if (plan) { setSaveSelectionState({ kind: 'idle' }); setSelected(planSelectedFactIds(plan)) } }}
                disabled={!plan}
              >
                Về đề xuất của pipeline
              </button>
              <button type="button" className="text-blue-700 hover:underline" onClick={() => { setSaveSelectionState({ kind: 'idle' }); setSelected(new Set()) }}>
                Bỏ chọn tất cả
              </button>
            </div>
          </div>
          {planError && <p className="mt-2 text-xs text-red-600">{planError}</p>}

          <div className="mt-4 space-y-4">
            <FactGroup label="Đã xác nhận" tone="text-green-700" facts={factSheet.confirmed_facts} selected={selected} reasons={reasons} onToggle={toggle} />
            <FactGroup label="Một nguồn" tone="text-amber-700" facts={factSheet.single_source_facts} selected={selected} reasons={reasons} onToggle={toggle} />
          </div>

          <div className="mt-4 flex flex-wrap items-center gap-3">
            <ActionButton
              label="Lưu lựa chọn"
              pendingLabel="Đang lưu…"
              onRun={() => {
                setSaveSelectionState({ kind: 'saving' })
                return saveFactSelection(clusterId, templateId, [...selected])
                  .then(() => setSaveSelectionState({ kind: 'saved' }))
                  .catch((err: unknown) => {
                    setSaveSelectionState({ kind: 'error', message: err instanceof ApiError ? err.message : 'Không lưu được lựa chọn.' })
                  })
              }}
            />
            {saveSelectionState.kind === 'saved' && <span className="text-xs text-green-700">Đã lưu ✓</span>}
            {saveSelectionState.kind === 'error' && <span className="text-xs text-red-600">{saveSelectionState.message}</span>}
            <span className="text-xs text-gray-400">Lưu riêng lựa chọn fact cho định dạng "{templateId}" -- không tự tạo story.</span>
          </div>

          <ActionButton
            className="mt-3"
            label={state.data.video_job?.story_plan_preview ? 'Tạo lại Story với lựa chọn này' : 'Tạo Story với lựa chọn này'}
            pendingLabel="Đang build…"
            onRun={() =>
              previewStoryPlan(clusterId, [...selected], templateId).then(() => {
                getClusterDetail(clusterId).then((data) => setState({ kind: 'ready', data }))
              })
            }
          />
        </>
      )}
    </main>
  )
}
