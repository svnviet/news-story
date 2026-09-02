import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { ApiError, getGoogleTrendsReview } from '../api'
import type { GoogleTrendReviewResponse } from '../types'

const FLAG_LABELS: Record<string, string> = {
  LOW_MATCH_CONFIDENCE: 'Match thấp',
  HIGH_RANKING_IMPACT: 'Impact lớn',
  TREND_MATCHES_MANY_CLUSTERS: 'Trend quá rộng',
  RANKING_NOT_RECALCULATED: 'Chưa tính lại ranking',
}

function score(value: number) {
  return Number(value || 0).toFixed(1)
}

export default function GoogleTrendsReview() {
  const [data, setData] = useState<GoogleTrendReviewResponse | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [reviewOnly, setReviewOnly] = useState(false)
  const [minImpact, setMinImpact] = useState(0)

  useEffect(() => {
    let cancelled = false
    setError(null)
    getGoogleTrendsReview({ review_only: reviewOnly, min_abs_impact: minImpact })
      .then((result) => { if (!cancelled) setData(result) })
      .catch((err: unknown) => {
        if (!cancelled) setError(err instanceof ApiError ? err.message : 'Không tải được Google Trends review.')
      })
    return () => { cancelled = true }
  }, [reviewOnly, minImpact])

  return (
    <main className="mx-auto max-w-[1600px] px-4 py-6">
      <div className="mb-6 flex flex-wrap items-start justify-between gap-4">
        <div>
          <p className="text-xs font-semibold uppercase tracking-wider text-blue-600">Tin360 Editorial</p>
          <h1 className="text-2xl font-bold text-gray-900">Google Trends impact review</h1>
          <p className="mt-1 text-sm text-gray-500">So sánh organic score, Google signal và final ranking cho từng mapping trend–cluster.</p>
        </div>
        <Link to="/" className="text-sm text-blue-600 hover:underline">← Dashboard</Link>
      </div>

      {error && <div className="mb-4 rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-700">{error}</div>}

      {data && (
        <>
          <section className="mb-6 grid grid-cols-2 gap-3 md:grid-cols-3 lg:grid-cols-6">
            {[
              ['Mappings', data.summary.matches],
              ['Google trends', data.summary.trends],
              ['Clusters', data.summary.clusters],
              ['Membership có hỗ trợ', data.summary.assisted_memberships],
              ['Impact TB', data.summary.average_abs_impact],
              ['Được đẩy lên trending', data.summary.promoted_to_trending],
            ].map(([label, value]) => (
              <div key={String(label)} className="rounded-xl border border-gray-200 bg-white p-4 shadow-sm">
                <p className="text-xs font-semibold uppercase text-gray-400">{label}</p>
                <p className="mt-1 text-2xl font-bold text-gray-900">{value}</p>
              </div>
            ))}
          </section>

          <section className="mb-4 flex flex-wrap items-center gap-4 rounded-xl border border-gray-200 bg-white p-4 shadow-sm">
            <label className="flex items-center gap-2 text-sm text-gray-700">
              <input type="checkbox" checked={reviewOnly} onChange={(event) => setReviewOnly(event.target.checked)} />
              Chỉ hiện row cần review
            </label>
            <label className="flex items-center gap-2 text-sm text-gray-700">
              Impact tối thiểu
              <select value={minImpact} onChange={(event) => setMinImpact(Number(event.target.value))} className="rounded-lg border border-gray-300 px-2 py-1">
                <option value={0}>Tất cả</option><option value={3}>≥ 3</option><option value={5}>≥ 5</option><option value={10}>≥ 10</option>
              </select>
            </label>
          </section>

          <div className="overflow-x-auto rounded-xl border border-gray-200 bg-white shadow-sm">
            <table className="min-w-full text-sm">
              <thead className="bg-gray-50 text-left text-xs uppercase text-gray-500">
                <tr><th className="px-3 py-3">Trend / cluster</th><th className="px-3 py-3 text-right">Traffic</th><th className="px-3 py-3 text-right">Match</th><th className="px-3 py-3 text-right">Organic</th><th className="px-3 py-3 text-right">Google</th><th className="px-3 py-3 text-right">Final</th><th className="px-3 py-3 text-right">Impact</th><th className="px-3 py-3">Review</th></tr>
              </thead>
              <tbody className="divide-y divide-gray-100">
                {data.rows.map((row) => (
                  <tr key={`${row.trend_id}:${row.cluster_id}`} className="align-top hover:bg-gray-50">
                    <td className="max-w-xl px-3 py-3">
                      <a href={row.google_trends_url} target="_blank" rel="noreferrer" className="font-semibold text-blue-700 hover:underline">{row.keyword} ↗</a>
                      <Link to={`/clusters/${encodeURIComponent(row.cluster_id)}`} className="mt-1 block text-gray-900 hover:underline">{row.cluster_title}</Link>
                      <p className="mt-1 text-xs text-gray-400">{row.article_count} bài · {row.clusters_for_trend} cluster/trend · {row.assisted_membership_count} membership hỗ trợ</p>
                      {row.matched_terms.length > 0 && <p className="mt-1 text-xs text-gray-500">Matched: {row.matched_terms.join(', ')}</p>}
                    </td>
                    <td className="px-3 py-3 text-right font-mono">{row.traffic_value.toLocaleString('vi-VN')}</td>
                    <td className="px-3 py-3 text-right font-mono">{score(row.match_score * 100)}%</td>
                    <td className="px-3 py-3 text-right font-mono">{score(row.organic_score)}</td>
                    <td className="px-3 py-3 text-right font-mono">{score(row.google_score)}</td>
                    <td className="px-3 py-3 text-right font-mono font-semibold">{score(row.final_score)}</td>
                    <td className={`px-3 py-3 text-right font-mono font-semibold ${row.ranking_impact > 0 ? 'text-green-700' : row.ranking_impact < 0 ? 'text-red-700' : 'text-gray-400'}`}>{row.ranking_impact > 0 ? '+' : ''}{score(row.ranking_impact)}</td>
                    <td className="px-3 py-3">
                      <div className="flex max-w-xs flex-wrap gap-1">{row.review_flags.map((flag) => <span key={flag} className="rounded-full bg-amber-50 px-2 py-1 text-[11px] font-semibold text-amber-700">{FLAG_LABELS[flag] ?? flag}</span>)}</div>
                    </td>
                  </tr>
                ))}
                {data.rows.length === 0 && <tr><td colSpan={8} className="px-4 py-10 text-center text-gray-400">Không có mapping phù hợp bộ lọc.</td></tr>}
              </tbody>
            </table>
          </div>
        </>
      )}
      {!data && !error && <p className="text-sm text-gray-500">Đang tải dữ liệu review…</p>}
    </main>
  )
}
