import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { ApiError, getTrafficStats } from '../api'
import type { TrafficStats } from '../types'
import StatTile from '../components/StatTile'

type LoadState =
  | { kind: 'loading' }
  | { kind: 'error'; message: string }
  | { kind: 'ready'; data: TrafficStats }

// 0 = everything recorded so far (backend: days=0).
const RANGES = [1, 7, 14, 30, 90, 0]

// Labels for the page-request classes news-collection's web/traffic.py assigns.
const HIT_LABELS: Record<string, string> = {
  browser: 'Trình duyệt (chưa tách người/bot)',
  search_bot_verified: 'Bot tìm kiếm đã xác thực (Googlebot, Bingbot…)',
  search_bot_fake: 'Giả mạo bot tìm kiếm',
  search_bot_unverified: 'Bot tìm kiếm không xác thực được',
  ai_crawler: 'Crawler AI',
  social_preview: 'Xem trước mạng xã hội',
  bot: 'Bot / công cụ khác',
  empty: 'Không có user-agent',
}

function formatDateTime(value?: string | null): string {
  if (!value) return '—'
  return new Date(value).toLocaleString('vi-VN', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' })
}

function Breakdown({ title, counts, labels }: { title: string; counts: Record<string, number>; labels?: Record<string, string> }) {
  const entries = Object.entries(counts).sort((a, b) => b[1] - a[1])
  return (
    <section className="rounded-xl border border-gray-200 bg-white p-4 shadow-sm">
      <h2 className="mb-3 text-sm font-semibold text-gray-700">{title}</h2>
      {entries.length === 0 ? (
        <p className="text-xs text-gray-400">Chưa có dữ liệu.</p>
      ) : (
        <ul className="space-y-1.5">
          {entries.map(([key, count]) => (
            <li key={key} className="flex items-center justify-between gap-3 text-sm">
              <span className="text-gray-600">{labels?.[key] ?? key}</span>
              <span className="font-semibold text-gray-900">{count}</span>
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}

function PathTable({ title, rows, valueLabel }: { title: string; rows: { path: string; value: number }[]; valueLabel: string }) {
  return (
    <section className="rounded-xl border border-gray-200 bg-white p-4 shadow-sm">
      <h2 className="mb-3 text-sm font-semibold text-gray-700">{title}</h2>
      {rows.length === 0 ? (
        <p className="text-xs text-gray-400">Chưa có dữ liệu.</p>
      ) : (
        <table className="w-full text-sm">
          <thead>
            <tr className="text-left text-xs text-gray-400">
              <th className="pb-1 font-normal">Trang</th>
              <th className="pb-1 text-right font-normal">{valueLabel}</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <tr key={row.path} className="border-t border-gray-100">
                <td className="max-w-[28rem] truncate py-1 pr-3 text-gray-600" title={row.path}>{row.path}</td>
                <td className="py-1 text-right font-semibold text-gray-900">{row.value}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  )
}

export default function TrafficStats() {
  const [days, setDays] = useState(7)
  const [state, setState] = useState<LoadState>({ kind: 'loading' })

  useEffect(() => {
    setState({ kind: 'loading' })
    getTrafficStats(days)
      .then((data) => setState({ kind: 'ready', data }))
      .catch((err: unknown) =>
        setState({ kind: 'error', message: err instanceof ApiError ? err.message : 'Không tải được thống kê truy cập.' }),
      )
  }, [days])

  const data = state.kind === 'ready' ? state.data : null
  const maxDaily = data ? Math.max(1, ...data.daily.map((d) => d.human_visitors + d.unengaged_visitors + d.bot_visitors)) : 1

  return (
    <main className="mx-auto max-w-[1400px] px-4 py-6">
      <div className="mb-6 flex items-center justify-between">
        <div>
          <Link to="/" className="text-sm text-gray-500 hover:text-red-600">← Quay lại dashboard</Link>
          <h1 className="mt-2 text-2xl font-bold text-gray-900">Lượt truy cập</h1>
          <p className="mt-1 text-sm text-gray-500">
            Người đọc thật và bot trên vimob.sbs, cùng hoạt động crawl của Google -- xem services/traffic_stats_service.py (backend).
          </p>
        </div>
        <div className="text-right">
          <div className="flex gap-1">
            {RANGES.map((range) => (
              <button
                key={range}
                onClick={() => setDays(range)}
                className={`rounded-lg border px-3 py-1.5 text-sm font-medium ${
                  days === range ? 'border-red-600 bg-red-600 text-white' : 'border-gray-300 bg-white text-gray-700 hover:bg-gray-50'
                }`}
              >
                {range === 0 ? 'Tất cả' : range === 1 ? 'Hôm nay' : `${range} ngày`}
              </button>
            ))}
          </div>
          {data && <p className="mt-1 text-xs text-gray-400">Cập nhật lúc {formatDateTime(data.generated_at)}</p>}
        </div>
      </div>

      {state.kind === 'loading' && <p className="rounded-xl border border-gray-200 bg-white p-8 text-center text-sm text-gray-500">Đang tải…</p>}
      {state.kind === 'error' && (
        <p className="rounded-xl border border-red-200 bg-red-50 p-8 text-center text-sm text-red-700">{state.message}</p>
      )}

      {data && (
        <>
          <div className="mb-6 grid grid-cols-2 gap-4 sm:grid-cols-3 lg:grid-cols-6">
            <StatTile label="Người đọc thật" value={data.visitors.human} tone="text-green-600" />
            <StatTile label="Lượt xem của người thật" value={data.human_pageviews} tone="text-green-600" />
            <StatTile label="Chưa tương tác" value={data.visitors.unengaged} tone="text-amber-600" />
            <StatTile label="Bot chạy JavaScript" value={data.visitors.bot} tone="text-red-600" />
            <StatTile label="Googlebot xác thực (lượt)" value={data.google.verified_hits} tone="text-blue-600" />
            <StatTile label="Người đến từ Google" value={data.google.organic_human_visitors} tone="text-blue-600" />
          </div>

          <section className="mb-6 rounded-xl border border-gray-200 bg-white p-4 shadow-sm">
            <h2 className="mb-3 text-sm font-semibold text-gray-700">
              Khách theo ngày{data.all_time ? ` (toàn bộ ${data.days} ngày, từ ${data.daily[0]?.day ?? ""})` : ''}
            </h2>
            <div className="mb-2 flex gap-4 text-xs text-gray-500">
              <span><span className="mr-1 inline-block h-2 w-2 rounded-full bg-green-500" />Người thật</span>
              <span><span className="mr-1 inline-block h-2 w-2 rounded-full bg-amber-400" />Chưa tương tác</span>
              <span><span className="mr-1 inline-block h-2 w-2 rounded-full bg-red-500" />Bot</span>
            </div>
            <ul className="max-h-96 space-y-1 overflow-y-auto pr-1">
              {data.daily.map((d) => (
                <li key={d.day} className="flex items-center gap-3 text-xs">
                  <span className="w-20 shrink-0 text-gray-500">{data.days > 120 ? d.day : d.day.slice(5)}</span>
                  <div className="flex h-3 flex-1 overflow-hidden rounded bg-gray-100">
                    <div className="bg-green-500" style={{ width: `${(d.human_visitors / maxDaily) * 100}%` }} />
                    <div className="bg-amber-400" style={{ width: `${(d.unengaged_visitors / maxDaily) * 100}%` }} />
                    <div className="bg-red-500" style={{ width: `${(d.bot_visitors / maxDaily) * 100}%` }} />
                  </div>
                  <span className="w-28 shrink-0 text-right text-gray-600">
                    {d.human_visitors} / {d.unengaged_visitors} / {d.bot_visitors}
                  </span>
                </li>
              ))}
            </ul>
          </section>

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
            <Breakdown title="Mọi lượt tải trang theo loại (kể cả bot)" counts={data.hits_by_class} labels={HIT_LABELS} />
            <Breakdown title="Nguồn giới thiệu (người thật)" counts={data.referrers} />
            <Breakdown title="Quốc gia (người thật)" counts={data.countries} />
            <section className="rounded-xl border border-gray-200 bg-white p-4 shadow-sm">
              <h2 className="mb-3 text-sm font-semibold text-gray-700">Mức độ đọc (người thật)</h2>
              <p className="text-sm text-gray-600">Thời gian trên trang trung bình: <b className="text-gray-900">{data.avg_active_seconds}s</b></p>
              <p className="mt-1 text-sm text-gray-600">Cuộn sâu trung bình: <b className="text-gray-900">{data.avg_max_scroll}%</b></p>
            </section>
            <section className="rounded-xl border border-gray-200 bg-white p-4 shadow-sm">
              <h2 className="mb-3 text-sm font-semibold text-gray-700">Google crawl</h2>
              <p className="text-sm text-gray-600">Googlebot xác thực: <b className="text-gray-900">{data.google.verified_hits}</b> lượt</p>
              <p className="mt-1 text-sm text-gray-600">Giả mạo Googlebot: <b className="text-red-600">{data.google.fake_hits}</b> lượt</p>
              <p className="mt-1 text-sm text-gray-600">
                Lấy robots.txt: <b className="text-gray-900">{data.google.robots_fetches}</b> · sitemap.xml: <b className="text-gray-900">{data.google.sitemap_fetches}</b>
              </p>
            </section>
            <section className="rounded-xl border border-gray-200 bg-white p-4 shadow-sm">
              <h2 className="mb-3 text-sm font-semibold text-gray-700">Trình duyệt theo log nginx</h2>
              <p className="text-sm text-gray-600">
                Có tải file tĩnh (giống người thật): <b className="text-green-600">{data.browser_log_signal.with_assets.visitors}</b> khách ·{' '}
                {data.browser_log_signal.with_assets.pages} lượt xem
              </p>
              <p className="mt-1 text-sm text-gray-600">
                Chỉ tải trang, không tải file tĩnh (nghi bot): <b className="text-amber-600">{data.browser_log_signal.page_only.visitors}</b> khách ·{' '}
                {data.browser_log_signal.page_only.pages} lượt xem
              </p>
              <p className="mt-2 text-xs text-gray-400">
                Tính từ log truy cập nginx, không cần JavaScript, nên có cả dữ liệu từ trước khi có script đo. Cloudflare có thể cache file tĩnh nên con số này là ước lượng.
              </p>
            </section>
            <section className="rounded-xl border border-gray-200 bg-white p-4 shadow-sm">
              <h2 className="mb-3 text-sm font-semibold text-gray-700">Độ phủ của beacon</h2>
              <p className="text-sm text-gray-600">Lượt tải trang từ trình duyệt: <b className="text-gray-900">{data.coverage.browser_hits}</b></p>
              <p className="mt-1 text-sm text-gray-600">Lượt xem có beacon JavaScript: <b className="text-gray-900">{data.coverage.pageview_events}</b></p>
              <p className="mt-2 text-xs text-gray-400">
                Cloudflare cache trang vài chục giây nên lượt tải ở máy chủ thấp hơn thực tế; số lượt có beacon mới là lượt đọc thật.
              </p>
            </section>
          </div>

          <div className="mt-6 grid grid-cols-1 gap-4 lg:grid-cols-2">
            <PathTable
              title="Trang được người thật đọc nhiều nhất"
              valueLabel="Lượt xem"
              rows={data.top_pages.map((p) => ({ path: p.path, value: p.pageviews }))}
            />
            <PathTable
              title="Trang Googlebot crawl nhiều nhất"
              valueLabel="Lượt crawl"
              rows={data.google.top_paths.map((p) => ({ path: p.path, value: p.count }))}
            />
          </div>
        </>
      )}
    </main>
  )
}
