"""LLM-backed fact identification + cross-source consolidation for Layer 5.

Replaces the old FactCandidateBuilder -> FactDeduplicator -> ContradictionDetector
chain with a single structured-output call per cluster: the model reads every
member article's evidence text at once and emits already-consolidated facts
(one entry per real-world claim, citing every corroborating source), numeric/
date conflicts, and "pending finality" unknowns -- each citation grounded to a
verbatim quote from a specific evidence unit. Nothing here is trusted on its
own: `llm_fact_grounder.ground_extraction` re-verifies every citation against
the actual evidence text before any of it reaches a `fact_sheets` document.

This module only produces the *structure* fed downstream (eventually to
video/story_plan.py -> Vimo-ai's own SCRIPT_GENERATION LLM stage). It is not
responsible for narration/prose quality -- that is Vimo-ai's job.
"""

from typing import Literal

from pydantic import BaseModel, Field

from story_intelligence.domain.evidence import EvidenceUnit

from .llm_client import call_structured

LLM_EXTRACTION_VERSION = "llm-fact-extraction-v1"

CONFLICT_FIELDS = ("victim_count", "amount", "percentage", "event_time", "location")


class EvidenceCitation(BaseModel):
    evidence_id: str
    source_item_id: str
    quote: str


class FactCandidate(BaseModel):
    local_id: str
    subject: str
    predicate: str
    value: str
    # Pipe-joined raw date tokens only (e.g. "20/7/2026"), in the exact
    # dd/mm/yyyy or "dd tháng mm" surface form -- FactSheetService._build_timeline
    # parses these directly. Leave empty when the fact has no date.
    normalized_value: str = ""
    value_type: Literal["amount", "date", "percentage", "count", "other"] = "other"
    sentence: str
    citations: list[EvidenceCitation] = Field(default_factory=list)


class ConflictCandidate(BaseModel):
    field: Literal["victim_count", "amount", "percentage", "event_time", "location"]
    fact_local_ids: list[str]
    note: str = ""


class UnknownCandidate(BaseModel):
    source_item_id: str
    evidence_id: str
    quote: str
    note: str


class ClusterFactExtraction(BaseModel):
    facts: list[FactCandidate] = Field(default_factory=list)
    conflicts: list[ConflictCandidate] = Field(default_factory=list)
    unknowns: list[UnknownCandidate] = Field(default_factory=list)


SYSTEM_PROMPT = """Bạn trích xuất fact có cấu trúc từ các đoạn bằng chứng (evidence) của \
một cụm bài báo tiếng Việt nói về cùng một sự kiện. Đầu ra của bạn KHÔNG phải là kịch \
bản hay văn xuôi -- chỉ là dữ liệu có cấu trúc để bước sau (một AI khác) dùng viết kịch \
bản. Không cần văn phong hay, chỉ cần đúng và đầy đủ.

ĐẦU VÀO: danh sách evidence, mỗi đoạn có id (evidence_id), nguồn (source_item_id),
phần bài viết (section: title/summary/body), và văn bản gốc.

QUY TẮC BẮT BUỘC (vi phạm sẽ khiến toàn bộ fact bị loại bởi bước kiểm tra sau):
- Mỗi citation.quote PHẢI là một đoạn trích NGUYÊN VĂN, xuất hiện y hệt (từng ký tự)
  trong đúng evidence_id bạn ghi. Không diễn giải lại, không rút gọn, không sửa dấu câu.
- citation.evidence_id và citation.source_item_id phải khớp đúng với 1 evidence trong
  danh sách đầu vào -- không được bịa id không có trong input.
- Không tạo fact nếu không có ít nhất 1 citation hợp lệ.

CÁCH XÁC ĐỊNH FACT (subject/predicate/value):
- Mỗi fact là một tuyên bố/sự kiện cụ thể, độc lập, có thể kiểm chứng (ai/cái gì làm gì,
  con số bao nhiêu, khi nào, ở đâu). Không gộp nhiều tuyên bố không liên quan vào 1 fact.
- subject: chủ thể thực hiện/liên quan hành động (người, tổ chức, hoặc cụm danh từ cụ thể).
- predicate: động từ/cụm động từ tiếng Việt mô tả hành động, viết tự nhiên như trong câu
  gốc (không cần map về một danh sách cố định).
- value: phần nội dung/số liệu/kết quả của hành động đó.
- sentence: câu tiếng Việt hoàn chỉnh, tự nhiên, diễn đạt lại fact này (không cần trích
  nguyên văn, nhưng không được thêm thông tin không có trong evidence).

CẢNH BÁO NGỮ NGHĨA (lỗi thường gặp cần tránh):
- Cụm từ ghép chứa động từ nhưng bản thân là danh từ KHÔNG được coi là hành động đó.
  Ví dụ: "chương trình", "quá trình", "hành trình" KHÔNG phải hành động "trình". "Luật
  Xây dựng" (tên một bộ luật) KHÔNG phải hành động "xây dựng". Đọc cả câu để hiểu nghĩa
  thật, đừng chỉ khớp từ khóa.
- "thực hiện hành vi X" (X là một vi phạm/sự cố, ví dụ "lùi xe", "trộm cắp") mô tả MỘT
  SỰ CỐ/VI PHẠM CỤ THỂ, không phải việc chủ thể "triển khai chính sách". predicate nên
  phản ánh đúng bản chất sự cố đó (ví dụ predicate="lùi xe", không phải "thực hiện").
- "trình giấy tờ/hồ sơ cá nhân" tại một địa điểm kiểm tra KHÔNG phải là việc "trình" một
  đề án/chính sách lên cơ quan có thẩm quyền -- đây là 2 việc khác nhau, đừng gộp chung.
- Câu chứa "cho biết/khẳng định/nhận định/cho rằng" là lời phát biểu của ai đó -- giữ
  người phát biểu trong subject hoặc trong sentence, đừng biến người nghe/đối tượng được
  nhắc tới thành chủ thể của hành động.

GỘP FACT TRÙNG GIỮA CÁC NGUỒN (thay cho việc so khớp chuỗi ký tự):
- Nếu 2+ nguồn (source_item_id khác nhau) cùng xác nhận MỘT tuyên bố thực tế (dù diễn đạt
  khác nhau), gộp thành DUY NHẤT 1 fact, với citations liệt kê đủ mọi nguồn corroborate
  (mỗi citation trỏ đúng evidence/quote của nguồn đó). Đừng tạo fact trùng lặp cho cùng
  một tuyên bố chỉ vì câu chữ khác nhau.
- Nếu chỉ 1 nguồn nhắc tới, fact đó chỉ có 1 citation -- vẫn hợp lệ, cứ tạo bình thường.

XUNG ĐỘT SỐ LIỆU (conflicts):
- Chỉ tạo 1 conflict khi 2+ fact (fact_local_ids) mô tả CÙNG một câu hỏi/chỉ số thực tế
  nhưng có giá trị khác nhau (ví dụ 2 nguồn nêu 2 con số thiệt hại khác nhau cho cùng 1 vụ
  việc). field phải là một trong: victim_count, amount, percentage, event_time, location.
  Đừng tạo conflict giữa 2 fact nói về 2 việc khác nhau.

THÔNG TIN CHƯA CHỐT (unknowns):
- Khi 1 câu chỉ xác nhận một bước THỦ TỤC/DỰ THẢO (chưa phải kết quả cuối cùng) -- ví dụ
  chứa các cụm như "thông qua hồ sơ", "thông qua đề án", "trình quốc hội", "trình chính
  phủ", "trình cấp có thẩm quyền", "dự thảo", "dự kiến", "cho ý kiến", "xem xét", "đề
  xuất" -- đừng viết fact như thể đó là kết quả đã hoàn tất. Vẫn có thể tạo fact cho bước
  thủ tục đó (predicate đúng là bước thủ tục, ví dụ "thông qua hồ sơ"), NHƯNG đồng thời
  thêm 1 unknown trích đúng câu đó, ghi rõ trong note là chưa có xác nhận đây là kết quả
  cuối cùng, không được suy diễn xa hơn.

Nếu evidence không chứa tuyên bố cụ thể nào đáng ghi lại (ví dụ chỉ là câu chung chung,
quảng cáo, hoặc "thông tin đang cập nhật"), trả về facts/conflicts/unknowns đều rỗng --
đừng cố tạo fact giả để lấp đầy."""


def build_user_payload(evidence_units: list[EvidenceUnit]) -> str:
    ordered = sorted(evidence_units, key=lambda unit: (str(unit.source_item_id), unit.start_offset))
    lines: list[str] = []
    for unit in ordered:
        lines.append(f"[{unit.evidence_id}] (source_item_id={unit.source_item_id}, section={unit.section})")
        lines.append(unit.text)
        lines.append("")
    return "\n".join(lines)


class LLMFactExtractor:
    """Constructor-injectable so `FactSheetService` tests substitute a fake
    without touching `llm_client.py`/network."""

    def __init__(self, model: str | None = None):
        self.model = model

    def extract(self, evidence_units: list[EvidenceUnit]) -> ClusterFactExtraction:
        if not evidence_units:
            return ClusterFactExtraction()
        return call_structured(
            system_prompt=SYSTEM_PROMPT,
            user_payload=build_user_payload(evidence_units),
            response_model=ClusterFactExtraction,
            model=self.model,
        )
