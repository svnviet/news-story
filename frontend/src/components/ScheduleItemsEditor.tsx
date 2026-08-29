import type { AvailableTemplate, ScheduleItemConfig } from '../types'
import { isValidTime } from '../pages/autoPublishShared'

const emptyItem = (): ScheduleItemConfig => ({
  time: '08:00',
  template_id: null,
  enabled: true,
  min_articles: 4,
  min_images: 4,
})

export default function ScheduleItemsEditor({
  items,
  templates,
  onChange,
}: {
  items: ScheduleItemConfig[]
  templates: AvailableTemplate[]
  onChange: (items: ScheduleItemConfig[]) => void
}) {
  function update(index: number, changes: Partial<ScheduleItemConfig>) {
    onChange(items.map((item, current) => current === index ? { ...item, ...changes } : item))
  }

  return (
    <div className="space-y-3">
      {items.map((item, index) => (
        <div key={item.schedule_item_id ?? index} className="rounded-lg border border-gray-200 p-3">
          <div className="grid gap-3 sm:grid-cols-4">
            <label className="text-xs text-gray-500">Giờ chạy
              <input type="time" value={item.time} onChange={(e) => update(index, { time: e.target.value })}
                className={`mt-1 w-full rounded-lg border px-2 py-1.5 text-sm ${isValidTime(item.time) ? 'border-gray-300' : 'border-red-300'}`} />
            </label>
            <label className="text-xs text-gray-500 sm:col-span-2">Template
              <select value={item.template_id ?? ''} onChange={(e) => update(index, { template_id: e.target.value || null })}
                className="mt-1 w-full rounded-lg border border-gray-300 px-2 py-1.5 text-sm">
                <option value="">Mặc định (short-news)</option>
                {templates.map((tpl) => <option key={tpl.template_id} value={tpl.template_id}>{tpl.name}</option>)}
              </select>
            </label>
            <label className="flex items-end gap-2 pb-2 text-xs text-gray-600">
              <input type="checkbox" checked={item.enabled} onChange={(e) => update(index, { enabled: e.target.checked })} /> Bật item
            </label>
            <label className="text-xs text-gray-500">Tối thiểu số bài
              <input type="number" min={1} value={item.min_articles} onChange={(e) => update(index, { min_articles: Number(e.target.value) })}
                className="mt-1 w-full rounded-lg border border-gray-300 px-2 py-1.5 text-sm" />
            </label>
            <label className="text-xs text-gray-500">Tối thiểu số ảnh
              <input type="number" min={0} value={item.min_images} onChange={(e) => update(index, { min_images: Number(e.target.value) })}
                className="mt-1 w-full rounded-lg border border-gray-300 px-2 py-1.5 text-sm" />
            </label>
            <div className="flex items-end sm:col-span-2">
              <button onClick={() => onChange(items.filter((_, current) => current !== index))} className="text-xs text-red-600 hover:underline">Xoá item</button>
            </div>
          </div>
        </div>
      ))}
      <button onClick={() => onChange([...items, emptyItem()])} className="rounded-lg border border-dashed border-gray-300 px-3 py-1.5 text-xs text-gray-600">
        + Thêm schedule item
      </button>
    </div>
  )
}
