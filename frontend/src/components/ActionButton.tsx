import { useState } from 'react'
import { ApiError } from '../api'

export default function ActionButton({
  label,
  pendingLabel,
  onRun,
  variant = 'primary',
  className = '',
}: {
  label: string
  pendingLabel?: string
  onRun: () => Promise<unknown>
  variant?: 'primary' | 'secondary'
  className?: string
}) {
  const [pending, setPending] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [done, setDone] = useState(false)

  const base = 'w-full rounded-lg px-3 py-1.5 text-xs font-semibold disabled:cursor-not-allowed disabled:opacity-60'
  const style =
    variant === 'primary'
      ? 'bg-gray-900 text-white hover:bg-black'
      : 'border border-gray-300 text-gray-700 hover:bg-gray-50'

  async function handleClick() {
    setPending(true)
    setError(null)
    setDone(false)
    try {
      await onRun()
      setDone(true)
      window.setTimeout(() => setDone(false), 3000)
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Có lỗi xảy ra.')
    } finally {
      setPending(false)
    }
  }

  return (
    <div className={className}>
      <button type="button" onClick={handleClick} disabled={pending} className={`${base} ${style}`}>
        {pending ? (pendingLabel ?? 'Đang xử lý…') : label}
      </button>
      {error && <p className="mt-1 text-[11px] text-red-600">{error}</p>}
      {done && !error && <p className="mt-1 text-[11px] text-green-600">Xong.</p>}
    </div>
  )
}
