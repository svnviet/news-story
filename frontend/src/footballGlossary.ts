// Plain-language meaning of the values news-nlp-sports returns. Shown on
// /football/guide and reused for badges, so a value is described in one place.

export type Tone = 'green' | 'amber' | 'red' | 'gray'

export interface GlossaryEntry {
  value: string
  label: string
  tone: Tone
  meaning: string
}

export const HANDOFF: GlossaryEntry[] = [
  { value: 'send', label: 'Đăng được', tone: 'green', meaning: 'Đủ căn cứ để làm tin, không có điểm nào cần lưu ý thêm.' },
  { value: 'send_with_caveats', label: 'Đăng kèm cảnh báo', tone: 'amber', meaning: 'Dùng được nhưng có điểm chưa chắc (xem mục Cảnh báo). Phải nêu cảnh báo trong nội dung, không được viết như thông tin đã xác nhận.' },
  { value: 'reject', label: 'Không đăng', tone: 'red', meaning: 'Không đủ căn cứ hoặc có mâu thuẫn. Không dùng để làm video.' },
  { value: '', label: 'Chưa đánh giá', tone: 'gray', meaning: 'Cluster chưa có kế hoạch story (story plan) nên chưa có kết luận. Thường là cluster mới hoặc ít bài, chỉ để theo dõi.' },
]

export const VALIDITY: GlossaryEntry[] = [
  { value: 'valid', label: 'Còn hiệu lực', tone: 'green', meaning: 'Story còn trong thời hạn dùng (xem "Hết hạn lúc"). Chỉ story ở trạng thái này mới được đăng, và phải đọc lại ngay trước khi đăng vì kế hoạch đổi khi có bài mới.' },
  { value: 'expired', label: 'Hết hạn', tone: 'red', meaning: 'Đã quá hạn (tin cũ). Không đăng nữa, chỉ để tra cứu.' },
  { value: 'unknown', label: 'Chưa rõ', tone: 'gray', meaning: 'Dịch vụ chưa xác định được thời hạn. Coi như không đăng.' },
]

export const EVENT_TYPES: GlossaryEntry[] = [
  { value: 'match', label: 'Trận đấu', tone: 'gray', meaning: 'Tin về một trận cụ thể (xem trước, diễn biến, kết quả). Cluster được nhóm theo cặp đội và ngày thi đấu.' },
  { value: 'transfer', label: 'Chuyển nhượng', tone: 'gray', meaning: 'Tin chuyển nhượng của một cầu thủ giữa các câu lạc bộ.' },
  { value: 'injury', label: 'Chấn thương', tone: 'gray', meaning: 'Tin chấn thương hoặc tình trạng thể lực của một cầu thủ.' },
]

export const CAVEATS: { value: string; meaning: string }[] = [
  { value: 'RELATIVE_DATE_ONLY', meaning: 'Ngày trận suy ra từ cách nói tương đối (ví dụ "thứ Bảy này", "tối nay") chứ bài không ghi ngày cụ thể. Có thể lệch một ngày.' },
  { value: 'score ...', meaning: 'Có lưu ý về tỷ số, thường là các nguồn chưa thống nhất hoặc chỉ có ít nguồn xác nhận. Đọc nội dung cảnh báo trong từng story.' },
  { value: 'event_date ...', meaning: 'Có lưu ý về ngày của sự kiện (nguồn đưa ngày khác nhau).' },
]

export const FACT_STATUS: GlossaryEntry[] = [
  { value: 'supported', label: 'Có nguồn xác nhận', tone: 'green', meaning: 'Fact được ít nhất một nguồn ủng hộ và không bị bác bỏ.' },
  { value: 'unresolved', label: 'Chưa giải quyết', tone: 'amber', meaning: 'Các nguồn mâu thuẫn hoặc chưa đủ bằng chứng. Không nêu như sự thật.' },
  { value: 'rejected', label: 'Bị loại', tone: 'red', meaning: 'Claim bị loại khỏi factsheet (nằm ở mục "Claim bị loại").' },
]

export const CONFIDENCE: GlossaryEntry[] = [
  { value: 'high', label: 'Cao', tone: 'green', meaning: 'Nhiều nguồn độc lập hoặc nguồn tin cậy xác nhận.' },
  { value: 'medium', label: 'Trung bình', tone: 'amber', meaning: 'Có nguồn nhưng độc lập hoặc độ tin cậy hạn chế.' },
  { value: 'low', label: 'Thấp', tone: 'red', meaning: 'Ít nguồn hoặc nguồn yếu.' },
]

export const MEMBER_STAGE: GlossaryEntry[] = [
  { value: 'pre_match', label: 'Trước trận', tone: 'gray', meaning: 'Bài xem trước, nhận định, đội hình dự kiến.' },
  { value: 'in_match', label: 'Trong trận', tone: 'gray', meaning: 'Bài tường thuật trực tiếp.' },
  { value: 'post_match', label: 'Sau trận', tone: 'gray', meaning: 'Bài kết quả, phân tích sau trận.' },
]

export function lookup(list: GlossaryEntry[], value: string | null | undefined): GlossaryEntry | undefined {
  return list.find((entry) => entry.value === (value ?? ''))
}

export const TEAM_ROLES: GlossaryEntry[] = [
  { value: 'participant', label: 'Đội thi đấu', tone: 'gray', meaning: 'Đội tham gia một trận đấu trong cluster.' },
  { value: 'club', label: 'CLB', tone: 'gray', meaning: 'CLB nằm trong khóa cụm của sự kiện chuyển nhượng, chấn thương, huấn luyện, tài chính hoặc kỷ luật.' },
  { value: 'origin', label: 'CLB cũ', tone: 'gray', meaning: 'CLB cầu thủ rời đi trong vụ chuyển nhượng. Nhờ vậy cầu thủ rời Man Utd cũng hiện ở trang của Man Utd.' },
  { value: 'destination', label: 'CLB mới', tone: 'gray', meaning: 'CLB cầu thủ gia nhập trong vụ chuyển nhượng.' },
]

export const CONTENT_STATUS: GlossaryEntry[] = [
  { value: 'PLANNED', label: 'Đã lên kế hoạch', tone: 'amber', meaning: 'Video đã được dự kiến cho cluster nhưng chưa sẵn sàng để sản xuất.' },
  { value: 'READY', label: 'Sẵn sàng', tone: 'green', meaning: 'Đủ điều kiện để bên sản xuất lấy làm video, còn trong hạn của story.' },
]
