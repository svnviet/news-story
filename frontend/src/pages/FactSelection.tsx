import { useEffect, useMemo, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { ApiError, getClusterDetail, previewStoryPlan } from '../api'
import type { ClusterDetail, FactSheet, LegacyFact } from '../types'
import ActionButton from '../components/ActionButton'

type LoadState =
  | { kind: 'loading' }
  | { kind: 'error'; message: string }
  | { kind: 'ready'; data: ClusterDetail }

function allFactIds(factSheet: FactSheet): string[] {
  return [...factSheet.confirmed_facts, ...factSheet.single_source_facts].map((f) => f.fact_id)
}

// Same default as VideoPipeline.tsx's inline selector: only facts already
// in the current story_plan_preview start checked, not every fact.
function defaultSelected(factSheet: FactSheet, storyPlanPreview: unknown): Set<string> {
  const preview = storyPlanPreview as { facts?: Array<{ fact_id: string }> } | null | undefined
  const already = new Set((preview?.facts ?? []).map((f) => f.fact_id))
  return new Set(allFactIds(factSheet).filter((id) => already.has(id)))
}

function FactGroup({
  label,
  tone,
  facts,
  selected,
  onToggle,
}: {
  label: string
  tone: string
  facts: LegacyFact[]
  selected: Set<string>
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
  const [selected, setSelected] = useState<Set<string>>(new Set())

  useEffect(() => {
    let cancelled = false
    setState({ kind: 'loading' })
    getClusterDetail(clusterId)
      .then((data) => {
        if (cancelled) return
        setState({ kind: 'ready', data })
        if (data.fact_sheet) setSelected(defaultSelected(data.fact_sheet, data.video_job?.story_plan_preview))
      })
      .catch((err: unknown) => {
        if (!cancelled) setState({ kind: 'error', message: err instanceof ApiError ? err.message : 'Không tải được cluster.' })
      })
    return () => {
      cancelled = true
    }
  }, [clusterId])

  const factSheet = state.kind === 'ready' ? state.data.fact_sheet : null
  const selectedCount = selected.size
  const totalCount = useMemo(() => (factSheet ? allFactIds(factSheet).length : 0), [factSheet])

  function toggle(factId: string) {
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
      <h1 className="mt-3 text-2xl font-bold">Tạo fact chi tiết</h1>
      <p className="mt-1 break-all text-xs text-gray-500">Cluster: {clusterId}</p>

      {state.kind === 'loading' && <p className="mt-6 text-sm text-gray-500">Đang tải…</p>}
      {state.kind === 'error' && <p className="mt-6 text-sm text-red-600">{state.message}</p>}

      {state.kind === 'ready' && !factSheet && (
        <p className="mt-6 text-sm text-amber-600">Cluster chưa có Fact Sheet.</p>
      )}

      {state.kind === 'ready' && factSheet && (
        <>
          <div className="mt-4 flex flex-wrap items-center justify-between gap-3 rounded-lg border border-gray-200 bg-gray-50 px-3 py-2 text-xs text-gray-600">
            <span>Đã chọn {selectedCount}/{totalCount} fact.</span>
            <div className="flex gap-2">
              <button type="button" className="text-blue-700 hover:underline" onClick={() => setSelected(new Set(allFactIds(factSheet)))}>
                Chọn tất cả
              </button>
              <button type="button" className="text-blue-700 hover:underline" onClick={() => setSelected(new Set())}>
                Bỏ chọn tất cả
              </button>
            </div>
          </div>

          <div className="mt-4 space-y-4">
            <FactGroup label="Đã xác nhận" tone="text-green-700" facts={factSheet.confirmed_facts} selected={selected} onToggle={toggle} />
            <FactGroup label="Một nguồn" tone="text-amber-700" facts={factSheet.single_source_facts} selected={selected} onToggle={toggle} />
          </div>

          <ActionButton
            className="mt-4"
            label={state.data.video_job?.story_plan_preview ? 'Tạo lại Story với lựa chọn này' : 'Tạo Story với lựa chọn này'}
            pendingLabel="Đang build…"
            onRun={() =>
              previewStoryPlan(clusterId, [...selected], state.data.video_job?.template_id ?? undefined).then(() => {
                getClusterDetail(clusterId).then((data) => setState({ kind: 'ready', data }))
              })
            }
          />
        </>
      )}
    </main>
  )
}
