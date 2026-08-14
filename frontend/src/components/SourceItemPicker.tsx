import { useEffect, useState } from 'react'
import { addMembership, ApiError, searchSourceItems } from '../api'
import type { SourceItemSearchResult } from '../types'
import ActionButton from './ActionButton'

export default function SourceItemPicker({ clusterId, onAdded }: { clusterId: string; onAdded: () => void }) {
  const [query, setQuery] = useState('')
  const [results, setResults] = useState<SourceItemSearchResult[]>([])
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    if (!query.trim()) {
      setResults([])
      return
    }
    const timer = window.setTimeout(() => {
      searchSourceItems(query, clusterId)
        .then(setResults)
        .catch((err: unknown) => setError(err instanceof ApiError ? err.message : 'Không tìm được bài viết.'))
    }, 300)
    return () => window.clearTimeout(timer)
  }, [query, clusterId])

  return (
    <div>
      <input
        type="text"
        value={query}
        onChange={(e) => setQuery(e.target.value)}
        placeholder="Tìm bài viết theo tiêu đề…"
        className="w-full rounded-lg border border-gray-300 px-3 py-1.5 text-sm"
      />
      {error && <p className="mt-1 text-[11px] text-red-600">{error}</p>}
      {results.length > 0 && (
        <div className="mt-2 divide-y divide-gray-100 rounded-lg border border-gray-200">
          {results.map((item) => (
            <div key={item._id} className="flex items-center justify-between gap-2 p-2 text-sm">
              <div className="min-w-0">
                <p className="truncate" title={item.title_raw}>{item.title_raw}</p>
                <p className="text-xs text-gray-400">
                  {item.source_id} · {item.published_at ? new Date(item.published_at).toLocaleString('vi-VN') : '—'}
                  {item.current_cluster_id && ` · đang ở cluster ${item.current_cluster_id}`}
                </p>
              </div>
              <ActionButton
                className="w-28 shrink-0"
                label="Thêm"
                pendingLabel="Đang thêm…"
                onRun={() => addMembership(clusterId, item._id).then(() => { setQuery(''); setResults([]); onAdded() })}
              />
            </div>
          ))}
        </div>
      )}
    </div>
  )
}
