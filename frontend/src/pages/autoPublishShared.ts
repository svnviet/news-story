import type { AutoPublishSlot, AutoPublishSlotStatus, AvailableTemplate } from '../types'
import type { BadgeTone } from '../components/StatusBadge'

export const SLOT_TONE: Record<AutoPublishSlotStatus, BadgeTone> = {
  pending_selection: 'gray',
  generating: 'blue',
  ready: 'blue',
  uploading: 'blue',
  published: 'green',
  failed: 'red',
  missed: 'gray',
}

export const SLOT_LABEL: Record<AutoPublishSlotStatus, string> = {
  pending_selection: 'Đang chọn tin',
  generating: 'Đang tạo video',
  ready: 'Sẵn sàng, chờ giờ đăng',
  uploading: 'Đang đăng YouTube',
  published: 'Đã đăng',
  failed: 'Lỗi',
  missed: 'Đã lỡ giờ',
}

// Slots already arrive sorted date desc, slot_time desc (see routes_auto_publish.py) --
// just fold consecutive same-date rows into groups without re-sorting.
export function groupSlotsByDate(slots: AutoPublishSlot[]): [string, AutoPublishSlot[]][] {
  const groups: [string, AutoPublishSlot[]][] = []
  for (const slot of slots) {
    const lastGroup = groups[groups.length - 1]
    if (lastGroup && lastGroup[0] === slot.date) lastGroup[1].push(slot)
    else groups.push([slot.date, [slot]])
  }
  return groups
}

export function formatSlotDate(date: string): string {
  const today = new Date().toISOString().slice(0, 10)
  const label = new Date(`${date}T00:00:00+07:00`).toLocaleDateString('vi-VN', { weekday: 'long', day: '2-digit', month: '2-digit', year: 'numeric' })
  return date === today ? `Hôm nay -- ${label}` : label
}

export function formatSlotTime(isoString: string): string {
  return new Date(isoString).toLocaleTimeString('vi-VN', { hour: '2-digit', minute: '2-digit' })
}

export function isValidTime(value: string): boolean {
  return /^([01]\d|2[0-3]):[0-5]\d$/.test(value)
}

export function templateName(templates: AvailableTemplate[], templateId: string | null | undefined): string {
  return templates.find((t) => t.template_id === templateId)?.name ?? templateId ?? 'Mặc định (short-news)'
}
