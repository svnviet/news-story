# Kiến trúc hệ thống news-story

Chi tiết từng trường hợp kèm ví dụ: [architecture-detail.md](architecture-detail.md).
Luồng NLP từ văn bản tự do đến dữ liệu có cấu trúc: [architecture-nlp.md](architecture-nlp.md).

Cập nhật 31/12/2026, đọc từ code và dịch vụ đang chạy trên nhánh `feat/template-creator` (nhiều phần chưa commit).

## 1. Hệ thống làm gì

Nhận tin đã chuẩn hóa từ `news-collection`, gom thành cụm sự kiện, kiểm chứng fact, lập kịch bản (Script Plan),
rồi đăng video qua các dịch vụ khác. Viết lời đọc, TTS và dựng video thuộc `news-vimo-ai`. Upload thuộc
`yb-integration`.

```mermaid
flowchart LR
  NC[news-collection] -->|source items| SA[story-api]
  SA <--> M[(MongoDB core / ml)]
  SA <-->|tên đã duyệt, mention| KIE[KIE Engine]
  KIE <--> PG[(Postgres kie-postgres)]
  LE[Learning Engine] <--> KIE
  TC[TemplateCreator] -->|template YAML| SA
  UI[Dashboard] -->|/story-api/| SA
  SA -->|StoryPlan| VM[news-vimo-ai]
  VM -->|video| SA
  SA -->|publish| YB[yb-integration: YouTube / Facebook]
  SA -.telemetry.-> OBS[OBS platform]
```

## 2. Thành phần

| Thành phần | Thư mục | Việc | Cổng | Chạy bằng |
|---|---|---|---|---|
| story-api | `backend/` | API, pipeline, worker nền (Python, FastAPI) | 127.0.0.1:8003 | `news-story-api.service` |
| Dashboard | `frontend/` | Giao diện React, chỉ gọi story-api | 127.0.0.1:8004 | `news-story-ui.service` (Caddy) |
| KIE Engine | `KIEEngine/` | Kho tri thức: tên thực thể, mention, quy tắc ngữ cảnh, pattern | 127.0.0.1:8010 | `kie-engine.service` |
| Learning Engine | `LearningEngine/` | Người/model duyệt hàng đợi, so sánh chất lượng | 127.0.0.1:8020 | `learning-engine.service` |
| TemplateCreator | `TemplateCreator/` | Video mẫu → nháp template kịch bản, người duyệt | 127.0.0.1:8030 | chạy tay (chưa có unit) |
| OBS platform | repo khác | Nhận log/metric qua `svn-obskit` | 127.0.0.1:8001 | Docker |

`news-story-frontend.service` (vite preview) đang ở trạng thái `failed`; dashboard thật do `news-story-ui` phục vụ.

## 3. Triển khai

- Máy chạy: WSL2, dịch vụ `systemd --user`. Thư mục làm việc chính là bản đang chạy, **database là production**.
- MongoDB ở máy xa, đi qua SSH tunnel `nlp-mongo-tunnel` (cổng 27017).
- Postgres của KIE: container `kie-postgres` (pg16 + pgvector), chỉ mở `127.0.0.1:5440`.
- Vào từ ngoài:
  - `story.vimob.sbs` → Cloudflare Tunnel → Caddy 8004 (giao diện và `/story-api/` → 8003).
  - `news-story-reverse-tunnel`: nginx ở máy cũ → 8003.
- `kie-refresh.timer` chạy 02:30 hằng ngày: đồng bộ, khai thác, đánh giá, rồi Learning Engine so sánh.
- `deploy/windows/` là cách chạy khác trên Windows.

## 4. Phân lớp trong backend

```
api/ → services/ → repositories/ (collection của mình) + clients/ (dịch vụ khác) → DB / dịch vụ
                      ↑
                 pipeline/ (logic xử lý) · policy/ (ngữ cảnh riêng) · settings/
```

- `api/`: nhận request, gọi một service, trả kết quả. Không truy vấn DB.
- `repositories/`: mỗi collection một lớp.
- `clients/`: mỗi dịch vụ ngoài một lớp (KIE, vimo, youtube integration, news-collection, ảnh, shortlink...).

### Vòng lặp nền trong story-api

Chạy trong cùng tiến trình, được `run_supervised` khởi động lại nếu lỗi:

| Vòng lặp | Việc |
|---|---|
| story-pipeline | trích xuất, gom cụm, kiểm chứng, context/FactSheet, văn bản chính sách |
| auto-publish | chọn cụm theo lịch, tạo video, đối soát video và recap |
| football-publish | đăng video bóng đá đã dựng |
| google-trends | lấy từ khóa xu hướng |
| group-proposal | đề xuất và duy trì nhóm cụm |
| policy | cụm tin chính sách |
| recap weekly | tạo nháp tổng kết tuần |

## 5. Luồng xử lý tin

```mermaid
flowchart TD
  S[source_items] --> E[Trích xuất bài: câu, thực thể, sự kiện]
  E -->|article_extractions| M[(MongoDB)]
  E -->|mention, assertion| K[(KIE nlp.*)]
  E --> C[Gom cụm]
  C -->|story_clusters, cluster_memberships| M
  C --> V[Kiểm chứng]
  V --> F[Context và FactSheet]
  F --> P[Script Plan]
  P --> SP[StoryPlan → vimo-ai]
```

- Hàng đợi bền trong MongoDB (`cluster_jobs`, `verification_jobs`, `context_jobs`, ...).
- Một lượt worker chạy lần lượt: gom cụm (có trích xuất bài) → kiểm chứng → context → văn bản chính sách.
- Trích xuất fact chạy tại máy, không dùng LLM. Mỗi câu fact phải qua cổng đối chiếu trích dẫn.
- Script Plan chỉ chọn fact, mức chắc chắn, nguồn và thời lượng. Không viết lời đọc.

### Gom cụm (`pipeline/clustering/`)

1. `CandidateFinder` lấy cụm ứng viên theo khóa (tên và câu fact) và từ tiêu đề.
2. `SimilarityCalculator` chấm điểm và phát hiện mâu thuẫn. Điểm tiêu đề và chuyên mục chỉ để xếp hạng.
3. `link_evidence` quyết định: hai bài liên kết khi có ít nhất 2 câu fact giống nhau hoặc 2 tên không phổ biến chung (hoặc gần như cùng tiêu đề); có mâu thuẫn thì không liên kết.
4. Bài vào cụm khi liên kết với ít nhất 30% thành viên được so.

Danh sách tên phổ biến lấy từ KIE, làm mới mỗi 10 phút.

## 6. Tên thực thể và KIE

Có **hai bộ trích xuất tên**, có thể cho kết quả khác nhau:

| Bộ | Dùng cho |
|---|---|
| `pipeline/preprocessing` (`VietnameseNormalizer`) | gom cụm |
| `pipeline/entity` | thực thể, mention của bài viết |

Cả hai đọc danh sách tên đã duyệt/đã loại: từ điển MongoDB cộng với KIE, **KIE thắng** khi trùng, làm mới mỗi 10 phút.
Không có `KIE_URL`/`KIE_API_KEY` hoặc KIE lỗi thì story-api chạy tiếp bằng từ điển cục bộ.

```mermaid
flowchart LR
  A[Bài viết] --> X[Trích xuất]
  X -->|mention, assertion| N[(nlp.run / mention / assertion)]
  X -->|tên mới gặp| EN[(entities: candidate)]
  R[Người / model duyệt] -->|answer, label| EN
  R --> AN[(nlp.answer)]
  EN -->|approved, rejected, tên phổ biến| X
```

Quy tắc duyệt:
- Quyết định của người đứng trên model, không bị model ghi đè.
- Nhãn của model lưu tách khỏi dự đoán.
- Thực thể định danh bằng `(tên, loại)`: hai người trùng tên là một thực thể.
- Mention lồng nhau (tên con trong tên dài) trỏ tới `parent_id`.

## 7. Dữ liệu

| Kho | Nội dung chính |
|---|---|
| MongoDB `core` | bài nguồn, trích xuất, cụm, fact sheet, script plan, job video, lịch đăng |
| MongoDB `ml` | dữ liệu học (ví dụ script outline) |
| Postgres KIE, schema `public` | `entities`, từ vựng, khái niệm, cây tri thức, quy tắc ngữ cảnh |
| Postgres KIE, schema `nlp` | `type`, `run`, `mention`, `answer`, `pattern`, `assertion`, `argument` |
| Postgres `learning` | `labels`, `comparisons` |

Toàn văn bài báo chỉ ở MongoDB. KIE giữ chữ của mention và vài từ xung quanh.

## 8. Ra video và đăng

1. Dashboard hoặc auto-publish chọn cụm.
2. `pipeline/video` dựng StoryPlan từ Script Plan và template (`pipeline/scripting/templates/*.yaml`).
3. vimo-ai viết lời, TTS, dựng. Tiến độ về qua webhook hoặc poll.
4. `yb-integration` upload YouTube/Facebook.

## 9. Điểm yếu đã biết

| Vấn đề | Trạng thái |
|---|---|
| Snapshot chỉ có dòng "Your browser does not support the video tag" làm `content_similarity` = 1.0; cụm cũ (luật cũ) bị gộp sai | Luật mới không gộp như vậy; cụm cũ còn nguyên, snapshot rác chưa lọc |
| Một số bài cùng tiêu đề bị tách nhiều cụm (137 nhóm trong 60.000 bài mới nhất; là cận trên) | Chưa đo chính xác |
| Hai bộ trích xuất tên song song | Chưa hợp nhất |
| Nhãn tên phần lớn do model gán, người chưa kiểm | Cần lấy mẫu kiểm |
| Luật gom cụm mới chỉ đo trên bộ 120 bài, nhãn do model tạo | Cần đo trên dữ liệu thật |
| Vocabulary, concept và cây tri thức của KIE chưa được backend dùng | Kế hoạch: `docs/vocabulary-platform.md` |

## 10. Tài liệu liên quan

`backend/README.md`, `KIEEngine/README.md`, `docs/clustering-plan.md`, `docs/nlp-database-design.md`,
`docs/kie-schema.md`, `docs/vocabulary-platform.md`.
