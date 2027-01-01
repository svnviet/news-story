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

Lấy tiêu đề, tóm tắt (500 ký tự) và **1.500 ký tự đầu thân bài**. Câu dài được cắt thành khúc.
Ngày 31/12/2026 đã thử đọc toàn bộ thân bài (commit `c63ca27`): số thực thể tăng, nhưng thời gian một việc
gom cụm tăng từ khoảng 40 lên 90 giây, nên máy chủ đã quay về mức cũ. Chưa rõ nguyên nhân.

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
3. Không học theo một số cụ thể: số, năm, ngày được khái quát thành `NUMBER`, `YEAR`, `DATE` rồi mới đo.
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

### 7.7 Gom trường hợp giống nhau trước khi duyệt

**Đang có:** `error_cases` gom câu trả lời theo (loại đoán, loại đúng) kèm chữ đứng cạnh. Chỉ gom **sau** khi đã trả lời.
`SemanticService` có trong KIE nhưng tắt vì chưa cấu hình model.

**Bổ sung:** gom **trước** khi duyệt, mỗi loại trường hợp một khóa riêng:

| Loại | Khóa gom | Bước sau |
|---|---|---|
| Từ vựng | dạng chuẩn hóa (hoa thường, dấu, viết tắt) | không cần embedding |
| Thực thể | tên, chữ đầu tên dài, chữ hai bên | gộp biến thể |
| Câu sự kiện | từ kích hoạt, chủ động hay bị động, thứ tự loại thực thể | embedding, khi khóa cấu trúc không đủ |

Người duyệt một nhóm: xem 3-5 ví dụ khác nhau nhất. Kết quả **không** tự áp cho cả nhóm; mỗi câu chỉ được
tính khi khớp pattern đã qua cổng. Embedding chỉ bật sau khi đo được nó gom đúng hơn khóa cấu trúc, và đo
được thời gian, bộ nhớ trên máy chủ.

### 7.8 Biến nhãn thành tri thức (promotion)

Hiện trả lời một mention chỉ ghi `nlp.answer`; không tự tạo tên, bí danh hay luật.

| Nhãn được xác nhận | Tri thức tạo ra | Kho | Điều kiện |
|---|---|---|---|
| Tên mới | thực thể | `entities` | 1 người, hoặc model trên ≥ 3 bài |
| Cách viết khác | bí danh | `entities.canonical` | không trỏ tới hai tên; luôn cần người nếu là chữ viết tắt |
| Không phải tên | tên bị loại (theo tên + loại) | `entities` | đúng mọi ngữ cảnh; nếu không thì tạo luật ngữ cảnh |
| Nghĩa của từ mơ hồ | term sense, luật ngữ cảnh | `entity_context_*` | qua kiểm tra xung đột lúc thêm |
| Cụm tương đương | quan hệ ngữ nghĩa | `concepts` | người duyệt |
| Chữ xung quanh quyết định loại | mention pattern | `nlp.pattern` | các cổng ở 7.5 |
| Động từ sự kiện | trigger | bảng mới, thay `ACTION_MAP` | ≥ 3 bài, có người duyệt |
| Câu sự kiện | khuôn sự kiện | bảng mới | xem 7.9 |

Mỗi tri thức ghi lại **câu trả lời nào sinh ra nó**. Khi một nhãn bị sửa, tìm được và gỡ được tri thức
tương ứng. Cơ chế nằm trong Learning Engine, không cần service mới.

### 7.9 Học vai trong sự kiện

**Trước 31/12:** vai gán theo vị trí (trước động từ là `SUBJECT`, sau là `OBJECT`), nên câu bị động bị sai.

**Đã sửa trong code** (chưa chạy trên production), `backend/pipeline/features/assertions.py`:

| Câu | Vai gán |
|---|---|
| Công an ra mắt X | Công an = `AGENT`, X = `PATIENT` |
| X được Công an ra mắt | X = `PATIENT`, Công an = `AGENT` |
| X được ra mắt bởi Công an | X = `PATIENT`, Công an = `AGENT` |
| X được phép đầu tư; X bị cơ quan điều tra khởi tố | chỉ ghi `PARTICIPANT`, không đoán |

Câu bị động chỉ được đọc khi giữa "bị"/"được" và động từ không có gì ngoài tên. Vai của mệnh đề nằm trong
nhóm `argument`, tách với vai của mention (`role`), nên tên trùng không lẫn trong database.

**Bổ sung, theo thứ tự:**

1. ~~Luật nhận câu bị động~~ (xong, xem bảng trên). Còn thiếu: bộ động từ pháp luật như "khởi tố".
2. Lưu đánh giá mệnh đề (tương tự `nlp.answer`): trigger, tác nhân, đối tượng, thời gian, nơi, giá trị.
3. Người duyệt 200 mệnh đề làm bộ chuẩn.
4. Từ đó đề xuất khuôn `AGENT + khởi tố + PATIENT`, `PATIENT + bị + AGENT + khởi tố`.
5. Câu không khớp khuôn mới gọi LLM.

Vai mặc định của mention vẫn tên là `SUBJECT`, dễ gây hiểu nhầm khi đọc. Đổi thành `STANDALONE_MENTION`
là đổi dữ liệu đã lưu, cần dry run và sao lưu; chưa làm.

Thực thể chỉ xuất hiện ở mức câu (ví dụ TP Vinh) phải dùng được làm `LOCATION` của sự kiện, dù không vào
danh sách thực thể của bài.

### 7.10 Cách ly bản phát hành

**Đang có:** lần đánh giá hằng ngày tạo `knowledge_releases`, chụp tên đã duyệt, cụm từ, khái niệm.
**Không thành phần nào đọc bản chụp này.** Production đọc thẳng dữ liệu đang duyệt.

| Tầng | Là gì | Ai đọc |
|---|---|---|
| Working | đang học, đang duyệt | Learning Engine |
| Validated | đã qua cổng và bộ chuẩn | người bấm phát hành |
| Published | bản chụp bất biến, có số | **chỉ production** |

Bản chụp phải thêm: bí danh, tên bị loại, pattern, luật ngữ cảnh, trigger. API trả tri thức theo số bản;
mỗi lần trích ghi số bản đã dùng; quay lại bằng cách đổi số bản đang phát hành.

**Cổng phát hành** gồm cả chất lượng và **tốc độ**: chạy cả đường xử lý (trích và gom cụm) trên mẫu cố định,
không chậm hơn bản trước quá mức cho phép. Đo riêng một bước là chưa đủ (bài học từ `c63ca27`).

### 7.11 Rủi ro và thứ tự làm

| Rủi ro | Xử lý |
|---|---|
| KIE từ chối cả yêu cầu khi quá 2.000 mention | đếm và cảnh báo; với mức 1.500 ký tự hiện tại hiếm khi chạm |
| 5.490 `answer` đều của model | bộ chuẩn do người gắn làm trước mọi việc khác |
| 506.878 fact không có tên | lấy mẫu phân loại: thiếu tên, hay câu vốn không có tên |
| Tri thức sai lan rộng | truy vết nguồn (7.8) và gỡ bản phát hành (7.10) |

Thứ tự này thay cho bảng ở 7.6:

| Bước | Việc | Xong khi |
|---|---|---|
| 1 | Bộ chuẩn do người gắn: 200 câu thực thể, 200 mệnh đề | có precision, recall của hiện trạng |
| 2 | Cách ly bản phát hành (7.10) | duyệt dữ liệu không đổi production cho tới khi phát hành |
| 3 | Promotion cho tên, bí danh, pattern, có truy vết (7.8) | một nhãn đi tới production qua cổng |
| 4 | Sửa vai câu bị động, lưu đánh giá mệnh đề (7.9) | đúng vai trên bộ chuẩn tăng |
| 5 | Gom trường hợp theo khóa cấu trúc (7.7) | mỗi giờ duyệt phủ nhiều mention hơn |
| 6 | Trigger và khuôn sự kiện, rồi embedding và LLM | tăng recall, không giảm precision, không chậm đi |

### 7.12 Kết quả đo ngày 31/12/2026

Đã sửa ba việc trong code, chưa khởi động lại dịch vụ nào:

1. Vai sự kiện theo chủ động, bị động (7.9).
2. Pattern khái quát số và năm thành `_number_`, `_year_` (Learning Engine, KIE, story-api đọc giống nhau).
3. Chỉ đề xuất pattern làm **đổi** dự đoán.

**Trích tên, bộ chuẩn 200 bài** (100 bài test, nhãn do model, chưa có người kiểm). Công cụ:
`backend/measure_ner.py`; kết quả: `baselines/ner-2026-12-31.json`.

| Đường | Precision | Recall | F1 | So với trước khi sửa |
|---|---|---|---|---|
| cluster | 85,6 | 55,7 | 67,5 | không đổi |
| facts | 74,1 | 66,3 | 70,0 | không đổi |
| article | 70,9 | 62,3 | 66,3 | không đổi |
| mention | 47,9 | 63,9 | 54,8 | không đổi |

Ba việc trên không đụng tới trích tên, nên điểm giữ nguyên là đúng như mong đợi.

**Đề xuất pattern** trên 5.490 câu trả lời:

| | Trước | Sau |
|---|---|---|
| Ứng viên | 628 | 104 |
| Đủ điều kiện bật | 166 | 14 |
| Trong đó làm đổi dự đoán | 16 | 14 |
| Có người đánh giá | 0 | 0 |

Pattern học theo năm "2027" không còn đủ điều kiện. Pattern "đảng ," vẫn còn: cổng người duyệt chưa làm.

**Vai sự kiện** trên 414 bài thật (ưu tiên tiêu đề có "bị"/"được", nên không phải tỉ lệ chung):

| | Trước | Sau |
|---|---|---|
| Sự kiện gửi được | 204 | 204 |
| Vai cho người, tổ chức | `SUBJECT` 86, `OBJECT` 38 | `AGENT` 72, `PATIENT` 41, `PARTICIPANT` 11 |

Chưa có bộ chuẩn mệnh đề nên **không biết vai đúng bao nhiêu phần trăm**. Xem mẫu thì lỗi lớn hơn nằm ở
phát hiện sự kiện: "mua bán trái phép hóa đơn" thành sự kiện bán, "vua bán tải" cũng vậy.

**Chưa làm:** bộ chuẩn do người gắn, cách ly bản phát hành, promotion, đánh giá mệnh đề, gom trường hợp.

### 7.13 Duyệt mẫu ngày 31/12/2026 (model duyệt, không phải người)

Mẫu ngẫu nhiên từ bài thật, chỉ đọc. Người duyệt là Claude Sonnet 5.6, nên **không dùng làm bộ chuẩn
của người**. Chỉ chấm cái đã trích ra, chưa đo cái bị bỏ sót. File có nội dung bài nằm ngoài repo:
`~/news-story-backups/review-2026-12-31/`.

| Mention (100) | Đúng | Sai | Không chắc |
|---|---|---|---|
| Địa danh | 36 | 0 | 0 |
| Tổ chức | 29 | 2 | 2 |
| Người | 17 | 11 | 0 |
| Gắn là "không phải tên" | 2 | 1 | 0 |

Loại người sai nhiều nhất: thương hiệu, sản phẩm, địa điểm bị gắn là người (Abbott, Ensure Gold, Thảo
Cầm Viên Sài Gòn, TP Hồ Chí Minh, Nam sinh "Bách Khoa"), và tên bị cắt ("Vương Ngọc Lan" còn "Ngọc Lan").
Mention lấy tối đa 4 mỗi bài nên một lỗi có thể lặp: 11 lỗi người là 8 tên khác nhau.

| Mệnh đề | Đúng | Sai |
|---|---|---|
| Sự kiện có thật, đúng loại (35) | 21 | 14 |
| Vai người, tổ chức trong sự kiện (38 đối số) | 8 | 30 |
| Chức vụ (15) | 4 | 6, thêm 5 chỉ là quân hàm hoặc học hàm |

- Sự kiện sai do: động từ dùng theo nghĩa khác ("bán dâm", "chống bán phá giá", "người mua"), bỏ qua phủ
  định ("chưa ban hành"), và đoạn liệt kê tiêu đề tin liên quan dính vào bài.
- Chức vụ sai phần lớn vì "Ông", "Anh" bị coi là chức vụ.

**Lỗi tìm thấy khi duyệt: số câu đánh lại từ 0 ở mỗi đoạn văn.** Mention và mệnh đề định vị câu bằng
(trường, số câu), nên tên ở đoạn khác bị gộp vào. Chạy lại 42 bài với số câu duy nhất: 7 trên 54 quan hệ
chức vụ đổi (gắn thêm tổ chức của đoạn khác, ví dụ Reuters thành tổ chức của một tổng thống); 35 sự kiện
không đổi. Khóa lưu trong `nlp` cũng theo (trường, số câu). Đã sửa trong code, xem 7.14.

### 7.14 Danh sách từ nằm trong KIE (đang chạy từ 31/12/2026)

Bảng `nlp.word` (`KIEEngine/kie/words_schema.sql`), API `GET`/`POST /v1/words`, story-api đọc mỗi 10 phút (`pipeline/entity/words.py`).
MongoDB không đổi.

| Loại | Dùng để | Số từ chạy thử |
|---|---|---|
| `ACTION` | động từ thành sự kiện | 17 (chép từ code) |
| `NOT_ACTION` | cụm mang nghĩa khác ("bán phá giá") | 7 |
| `NEGATION` | phủ định đứng trước, cách tối đa 2 từ | 9 |
| `PASSIVE`, `PASSIVE_AGENT` | câu bị động | 2, 1 |
| `HONORIFIC` | xưng hô, không phải chức vụ | 8 |

Khi KIE chưa có từ: động từ dùng danh sách trong code; không có phủ định, xưng hô thì như trước; không có
từ bị động thì vai là `PARTICIPANT` (không đoán).

Số câu trong khóa mention giờ đánh theo đơn vị trong cả trường, không đánh lại mỗi đoạn.

Đo trên đúng mẫu ở 7.13:

| | Trước | Sau |
|---|---|---|
| Sự kiện đúng / tổng | 21 / 35 | 21 / 29 |
| Quan hệ chức vụ của 42 bài | 54 | 47 |

6 sự kiện bị bỏ đều là sự kiện chấm sai; 4 "chức vụ" là "Ông", "Anh" bị bỏ. **Danh sách từ được chọn từ
chính các lỗi của mẫu này, nên con số lạc quan**; cần một mẫu mới để biết mức thật. Vai ai làm, ai chịu
và tên người bị gắn nhầm chưa sửa trong đợt này.

Đã áp dụng: tạo bảng, nạp 44 từ, khởi động lại KIE và story-api. Tốc độ xử lý sau đó 1,30 job/phút,
trung vị 37 giây (trước đó 1,43 và 36 giây; mẫu 16 và 30 job).

### 7.15 Đo cách gom cụm hiện tại, ngày 01/01/2027 (model gắn nhãn)

Bài đăng từ 28/12 đã được gom (7.885 bài, 5.641 cụm, 1.240 cụm có từ 2 bài). Claude Sonnet 5.6 gắn nhãn
200 cặp, không biết cặp thuộc nhóm nào, chỉ đọc tiêu đề và đầu tóm tắt. Nhãn: cùng sự việc, liên quan
nhưng việc khác, khác hẳn. File nằm ngoài repo: `~/news-story-backups/cluster-gold-2027-01-01/`.

| Cặp đang **chung cụm** (100) | Số cặp |
|---|---|
| Cùng sự việc | 73 |
| Liên quan nhưng việc khác | 15 |
| Khác hẳn | 12 |

Gom nhầm chủ yếu ở bài có tiêu đề theo khuôn: xổ số khác ngày, nhận định trận khác, thời tiết khác ngày,
lãi suất khác số tiền, "lời khuyên trồng ..." khác cây. Cặp lấy đều theo cụm, phần lớn là cụm 2 bài.

| Cặp giống nhau nhưng **khác cụm** | Lấy mẫu | Cùng sự việc | Số cặp ứng viên |
|---|---|---|---|
| Giống cao (từ 0,55) | 34 | 34 | 59 |
| Giống vừa (0,40–0,55) | 33 | 29 | 227 |
| Giống thấp (0,25–0,40) | 33 | 23 | 897 |

Ước tính khoảng 880 cặp cùng sự việc đang bị tách. Đây là mức tối thiểu: chỉ tính bài giống nhất trong
48 giờ của mỗi bài, độ giống tính bằng TF-IDF tiêu đề và tóm tắt (độc lập với bộ gom). Trong 86 cặp bị
tách của mẫu: 1 cặp đã nằm chung một cluster group; 49 cặp khác chuyên mục (chưa kiểm chứng đó có phải
nguyên nhân). Bài còn trong hàng chờ gom không được tính.
