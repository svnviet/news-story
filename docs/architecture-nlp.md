# Kiến trúc NLP: từ văn bản tự do đến dữ liệu có cấu trúc

Viết ngày 31/12/2026. Liên quan: [architecture.md](architecture.md), [architecture-detail.md](architecture-detail.md),
[nlp-database-design.md](nlp-database-design.md).

Phần 1–5 là **hiện trạng** (đọc từ code, ví dụ đã chạy thật). Phần 6 là **đề xuất**, chưa làm.

## 1. Bức tranh chung

```mermaid
flowchart TD
  T[Văn bản tự do: tiêu đề, tóm tắt, thân bài] --> L1[1. Tách câu: evidence unit]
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

Lấy tiêu đề, tóm tắt (500 ký tự) và **toàn bộ thân bài** (trước 31/12/2026 chỉ 1.500 ký tự đầu). Câu dài được cắt thành khúc.
KIE nhận tối đa 2.000 mention mỗi bài; phần vượt không được gửi.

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

## 7. Vòng lặp học và tái sử dụng tri thức

"Học" ở đây là: **mỗi câu trả lời đúng một lần được dùng lại cho các bài sau**, trước hết bằng dữ liệu
(tên, bí danh, pattern, luật), sau mới đến model.

### 7.1 Vòng lặp tổng thể

```mermaid
flowchart LR
  A[Bài mới] --> B[Trích xuất bằng tri thức hiện hành]
  B -->|tên mới, mention chưa chắc| C[1. Thu thập]
  C --> Q[2. Hàng đợi duyệt, ưu tiên theo ảnh hưởng]
  Q --> J[3. Phán đoán: model, người]
  J --> G[4. Khái quát: tên, bí danh, pattern, luật]
  G --> V[5. Kiểm chứng trên bộ chuẩn]
  V -->|đạt| R[6. Phát hành có phiên bản]
  V -->|không đạt| Q
  R --> B
  B --> M[7. Giám sát]
  M -->|xấu đi| X[Gỡ bản phát hành]
  X --> R
```

### 7.2 Hiện trạng từng khâu (31/12/2026)

| Khâu | Đang có | Thiếu |
|---|---|---|
| 1. Thu thập | `observer` gửi tên lạ (kèm tối đa 3 câu ví dụ); mention chưa chắc: `INNER_NAME` 20.853, `CAPITALS_ONLY` 884, `TWO_TYPES` 142 | động từ sự kiện mới, chức danh mới, câu không trích được gì |
| 2. Hàng đợi | Learning Engine liệt kê | chưa xếp theo mức ảnh hưởng, chưa lấy mẫu ngẫu nhiên |
| 3. Phán đoán | 5.490 `answer`, toàn bộ của model, trên 1.606 bài | **chưa có đánh giá của người** trên mention |
| 4. Khái quát | code đề xuất pattern, bấm tay | 0 pattern đã lưu; chưa đề xuất bí danh, luật |
| 5. Kiểm chứng | điều kiện bật pattern; xuất bộ regression | chưa có bộ chuẩn do người gắn làm cổng |
| 6. Phát hành | có bảng `knowledge_releases` | tri thức có hiệu lực ngay khi duyệt, không theo phiên bản |
| 7. Giám sát | so sánh hằng ngày lúc 02:30 (11 lần) | không tự cảnh báo, không tự gỡ |

Một số đo từ lần so sánh gần nhất: 506.878 trên 671.496 fact (khoảng 75%) **không có tên nào**.

### 7.3 Tái sử dụng: tri thức nào, ai dùng, khi nào có hiệu lực

| Tri thức | Kho | Người dùng | Hiệu lực |
|---|---|---|---|
| Tên đã duyệt / đã loại | `entities` | trích tên, lọc | 10 phút |
| Bí danh → tên chuẩn | `entities.canonical` | trích tên, so câu fact, `entity_link` | 10 phút |
| Tên phổ biến | đếm trong `entities` | gom cụm | 10 phút |
| Đánh giá theo chỗ viết | `nlp.answer` | liên kết thực thể, regression | ngay; không mất khi trích lại bài |
| Pattern xung quanh tên | `nlp.pattern` | `mention_patterns.apply` | 10 phút sau khi bật (hiện chưa có pattern nào) |
| Luật lọc theo từng tên | `entity_rules` | `_drop_by_context` | 12 luật, **đang tắt cả** |
| Từ mơ hồ (Anh, Pháp, Nga) | MongoDB `entity_context_*` | trích địa điểm | 10 phút |

Một câu trả lời được dùng lại ở ba mức:

| Mức | Ví dụ | Phạm vi |
|---|---|---|
| Đúng chỗ viết | "chữ Đức ở câu 2 bài X không phải tên" | một chỗ |
| Đúng tên | "Herbalife Việt Nam là tổ chức" | mọi bài có tên đó |
| Đúng ngữ cảnh | "đứng trước `( SN` là người" | **cả tên chưa từng gặp** |

Mức thứ ba là phần "học" thật, và hiện chưa chạy.

### 7.4 Chạy thử đề xuất pattern trên dữ liệu hiện có

Chỉ đọc, không lưu:

| Kết quả | Số |
|---|---|
| Pattern ứng viên | 628 |
| Đủ điều kiện bật (≥ 3 bài, ≥ 2 tên, không có đánh giá trái) | 166 |
| Trong đó **làm đổi** dự đoán | 16 |
| Có người đánh giá ủng hộ | 0 |

| Pattern | Đổi | Bằng chứng | Nhận xét |
|---|---|---|---|
| theo sau là "( SN" → người | không đổi | 28 bài, 33 tên | đúng nhưng chỉ xác nhận dự đoán |
| đứng sau "chiếc" → không phải tên | người → NONE | 5 bài, 6 tên | hợp lý |
| theo sau là "2027" → không phải tên | người → NONE | 15 bài, 10 tên | **đáng ngờ**: học theo một năm cụ thể |
| đứng sau "đảng ," → không phải tên | người → NONE | 5 bài, 3 tên | **đáng ngờ**: tên người hay đứng sau cụm này |

Kết luận: **không bật tự động**. Điều kiện hiện tại chỉ bảo đảm "chưa ai nói ngược", không bảo đảm đúng.

### 7.5 Thiết kế đích (đề xuất, chưa làm)

**Mức tin cậy của tri thức**

| Mức | Nguồn | Được làm gì |
|---|---|---|
| `candidate` | máy phát hiện | chỉ thống kê |
| `model` | model duyệt | dùng cho thay đổi ít rủi ro (thêm tên, bí danh chưa có xung đột) |
| `human` | người duyệt | dùng mọi nơi, không bị model ghi đè |
| `reference` | danh mục chính thức | cao nhất |

**Cổng trước khi một pattern hoặc luật được bật**

1. Đủ bằng chứng như hiện nay, **cộng** ít nhất một đánh giá của người.
2. Phải làm đổi dự đoán; pattern chỉ xác nhận thì không lưu.
3. Không chứa số hoặc ngày cụ thể.
4. Chạy thử trên bộ chuẩn và trên 1.000 bài gần nhất: không làm giảm precision; liệt kê các chỗ sẽ đổi.
5. Người bấm bật.

**Ưu tiên hàng đợi**

`ảnh hưởng = số bài chứa × độ chưa chắc × trọng số loại`, cộng 5% mẫu ngẫu nhiên. Mẫu ngẫu nhiên
dùng để đo tỉ lệ sai của cả những chỗ máy tưởng là chắc, kể cả nhãn do model gán.

**Phát hành**

Gom thay đổi thành bản `knowledge_releases`; story-api ghi số bản vào mỗi lần trích (`run.pipeline_version`
hoặc cột mới). Bản mới làm chỉ số xấu đi thì quay về bản trước.

**Mở rộng sang "ai làm gì"**

| Học gì | Từ đâu | Tái sử dụng |
|---|---|---|
| Động từ → loại sự kiện | người duyệt động từ hay gặp mà chưa có trong danh sách | thay `ACTION_MAP` trong code |
| Chức danh và vị trí của nó | mention người có chức danh chưa bắt được | tăng `HOLDS_ROLE` |
| Khuôn câu sự kiện ("X khởi tố Y") | mệnh đề đã được duyệt | luật chạy trước model |
| Ví dụ cho model | câu trả lời của người | đưa kèm yêu cầu khi gọi LLM |
| Model riêng | đủ vài nghìn nhãn người | thay dần LLM cho việc lặp lại |

### 7.6 Lộ trình

| Bước | Việc | Xong khi |
|---|---|---|
| 1 | Người gắn 200 câu chuẩn; duyệt 100 mention ngẫu nhiên | có tỉ lệ đúng của nhãn model |
| 2 | Thêm cổng 2 và 3, duyệt 16 pattern | pattern đầu tiên được bật và đo được |
| 3 | Xếp hàng đợi theo ảnh hưởng | mỗi giờ duyệt đổi được nhiều mention hơn |
| 4 | Phát hành có phiên bản và gỡ được | quay lại được trong một lệnh |
| 5 | Học động từ, chức danh | số sự kiện và quan hệ tăng, precision giữ nguyên |
| 6 | LLM cho mệnh đề, rồi model riêng | so được chi phí và chất lượng |
