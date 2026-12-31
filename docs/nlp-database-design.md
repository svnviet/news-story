# Thiết kế database mở rộng cho NLP Extraction System

Trạng thái: **bản thiết kế để duyệt. Chưa tạo bảng nào trên dữ liệu thật.** Ngày 2026-12-30.
Cơ sở: đặc tả "NLP Extraction System 1.0" (ba engine), `error-case-design.md`, schema KIE hiện tại.

**Lưu ý:** đo sau khi viết cho thấy story-api đã lưu mention và sự kiện trong `article_extractions`. Không tạo
schema `nlp` như mục 3; xem `nlp-proposal.md` mục 5.

## 1. "Mở rộng vô hạn" nghĩa là gì

| Thêm mới | Cách làm |
|---|---|
| Loại thực thể, sự kiện, quan hệ, vai trò, nguyên nhân lỗi | thêm một dòng |
| Phân cấp loại và khái niệm sâu bao nhiêu cũng được | cha con + bảng closure |
| Thuộc tính riêng của một loại | `attributes` (JSONB), mô tả trong dòng loại |
| Quan hệ giữa bất kỳ hai đối tượng | thêm một dòng `link` |
| Sự kiện hay fact có bao nhiêu thành phần cũng được | `argument` |
| Luật và ngoại lệ lồng nhau | `rule.parent_id` |
| Ngôn ngữ | cột `language` |

Giới hạn thật: **phép so điều kiện mới** (ví dụ "cùng đoạn văn") vẫn cần code; dung lượng phụ thuộc máy
chủ (bảng lớn được chia theo tháng); dữ liệu linh hoạt thì database kiểm tra được ít hơn, nên phần lõi
(id, loại, trạng thái, vị trí, phiên bản) vẫn là cột cố định.

## 2. Phân chia

Một Postgres, ba schema. Mỗi engine chỉ ghi schema của mình; tham chiếu chéo bằng id, engine khác đọc qua API.

| Schema | Engine | Chứa |
|---|---|---|
| `kie` | Knowledge Intelligence | loại, đối tượng tri thức, cách viết, quan hệ, luật, phiên bản |
| `nlp` | NLP Processing | lần xử lý, mention, sự kiện / quan hệ / fact và thành phần |
| `learn` | Learning | case lỗi, nhiệm vụ gán nhãn, nhãn, lần thử sửa |

## 3. Schema

```sql
CREATE SCHEMA kie; CREATE SCHEMA nlp; CREATE SCHEMA learn;

-- Mọi "loại" là dữ liệu. kind: ENTITY, PHRASE, CONCEPT, EVENT, RELATION, ROLE, RULE, ERROR_CAUSE, ...
CREATE TABLE kie.type (
    id         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    kind       text NOT NULL,
    code       text NOT NULL,
    parent_id  bigint REFERENCES kie.type,          -- COMPANY là con của ORGANIZATION
    attribute_schema jsonb NOT NULL DEFAULT '{}',
    status     text NOT NULL DEFAULT 'active',
    UNIQUE (kind, code)
);

-- Thực thể, cụm từ, khái niệm: cùng một bảng, khác loại
CREATE TABLE kie.item (
    id         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    type_id    bigint NOT NULL REFERENCES kie.type,
    canonical  text NOT NULL,
    attributes jsonb NOT NULL DEFAULT '{}',
    status     text NOT NULL DEFAULT 'candidate',
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ON kie.item (type_id, status);

-- Cách viết và tên gọi khác. Một cách viết có thể trỏ tới nhiều đối tượng (đa nghĩa)
CREATE TABLE kie.surface (
    item_id    bigint NOT NULL REFERENCES kie.item,
    language   text NOT NULL DEFAULT 'vi',
    text       text NOT NULL,
    normalized text NOT NULL,
    PRIMARY KEY (item_id, language, text)
);
CREATE INDEX ON kie.surface (language, normalized);

-- Đồ thị tri thức và cây khái niệm
CREATE TABLE kie.link (
    id         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    from_id    bigint NOT NULL REFERENCES kie.item,
    to_id      bigint NOT NULL REFERENCES kie.item,
    type_id    bigint NOT NULL REFERENCES kie.type,
    attributes jsonb NOT NULL DEFAULT '{}',
    valid_from date, valid_to date,
    status     text NOT NULL DEFAULT 'candidate'
);
CREATE INDEX ON kie.link (from_id, type_id);
CREATE INDEX ON kie.link (to_id, type_id);

-- Cây luật. Luật không bị sửa hay xoá: thêm con (ngoại lệ) hoặc tắt
CREATE TABLE kie.rule (
    id         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    parent_id  bigint REFERENCES kie.rule,
    type_id    bigint NOT NULL REFERENCES kie.type,
    anchor     text NOT NULL DEFAULT '',            -- cách viết để tra nhanh; rỗng = mọi mention
    condition  jsonb NOT NULL,
    action     jsonb NOT NULL,
    priority   integer NOT NULL DEFAULT 0,
    reviewer_type text NOT NULL,
    status     text NOT NULL DEFAULT 'candidate',
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ON kie.rule (anchor) WHERE status = 'active';
CREATE INDEX ON kie.rule (parent_id);

-- Lịch sử chỉ thêm, và các bản phát hành
CREATE TABLE kie.release (
    version    bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    note       text NOT NULL DEFAULT '',
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE kie.change (
    id         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    version    bigint REFERENCES kie.release,       -- trống: chưa phát hành
    object     text NOT NULL, object_id bigint NOT NULL,
    before     jsonb, after jsonb,
    reason     text NOT NULL, author text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ON kie.change (object, object_id);

CREATE TABLE nlp.run (
    id         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    document_id text NOT NULL,                      -- id bài báo ở hệ thống nguồn
    language   text NOT NULL,
    pipeline_version text NOT NULL,
    knowledge_version bigint,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ON nlp.run (document_id);

-- Một lần xuất hiện. parent_id cho phép tách cụm: "bức ảnh Trần Mai" -> "bức ảnh" + "Trần Mai"
CREATE TABLE nlp.mention (
    id         bigint GENERATED ALWAYS AS IDENTITY,
    created_at timestamptz NOT NULL DEFAULT now(),
    run_id     bigint NOT NULL,
    parent_id  bigint,
    field      text NOT NULL,                       -- title, summary, content, caption
    start_pos  integer NOT NULL, end_pos integer NOT NULL,
    text       text NOT NULL,
    type_id    bigint,                              -- là gì
    role_id    bigint,                              -- làm gì ở đây (nhân vật, người chụp ảnh)
    item_id    bigint,                              -- đối tượng đã liên kết, có thể trống
    confidence real,
    decision   text NOT NULL,                       -- ACCEPTED, UNCERTAIN, REJECTED
    method     jsonb NOT NULL DEFAULT '{}',         -- model, luật đã dùng
    PRIMARY KEY (created_at, id)
) PARTITION BY RANGE (created_at);
CREATE TABLE nlp.mention_default PARTITION OF nlp.mention DEFAULT;
CREATE INDEX ON nlp.mention (run_id);
CREATE INDEX ON nlp.mention (item_id);
CREATE INDEX ON nlp.mention (text, type_id);

-- Sự kiện, quan hệ, fact: cùng một cấu trúc
CREATE TABLE nlp.assertion (
    id         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    run_id     bigint NOT NULL REFERENCES nlp.run,
    type_id    bigint NOT NULL,
    attributes jsonb NOT NULL DEFAULT '{}',         -- thời gian, số tiền, ...
    evidence   jsonb NOT NULL,                      -- đoạn văn: field, start, end
    confidence real,
    verification text NOT NULL DEFAULT 'EXTRACTED'  -- EXTRACTED, VERIFIED, CONFLICTING
);
CREATE INDEX ON nlp.assertion (run_id);
CREATE INDEX ON nlp.assertion (type_id);

CREATE TABLE nlp.argument (
    assertion_id bigint NOT NULL REFERENCES nlp.assertion ON DELETE CASCADE,
    ordinal    integer NOT NULL,
    role_id    bigint NOT NULL,                     -- chủ thể, đối tượng, địa điểm, ...
    mention_id bigint,
    item_id    bigint,
    value      jsonb,
    PRIMARY KEY (assertion_id, ordinal),
    CHECK (num_nonnulls(mention_id, item_id, value) >= 1)
);
CREATE INDEX ON nlp.argument (item_id);

CREATE TABLE learn.error_case (
    id         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    signature  text NOT NULL UNIQUE,                -- gom lỗi trùng
    target     text NOT NULL,                       -- mention, assertion, classification, ...
    cause_id   bigint,
    status     text NOT NULL DEFAULT 'DETECTED',
    occurrences bigint NOT NULL DEFAULT 1,
    severity   smallint NOT NULL DEFAULT 0,
    created_at timestamptz NOT NULL DEFAULT now(),
    resolved_at timestamptz
);
CREATE INDEX ON learn.error_case (status, occurrences DESC);

CREATE TABLE learn.annotation_task (
    id         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    case_id    bigint REFERENCES learn.error_case,
    target     text NOT NULL, target_id bigint NOT NULL,
    status     text NOT NULL DEFAULT 'OPEN',
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ON learn.annotation_task (status);

-- Nhãn chỉ thêm, tách khỏi dự đoán
CREATE TABLE learn.annotation (
    id         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    task_id    bigint REFERENCES learn.annotation_task,
    target     text NOT NULL, target_id bigint NOT NULL,
    label      jsonb NOT NULL,
    reviewer_type text NOT NULL, reviewer text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ON learn.annotation (target, target_id);

CREATE TABLE learn.case_event (
    id         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    case_id    bigint NOT NULL REFERENCES learn.error_case,
    event      text NOT NULL,                       -- đổi trạng thái, thử sửa, kết quả test
    data       jsonb NOT NULL DEFAULT '{}',
    author     text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ON learn.case_event (case_id);
```

## 4. Ví dụ

| Câu | `nlp.mention` |
|---|---|
| "Trần Mai là giám đốc công ty." | "Trần Mai": PERSON, vai SUBJECT |
| "Ảnh: TRẦN MAI" | "TRẦN MAI": PERSON, vai PHOTOGRAPHER |
| "bức ảnh Trần Mai" | cụm cha "bức ảnh Trần Mai"; con "bức ảnh" (OBJECT) và "Trần Mai" (PERSON) |

Luật chú thích ảnh, một dòng cho mọi tên:

```json
{"anchor": "", "condition": {"all": [{"before_ends_with": "Ảnh:"}]}, "action": {"set_role": "PHOTOGRAPHER"}}
```

## 5. Chuyển từ KIE hiện tại

Không viết lại, không xoá. Bảng mới đặt cạnh bảng cũ.

| Bảng cũ | Sang |
|---|---|
| `entities` | `item` + `surface` |
| `phrases`, `phrase_variants` | `item` (loại PHRASE) + `surface` |
| `concepts`, `concept_relations`, `knowledge_nodes` | `item` + `link` |
| `entity_rules`, `context_rules` | `rule` |
| `knowledge_judgments` | `learn.annotation` |

Thứ tự: (1) `type`, `run`, `mention` và ghi mention song song, không đổi kết quả; (2) `error_case`,
`annotation`; (3) `rule` dạng cây, so kết quả cũ và mới trên cùng bài; (4) chuyển `entities` sang `item`;
(5) sự kiện, quan hệ, fact.

## 6. Còn phải quyết

1. Lưu mention cho mọi bài hay chỉ bài có case? Mọi bài thì bảng lớn rất nhanh.
2. Giữ mention bao lâu? Chia theo tháng cho phép bỏ tháng cũ, trừ mention thuộc case.
3. Khi tạo bảng thật phải thêm: tạo partition theo tháng, trigger closure cho cây loại và cây luật, chặn vòng.
4. MONEY, DATE là giá trị; POSITION là vai trò. Đề xuất không coi là thực thể như trong đặc tả.

## Đã tạo ngày 2026-12-30

Schema `nlp` trong Postgres của KIE: `type`, `run`, `mention`, `review` (`KIEEngine/kie/nlp_schema.sql`, truy vấn
trong `kie/repositories/mention.py`). Khác bản thiết kế trên: loại và vai nằm ở `nlp.type`, `mention` chưa chia
phân vùng (để `parent_id` có khoá ngoại), chưa có `assertion`, `argument`. Đã nạp 200 bài chuẩn (1.842 mention,
bản chạy `gold-2026-12-30`).

story-api ghi vào đây qua `POST /v1/mentions` sau khi lưu mỗi bản trích (`pipeline/entity/mention_sink.py`); KIE lỗi
thì trích xuất vẫn chạy, ghi bù bằng `python send_mentions.py --hours 24`. MongoDB vẫn giữ `entity_mentions` cũ.
