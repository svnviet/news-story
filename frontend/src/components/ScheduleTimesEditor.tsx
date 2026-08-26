import { useState } from 'react'
import { isValidTime } from '../pages/autoPublishShared'

export default function ScheduleTimesEditor({ times, onChange }: { times: string[]; onChange: (times: string[]) => void }) {
  const [draft, setDraft] = useState('08:00')

  function addTime() {
    if (!isValidTime(draft) || times.includes(draft)) return
    onChange([...times, draft].sort())
  }
  function removeTime(time: string) {
    onChange(times.filter((t) => t !== time))
  }

  return (
    <div>
      <div className="flex flex-wrap gap-2">
        {times.map((time) => (
          <span key={time} className="flex items-center gap-1 rounded-full bg-gray-900 px-2 py-1 font-mono text-xs font-semibold text-white">
            {time}
            <button onClick={() => removeTime(time)} className="text-gray-300 hover:text-red-300">✕</button>
          </span>
        ))}
        {times.length === 0 && <span className="text-xs italic text-gray-400">Chưa có giờ nào</span>}
      </div>
      <div className="mt-2 flex items-center gap-2">
        <input
          type="time"
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          className={`rounded-lg border px-2 py-1 text-sm ${isValidTime(draft) ? 'border-gray-300 text-gray-900' : 'border-red-300 text-red-700'}`}
        />
        <button
          onClick={addTime}
          disabled={!isValidTime(draft) || times.includes(draft)}
          className="rounded-lg border border-dashed border-gray-300 px-2 py-1 text-xs text-gray-500 hover:bg-gray-50 disabled:cursor-not-allowed disabled:opacity-40"
        >
          + Thêm giờ
        </button>
        {times.includes(draft) && <span className="text-xs text-amber-600">Giờ này đã có trong schedule.</span>}
      </div>
    </div>
  )
}
