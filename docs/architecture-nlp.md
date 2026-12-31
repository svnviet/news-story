# Kiến trúc NLP: từ văn bản tự do đến dữ liệu có cấu trúc

Viết ngày 31/12/2026. Liên quan: [architecture.md](architecture.md), [architecture-detail.md](architecture-detail.md),
[nlp-database-design.md](nlp-database-design.md).

Phần 1–5 là **hiện trạng** (đọc từ code, ví dụ đã chạy thật). Phần 6 là **đề xuất**, chưa làm.

## 1. Bức tranh chung

```mermaid
flowchart TD
  T[Văn bản tự do: tiêu đề, tóm tắt, đầu bài] --> L1[1. Tách câu: evidence unit]
  L1 --> L2[2. Tìm tên: mention]
  D[(Tri thức: tên đã duyệt, bí danh, luật ngữ cảnh, pattern)] --> L2
  L2 --> L3[3. Chuẩn hóa: thực thể]
  D --> L3
  L3 --> L4[4. Cấu trúc trong bài: lồng nhau, vai]
  L4 --> L5[5. Mệnh đề: quan hệ, sự kiện]
  L1 --> F[Fact: câu + trích dẫn]
  L5 --> DB[(KIE nlp.*)]
  L1 --> M[(MongoDB article_extractions)]
  F --> FS[(fact_sheets)]
  DB -->|duyệt| D
```

Nguyên tắc:
- Mỗi giá trị có cấu trúc phải **chỉ về được chỗ viết** (câu, vị trí bắt đầu, kết thúc).
- Dự đoán của máy và đánh giá của người/model lưu riêng.
- Danh sách từ và nghĩa của từ là dữ liệu trong database.

## 2. Ví dụ xuyên suốt

Bài tự đặt, chạy qua pipeline thật, không ghi vào database:

> **Tiêu đề:** Công an tỉnh Nghệ An khởi tố giám đốc công ty
> **Tóm tắt:** Ngày 12/8, Công an tỉnh Nghệ An khởi tố ông Trần Văn Bình, Giám đốc Công ty TNHH Minh Phát.
> **Thân:** Theo cơ quan điều tra, ông Trần Văn Bình đã chiếm đoạt hơn 5 tỷ đồng của khách hàng. Anh ấy bị bắt tại TP Vinh.

## 3. Các tầng xử lý

### Tầng 1 — Tách câu (`preprocessing/evidence_builder.py`)

| Phần | Câu | Nội dung |
|---|---|---|
| title | 0 | Công an tỉnh Nghệ An khởi tố giám đốc công ty |
| summary | 0 | Ngày 12/8, Công an tỉnh Nghệ An khởi tố ông Trần Văn Bình… |
| body | 0 | Theo cơ quan điều tra, ông Trần Văn Bình đã chiếm đoạt… |
| body | 1 | Anh ấy bị bắt tại TP Vinh. |

Chỉ lấy tiêu đề, tóm tắt (500 ký tự) và 1.500 ký tự đầu thân bài. Câu dài được cắt thành khúc.

### Tầng 2 — Tìm tên (`pipeline/entity/`)

Bốn nguồn đề xuất ứng viên: từ điển, mẫu viết, cụm từ, mô hình NER (underthesea). Sau đó quyết ranh giới, loại và kiểm hợp lệ.

| Mention | Loại | Phạm vi |
|---|---|---|
| Công an tỉnh Nghệ An | tổ chức | đứng riêng |
| Nghệ An | địa điểm | nằm trong tên tổ chức |
| Trần Văn Bình | người | đứng riêng |
| Công ty TNHH Minh Phát | tổ chức | đứng riêng |
| TP Vinh | địa điểm | đứng riêng |

### Tầng 3 — Chuẩn hóa thành thực thể của bài (`features/article_extraction.py`)

Gộp các mention, áp bí danh (Trump → Donald Trump), luật ngữ cảnh và bộ lọc.

| Thực thể | Loại | Điểm |
|---|---|---|
| Trần Văn Bình | người | 0,90 |
| Công an tỉnh Nghệ An | tổ chức | 0,90 |
| Công ty TNHH Minh Phát | tổ chức | 0,90 |
| Nghệ An | địa điểm | 0,90 |

**TP Vinh bị mất ở tầng này:** địa điểm từ bộ trích theo câu không được đưa vào thực thể vì nhiều nhiễu.

### Tầng 4 — Cấu trúc trong bài (`entity/mention_rows.py`)

| # | Phần | Mention | Loại | Vai | Thuộc |
|---|---|---|---|---|---|
| 0 | title | Công an tỉnh Nghệ An | tổ chức | SUBJECT | |
| 1 | title | Nghệ An | địa điểm | PART_OF_NAME | 0 |
| 2 | summary | Công ty TNHH Minh Phát | tổ chức | SUBJECT | |
| 3 | summary | Công an tỉnh Nghệ An | tổ chức | SUBJECT | |
| 4 | summary | Trần Văn Bình | người | SUBJECT | |
| 5 | summary | Nghệ An | địa điểm | PART_OF_NAME | 3 |
| 6 | body | Trần Văn Bình | người | SUBJECT | |

`SUBJECT` ở đây nghĩa là "tên đứng riêng", **không** phải chủ ngữ của câu.

### Tầng 5 — Mệnh đề (`features/assertions.py`)

| Loại | Cách tạo | Trên ví dụ |
|---|---|---|
| Quan hệ `HOLDS_ROLE` | chức danh viết cạnh tên người | **không bắt được** "Giám đốc Công ty…" đứng sau tên |
| Sự kiện | động từ trong `ACTION_MAP` + tên cùng câu | **không có**: "khởi tố", "bắt" không nằm trong danh sách |

### Fact (`pipeline/facts/`)

Mỗi câu thành một fact kèm trích dẫn. `subject` và `predicate` **đang để trống**:

```json
{"subject": "", "predicate": "", "value": "Anh ấy bị bắt tại TP Vinh.", "sentence": "Anh ấy bị bắt tại TP Vinh."}
```

Vì vậy fact có nguồn và được đối chiếu giữa các báo, nhưng **chưa phải dữ liệu có cấu trúc**.

## 4. Mô hình dữ liệu (Postgres KIE, schema `nlp`)

```mermaid
erDiagram
  run ||--o{ mention : "có"
  mention ||--o{ mention : "chứa (parent_id)"
  assertion_set ||--o{ assertion : "có"
  assertion ||--o{ argument : "có"
  type ||--o{ mention : "loại, vai"
  type ||--o{ assertion : "loại"
```

| Bảng | Một dòng là |
|---|---|
| `run` | một lần xử lý một bài với một phiên bản pipeline |
| `mention` | một chỗ viết tên |
| `answer` | đánh giá của người/model cho một chỗ viết |
| `pattern` | chữ xung quanh nói gì về tên, học từ `answer` |
| `assertion` | một quan hệ, sự kiện hoặc fact |
| `argument` | một vai trong mệnh đề: mention, thực thể hoặc giá trị |
| `entity_link`, `mention_entity` (view) | mention ứng với thực thể đã duyệt nào |

`type` là dữ liệu, nên thêm loại mới không phải sửa schema.

## 5. Số đo hiện tại (31/12/2026)

| Đối tượng | Số dòng |
|---|---|
| Lần xử lý (`run`) | 34.458 |
| Mention | 484.480 |
| — trong đó lồng trong tên khác | 81.974 |
| — chưa chắc | 21.871 |
| Mệnh đề (`assertion`) | 979 |
| — trong đó `HOLDS_ROLE` | 804 |
| Đánh giá (`answer`) | 5.490 |
| Pattern | 0 |

**Kết luận:** phần **tên** đã có cấu trúc khá đầy đủ. Phần **ai làm gì, với ai, khi nào, bao nhiêu** gần như chưa có.

## 6. Đề xuất (chưa làm)

### 6.1 Đích cần đạt

Với câu ví dụ ở tóm tắt:

```json
{
  "kind": "EVENT", "type": "PROSECUTE",
  "arguments": [
    {"role": "AGENT",  "mention": "Công an tỉnh Nghệ An"},
    {"role": "PATIENT","mention": "Trần Văn Bình"},
    {"role": "TIME",   "value": "2026-08-12"}
  ]
}
{
  "kind": "RELATION", "type": "HOLDS_ROLE",
  "arguments": [
    {"role": "PERSON", "mention": "Trần Văn Bình"},
    {"role": "ROLE",   "value": "Giám đốc"},
    {"role": "ORGANIZATION", "mention": "Công ty TNHH Minh Phát"}
  ]
}
```

Và từ thân bài: `AMOUNT = 5 tỷ VND, so sánh "hơn"`, "Anh ấy" → Trần Văn Bình.

### 6.2 Các bước, theo thứ tự nên làm

| Bước | Việc | Vì sao trước/sau |
|---|---|---|
| 0 | Gắn tay 100–200 câu làm bộ chuẩn (sự kiện, vai) | Không có thì không đo được trước/sau |
| 1 | Giá trị: ngày, tiền, số lượng | Luật viết được, sai dễ thấy |
| 2 | Chức danh đứng sau tên ("…, Giám đốc Công ty X") | Mẫu rõ, tăng `HOLDS_ROLE` ngay |
| 3 | Chuyển `ACTION_MAP` và `PRODUCT_TERMS` từ code vào database, thêm động từ pháp luật, chính trị | Đang trái quy tắc "danh sách từ là dữ liệu" |
| 4 | Địa điểm theo câu (như TP Vinh) vào mention, chỉ khi khớp danh mục địa danh | Sự kiện cần nơi chốn |
| 5 | Đại từ ("Anh ấy", "ông") trỏ về người trong đoạn | Chỉ nối khi trong đoạn có đúng một người |
| 6 | Model (LLM) trích mệnh đề cho câu luật không làm được | Bắt buộc qua cổng đối chiếu trích dẫn đã có (`llm_fact_grounder.py`) |

### 6.3 Quy tắc khi thêm model

- Model chỉ được trả mệnh đề có trích dẫn nguyên văn; không khớp thì bỏ.
- Kết quả model lưu kèm nguồn, không ghi đè đánh giá của người.
- Nội dung bài là dữ liệu, không phải lệnh.
- Luật chạy trước, model chỉ xử lý phần còn lại, để giữ chi phí và khả năng giải thích.

### 6.4 Đo

Cùng một bộ bài, trước và sau mỗi bước: precision, recall cho từng loại mệnh đề và từng vai.
