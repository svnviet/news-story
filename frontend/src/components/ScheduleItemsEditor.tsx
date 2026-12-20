import { useEffect, useState } from 'react'
import { listClusterCategories } from '../api'
import type { AvailableTemplate, ClusterCategory, ScheduleItemConfig } from '../types'
import { isValidTime } from '../pages/autoPublishShared'

const emptyItem = (): ScheduleItemConfig => ({
  time: '08:00',
  template_id: null,
  enabled: true,
  min_articles: 4,
  min_images: 4,
  category_id: null,
  cluster_category_id: null,
})

export default function ScheduleItemsEditor({
  items,
  templates,
  categories,
  onChange,
}: {
  items: ScheduleItemConfig[]
  templates: AvailableTemplate[]
  categories: string[]
  onChange: (items: ScheduleItemConfig[]) => void
}) {
  const [clusterCategories, setClusterCategories] = useState<ClusterCategory[]>([])
  useEffect(() => {
    listClusterCategories().then(setClusterCategories).catch(() => setClusterCategories([]))
  }, [])

  function update(index: number, changes: Partial<ScheduleItemConfig>) {
    onChange(items.map((item, current) => current === index ? { ...item, ...changes } : item))
  }

  return (
    <div className="space-y-2">
      {items.map((item, index) => (
        <div key={item.schedule_item_id ?? index} className="flex flex-wrap items-center gap-1.5 rounded-lg border border-gray-200 p-2">
          <input
            type="time"
            title="Giờ chạy"
            value={item.time}
            onChange={(e) => update(index, { time: e.target.value })}
            className={`w-24 rounded border px-1.5 py-1 text-xs ${isValidTime(item.time) ? 'border-gray-300' : 'border-red-300'}`}
          />
          <select
            title="Template"
            value={item.template_id ?? ''}
            onChange={(e) => update(index, { template_id: e.target.value || null })}
            className="min-w-[7rem] flex-1 rounded border border-gray-300 px-1.5 py-1 text-xs"
          >
            <option value="">Mặc định (short-news)</option>
            {templates.map((tpl) => <option key={tpl.template_id} value={tpl.template_id}>{tpl.name}</option>)}
          </select>
          <select
            title="Category -- ghim slot này vào 1 category cụ thể, tránh mọi slot đều chọn theo trend score chung (dễ lệch hẳn về 1 category)"
            value={item.category_id ?? ''}
            onChange={(e) => update(index, { category_id: e.target.value || null })}
            className="min-w-[7rem] flex-1 rounded border border-gray-300 px-1.5 py-1 text-xs"
          >
            <option value="">Mọi category</option>
            {categories.map((category) => <option key={category} value={category}>{category}</option>)}
          </select>
          <select
            title="Cluster category -- chỉ chọn cluster đã gán vào mục biên tập này (vd Chính sách), độc lập với Category"
            value={item.cluster_category_id ?? ''}
            onChange={(e) => update(index, { cluster_category_id: e.target.value || null })}
            className="min-w-[7rem] flex-1 rounded border border-gray-300 px-1.5 py-1 text-xs"
          >
            <option value="">Mọi cluster</option>
            {clusterCategories.map((category) => <option key={category.category_id} value={category.category_id}>{category.name}</option>)}
          </select>
          <input
            type="number"
            min={1}
            title="Tối thiểu số bài"
            placeholder="bài"
            value={item.min_articles}
            onChange={(e) => update(index, { min_articles: Number(e.target.value) })}
            className="w-14 rounded border border-gray-300 px-1.5 py-1 text-xs"
          />
          <input
            type="number"
            min={0}
            title="Tối thiểu số ảnh"
            placeholder="ảnh"
            value={item.min_images}
            onChange={(e) => update(index, { min_images: Number(e.target.value) })}
            className="w-14 rounded border border-gray-300 px-1.5 py-1 text-xs"
          />
          <label className="flex items-center gap-1 text-xs text-gray-600" title="Bật item">
            <input type="checkbox" checked={item.enabled} onChange={(e) => update(index, { enabled: e.target.checked })} /> Bật
          </label>
          <button onClick={() => onChange(items.filter((_, current) => current !== index))} className="text-xs text-red-600 hover:underline">
            Xoá
          </button>
        </div>
      ))}
      <button onClick={() => onChange([...items, emptyItem()])} className="rounded-lg border border-dashed border-gray-300 px-3 py-1.5 text-xs text-gray-600">
        + Thêm schedule item
      </button>
    </div>
  )
}
