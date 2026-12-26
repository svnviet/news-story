"""The fixed "case file" a legal story is judged against: what a viewer
expects to learn about a case (who, what charge, what penalty, what happens
next, what the law says, what precedent exists). Each fact of a case's
related clusters is filed into zero or more slots by plain regex -- no LLM
-- so coverage can be measured cheaply for every case, every tick.

A `required` slot with fewer than `min_facts` facts is a gap: the dossier is
not ready for a video until something fills it (a later cluster, a wider
search window, or the legal-text lookup -- see GAP_STRATEGIES, which only
names the strategy; filling is a separate step)."""

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Slot:
    slot_id: str
    label: str
    pattern: re.Pattern
    required: bool = False
    min_facts: int = 2
    gap_strategy: str = "wider_window"


def _p(expr: str) -> re.Pattern:
    return re.compile(expr, re.IGNORECASE)


SLOTS: tuple[Slot, ...] = (
    Slot("event", "Diễn biến vụ việc", _p(r"vào (khoảng )?\d+ ?giờ|ngày \d+/\d+|xảy ra|phát hiện|trưa|sáng|tối"), required=True),
    Slot("suspects", "Bị can/bị cáo", _p(r"SN \d{4}|sinh năm|thường trú|\(\d+ tuổi\)|bị can|đối tượng"), required=True),
    Slot("charge", "Tội danh và điều luật", _p(r"Điều \d+|khoản \d+|Bộ luật|tội [“\"]|tội danh"), required=True),
    Slot("procedure", "Biện pháp tố tụng", _p(r"khởi tố|tạm giam|bắt (giữ|khẩn cấp|tạm)|lệnh bắt|tạm giữ|truy nã|khám xét|xử phạt|đình chỉ"), required=True),
    Slot("penalty", "Khung hình phạt, mức án", _p(r"\d+ năm tù|tù chung thân|tử hình|khung hình phạt|mức án|phạt tù|mức hình phạt|án phạt|mức phạt|phạt tiền|phạt [\d\.,]+ (triệu|nghìn|đồng)"), required=True, gap_strategy="legal_text_lookup"),
    Slot("authority", "Cơ quan tiến hành tố tụng", _p(r"Cơ quan Cảnh sát điều tra|Viện kiểm sát|VKS|Tòa án|PC0\d|Bộ Công an|Công an")),
    Slot("conduct", "Hành vi, thủ đoạn, tình tiết", _p(r"thủ đoạn|hành vi|lời khai|khai (nhận|báo)|nội dung|tình tiết|phân đoạn")),
    Slot("scale", "Quy mô, số liệu", _p(r"\d[\d\.,]* (tỷ|triệu|nghìn|lượt|người|bị hại|nạn nhân|lần)")),
    Slot("victims", "Bị hại, nạn nhân", _p(r"bị hại|nạn nhân|người bị"), gap_strategy="case_type_keywords"),
    Slot("precedent", "Tiền lệ, vụ tương tự", _p(r"trước đó|vụ tương tự|tiền lệ|trước đây|năm 20\d\d.{0,40}(bắt|xử|khởi tố)"), gap_strategy="same_charge_history"),
    Slot("legal_opinion", "Ý kiến luật sư, chuyên gia", _p(r"luật sư|chuyên gia|thạc sĩ|tiến sĩ|nhận định"), required=True, gap_strategy="wider_window"),
    Slot("official_statement", "Phát ngôn cơ quan chức năng", _p(r"cho biết|thông báo|khuyến cáo|cảnh báo|kêu gọi")),
    Slot("next_step", "Tiến độ, bước tiếp theo", _p(r"tiếp tục (điều tra|rà soát|làm rõ)|sẽ (xử lý|truy tố|xét xử)|mở rộng|thời hạn"), required=True),
    Slot("context", "Bối cảnh xã hội, hệ quả", _p(r"dư luận|mạng xã hội|ảnh hưởng|hệ lụy|bài học")),
)

SLOTS_BY_ID = {slot.slot_id: slot for slot in SLOTS}


def classify_fact(sentence: str) -> list[str]:
    """Slot ids whose pattern matches `sentence`, in SLOTS order."""
    return [slot.slot_id for slot in SLOTS if slot.pattern.search(sentence or "")]
