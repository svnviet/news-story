# KIE database (PostgreSQL), đọc từ database thật ngày 2026-12-30

## Tên trong bài (schema `nlp`)

```mermaid
erDiagram
    run ||--o{ mention : co
    mention ||--o{ mention : "cha - con"
    type ||--o{ mention : "type_id, role_id"
    type ||--o{ type : "parent_id"
    type ||--o{ answer : "type_id, role_id"
    type ||--o{ pattern : "type_id, role_id"
    run { bigint id PK  text document_id  text pipeline_version }
    mention { bigint id PK  bigint run_id FK  bigint parent_id FK  text text  int start_pos  int end_pos  bigint type_id FK  bigint role_id FK  text uncertain  text left_text  text right_text }
    type { bigint id PK  text family  text code  bigint parent_id FK }
    answer { text document_id PK  int sentence PK  int start_pos PK  text text PK  text reviewer_type  bigint type_id FK  bigint role_id FK }
    pattern { bigint id PK  text left_words  text right_words  text parent_head  text status }
```

`answer` không khoá ngoại tới `mention`: nó trỏ bằng vị trí trong bài, để trích lại bài không làm mất câu trả lời.
`review` (7 dòng) là bảng cũ, không còn dùng.

## Kho tri thức (schema `public`)

```mermaid
erDiagram
    phrases ||--o{ phrase_contexts : "xuat hien trong"
    phrases ||--o{ phrase_relations : "lien quan"
    phrases ||--o| phrase_profiles : "diem"
    phrases ||--o{ phrase_embeddings : "vector"
    phrases ||--o{ phrase_variants : "bien the"
    phrases ||--o{ phrase_concepts : ""
    concepts ||--o{ phrase_concepts : ""
    concepts ||--o{ concept_relations : ""
    concepts ||--o{ knowledge_nodes : ""
    knowledge_nodes ||--o{ knowledge_nodes : "cha - con"
    knowledge_nodes ||--o{ knowledge_node_closure : "moi to tien"
    knowledge_claims ||--o{ knowledge_judgments : "danh gia"
    knowledge_claims ||--o{ knowledge_evidence : "bang chung"
    knowledge_releases ||--o{ knowledge_release_items : "gom"
    context_words ||--o{ context_rules : "luat"
    embedding_models ||--o{ phrase_embeddings : ""
```

Không có khoá ngoại: `entities` (khoá `name, type`), `entity_rules`, `fact_annotations`, `source_documents`,
`context_cases`, `context_classes`, `sync_state`.
