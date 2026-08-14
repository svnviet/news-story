export type BadgeTone = 'green' | 'amber' | 'red' | 'gray' | 'blue'

const TONE_CLASSES: Record<BadgeTone, string> = {
  green: 'bg-green-100 text-green-700',
  amber: 'bg-amber-100 text-amber-700',
  red: 'bg-red-100 text-red-700',
  gray: 'bg-gray-100 text-gray-500',
  blue: 'bg-blue-100 text-blue-700',
}

export default function StatusBadge({ label, tone }: { label: string; tone: BadgeTone }) {
  return (
    <span className={`rounded-full px-2 py-0.5 text-[10px] font-bold uppercase tracking-wide ${TONE_CLASSES[tone]}`}>
      {label}
    </span>
  )
}
