import type { ReactNode } from 'react'
import { Link } from 'react-router-dom'
import StatusBadge, { type BadgeTone } from './StatusBadge'

export default function LayerCard({
  step,
  title,
  badgeLabel,
  badgeTone,
  subtext,
  code,
  to,
  children,
}: {
  step: number
  title: string
  badgeLabel: string
  badgeTone: BadgeTone
  subtext?: string
  code?: string
  to?: string
  children?: ReactNode
}) {
  return (
    <div className="flex flex-col rounded-xl border border-gray-200 bg-white p-4 shadow-sm">
      <div className="flex items-center justify-between gap-2">
        <p className="text-xs font-semibold uppercase text-gray-400">
          {step}. {title}
        </p>
        <StatusBadge label={badgeLabel} tone={badgeTone} />
      </div>
      {subtext && <p className="mt-2 text-sm text-gray-600">{subtext}</p>}
      {code && <p className="mt-1 truncate font-mono text-[10px] text-gray-400" title={code}>{code}</p>}
      {children && <div className="mt-2">{children}</div>}
      {to && (
        <Link to={to} className="mt-2 inline-flex items-center gap-1 text-xs font-semibold text-blue-600 hover:text-blue-800">
          Xem chi tiết →
        </Link>
      )}
    </div>
  )
}
