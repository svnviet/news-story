# vimo-ai: API `compositions` — dựng video mới từ script và TTS đã có

> Trạng thái: **Draft v1.1 cho vimo-ai** · 2026-11-23 · Người nhận: owner `vimo-ai`.
> Người gọi: `news-story` (story-intelligence). Bối cảnh, phân vai hai bên và phần news-story:
> [vimo-recap-composition-api-spec.md](vimo-recap-composition-api-spec.md). Tài liệu này chỉ nói về **việc Vimo cần làm**.

## 1. Mục tiêu

`news-story` muốn có một video recap (ví dụ "Điểm tin tuần", ~20 phút) ghép từ nhiều video Vimo đã dựng.
Nó **không dựng, không cắt, không tải MP4**. Nó chỉ gửi, theo thứ tự, danh sách **định danh** của các project nguồn
(project, phiên bản script, audio track) cộng vài thẻ chữ. Vimo tự lấy script, TTS, ảnh của từng nguồn rồi **dựng một video mới**.
Ngoài ra nó có thể yêu cầu Vimo **sinh thêm** scene mới: lời dẫn mở và scene thống kê (mục 5A).

Ràng buộc cứng:
1. **Scene nguồn (`project_scenes`) không tạo TTS mới, không gọi LLM, không tìm ảnh mới**: tiếng và hình lấy từ artifact nguồn.
   **Ngoại lệ có chủ đích:** scene sinh mới (`generated_scene`: lời dẫn mở, thống kê) được phép gọi **LLM** để viết lời và **TTS** để đọc,
   lời chỉ mang tính giới thiệu chung (mục 5A).
2. Vimo dùng **đúng** script version và audio track do người gọi chỉ định, không lấy "bản mới nhất".
3. Bố cục dựng theo tỉ lệ đầu ra do người gọi chọn, từ ảnh gốc của từng scene (không nhúng video dọc đã render vào khung ngang).

## 2. Vì sao cần (những gì đã thấy ở Vimo hôm nay)

| Quan sát khi dựng thử bên ngoài Vimo | Hệ quả |
|---|---|
| `storageUri` của audio/video/ảnh là đường dẫn cục bộ trên máy Vimo (`C:\\Users\\viet\\Vimo-ai\\artifacts\\...`) | Chỉ Vimo đọc được artifact gốc; bên ngoài chỉ tải được MP4 đã render. |
| MP4 đã render có bố cục riêng (clip 9:16 = ảnh nhỏ giữa nền mờ + phụ đề) | Đặt vào khung 16:9 chỉ còn ảnh rất nhỏ. 45 video tuần 16–21/11: 33 dọc, 12 ngang (`long-news`/`extended-news` có cả hai). |
| `GET /video-projects/{id}/audio` trả `segments[].wordTimings` luôn `[]` | Không cắt được đúng ranh giới câu. Mọi video kết bằng câu hỏi gọi bình luận ("Quý vị đánh giá thế nào…"); recap phải bỏ câu này. Đoán theo khoảng lặng từng lệch tới 1,9 giây. |
| `/audio` dùng mốc scene bắt đầu từ 0, còn `/output.scenes` bắt đầu từ 2000 ms (thẻ thumbnail `__thumbnail__` 0–2000 ms) | Hai mốc lệch nhau 2 giây. |
| Gọi `https://ai.vimob.sbs/api/...` bằng User-Agent mặc định của Python bị **403**; `curl` qua được | Client server-to-server của news-story có thể bị lớp bảo vệ phía trước chặn. |
| Không có API liệt kê project | news-story phải tự theo dõi `video_project_id` của mình. |

## 3. Quy ước chung

Giữ nguyên như `/api/v1/video-projects`: tiền tố `/api/v1`; header `Idempotency-Key` cho mọi `POST` tạo hoặc đổi trạng thái;
DTO **strict** (field lạ → `400 UNRECOGNIZED_KEYS`); `id` là chuỗi; thời gian ISO-8601 UTC; thời lượng bằng mili-giây;
lỗi dạng `{ "code", "message", "details" }` (mục 9).

## 4. `POST /api/v1/compositions`

Header bắt buộc: `Idempotency-Key`. Phản hồi `202`: `{ "composition_id": "…", "status": "RECEIVED" }`.

### 4.1 Body

```json
{
  "title": "Điểm tin tuần 16/11 - 22/11/2026",
  "language": "vi-VN",
  "output": {"width": 1920, "height": 1080, "fps": 30},
  "audio": {"fade_in_ms": 50, "fade_out_ms": 200, "normalize_loudness_lufs": null},
  "generated_text_review": "required",
  "target_duration_ms": 1200000,
  "items": [
    {"type": "card", "style": "title",
     "lines": ["ĐIỂM TIN TUẦN", "16/11 - 22/11/2026", "15 tin nổi bật"], "duration_ms": 3500},
    {"type": "generated_scene", "kind": "intro", "target_duration_ms": 25000,
     "hints": "Giọng bản tin, nêu 3 chủ đề nổi bật nhất tuần."},
    {"type": "card", "style": "chapter",
     "lines": ["PHẦN 1", "THẾ GIỚI", "3 tin"], "duration_ms": 3000},
    {"type": "project_scenes",
     "video_project_id": "cmwr7c0j701otuiu0vyf3lgfc",
     "script_version": 1,
     "audio_track_id": "cmwr7ipjf01qzuiu0ppalekw4",
     "audio_version": 1,
     "expected_content_hash": "4899c6aa80…",
     "drop_trailing_sentences": 1},
    {"type": "generated_scene", "kind": "statistics", "target_duration_ms": 30000,
     "data": {"stories": 15, "by_chapter": {"THẾ GIỚI": 3, "THỜI SỰ": 4, "SỨC KHỎE": 3}}},
    {"type": "card", "style": "outro", "lines": ["Tin360", "Điểm tin tuần"], "duration_ms": 3000}
  ],
  "metadata": {"recap_group_id": "rcp_…", "week": "2026-W47", "origin": "news-story"}
}
```

### 4.2 Trường và kiểm tra (news-story đã kiểm tra y hệt phía client, Vimo nên trùng)

| Trường | Quy tắc |
|---|---|
| `title` | Bắt buộc, 1–160 ký tự |
| `language` | Chỉ `vi-VN` |
| `output.width`, `output.height` | Bắt buộc; width 640–3840, height 360–2160; **cả hai chẵn** (như `Resolution` hiện có) |
| `output.fps` | Tùy chọn, 15–60; mặc định 30 |
| `audio.fade_in_ms`, `audio.fade_out_ms` | 0–2000; mặc định 50 và 200. Áp dụng ở đầu/cuối mỗi `project_scenes` |
| `audio.normalize_loudness_lufs` | `null` (mặc định, tắt) hoặc số (ví dụ −16) |
| `generated_text_review` | `required` (mặc định) hoặc `auto`. Chỉ có nghĩa khi có `generated_scene` (mục 5A.4) |
| `items` | 1–**80** phần tử, theo đúng thứ tự phát. Không có trần thời lượng theo nghiệp vụ (xem 5B); chỉ có trần kỹ thuật để bảo vệ tài nguyên (mặc định **180 phút**, cấu hình được) |
| `target_duration_ms` | Tùy chọn, 60000–10800000: thời lượng mục tiêu của cả video (ví dụ 1200000 = 20 phút). Quy tắc **ghép thêm, không cắt** ở 5B |
| `metadata` | JSON ≤ 4 KB, lưu nguyên, trả lại ở mọi `GET`, không diễn giải |

**`card`**

| Trường | Quy tắc |
|---|---|
| `style` | `title` \| `chapter` \| `outro` |
| `lines` | 1–3 dòng, mỗi dòng không rỗng và ≤ 80 ký tự |
| `duration_ms` | 1000–10000 |

Thẻ: nền màu đặc (`#0f1b33` mặc định), chữ trắng căn giữa, font có dấu tiếng Việt, fade vào/ra 400 ms, **không TTS**;
Vimo chèn khoảng lặng cùng thông số âm thanh đầu ra để nối liền mạch.

**`project_scenes`**

| Trường | Quy tắc |
|---|---|
| `video_project_id` | Bắt buộc; project phải `COMPLETED` |
| `script_version` | Bắt buộc, > 0. Script phải đúng phiên bản này |
| `audio_track_id` | Bắt buộc. Audio track của chính project này |
| `audio_version` | Tùy chọn, > 0 |
| `expected_content_hash` | Tùy chọn; khác `contentHash` hiện tại của video nguồn → `409 CONTENT_HASH_MISMATCH` |
| `scene_ids` | Tùy chọn; `null` hoặc vắng = mọi scene theo thứ tự gốc. news-story hiện luôn để trống |
| `drop_trailing_sentences` | 0–3, mặc định 0. Bỏ n câu cuối **của scene cuối được chọn** (câu hỏi gọi bình luận) |

**`generated_scene`** (lời dẫn mở, thống kê — Vimo viết lời bằng LLM và đọc bằng TTS; xem 5A)

| Trường | Quy tắc |
|---|---|
| `kind` | `intro` \| `statistics` |
| `covers` | Tùy chọn: danh sách `video_project_id` của các `project_scenes` trong **chính composition này** mà scene nói tới. Mặc định: tất cả |
| `data` | Tùy chọn, JSON ≤ 4 KB: số liệu người gọi cung cấp (chủ yếu cho `statistics`), ví dụ số tin theo chương |
| `hints` | Tùy chọn, ≤ 500 ký tự: gợi ý biên tập (giọng, chủ đề cần nhấn). Không phải nguồn sự kiện |
| `target_duration_ms` | 5000–60000: thời lượng dự kiến của scene. TTS ngắn hơn thì ghép thêm (đệm hình), dài hơn thì giữ nguyên (5B) |

Số phần tử `generated_scene` tối đa **5** mỗi composition. `intro` đặt ở đầu (sau thẻ tiêu đề); `statistics` đặt ở vị trí người gọi chọn (thường cuối, trước thẻ kết).

### 4.3 Idempotency
Cùng `Idempotency-Key` + cùng body → trả lại composition cũ (cùng `composition_id`), kèm lời đã sinh (không sinh lại). Cùng key khác body → `409 IDEMPOTENCY_CONFLICT`.
Khóa của news-story có dạng `recap-<group_id>-r<revision>`; `reopen` rồi gửi lại tạo khóa mới, nên là composition mới.

### 4.4 Ước lượng trước (`?dry_run=true`)
`POST /compositions?dry_run=true` kiểm tra như `VALIDATING` và trả ước lượng, **không tạo composition, không gọi LLM/TTS, không tốn render**:

```json
{"valid": true, "estimated_duration_ms": 1086000, "target_duration_ms": 1200000, "shortfall_ms": 114000,
 "items": [{"index": 2, "type": "project_scenes", "duration_ms": 64700}], "warnings": [{"code": "BELOW_TARGET_DURATION"}]}
```
Phần nguồn tính chính xác từ độ dài audio đã có; scene sinh tính theo `target_duration_ms`. Dùng để news-story biết mình đã gửi đủ cluster chưa trước khi tạo thật.

## 5. Dùng lại gì từ nguồn, dựng mới gì

| Dùng lại từ project nguồn (không tạo mới) | Dựng mới trong composition |
|---|---|
| Audio TTS từng scene, cắt từ audio track theo `segments[].startMs/endMs` | Timeline tổng và mốc thời gian mới |
| Hình đã chọn cho từng scene và chuyển động (`timeline.content.tracks.visual[]`: `storage_uri`, `motion`, `crop_mode`) | Bố cục theo `output.width/height` (không lồng bố cục dọc vào khung ngang) |
| Văn bản scene: `headline`, `subtitle`, `narration` (nguồn của phụ đề) | Phụ đề đốt lại theo khung đầu ra |
| Thẻ đồ họa/infographic của scene `information_card` (xem câu hỏi mở 4) | Thẻ chữ (`card`), fade âm, hạ tầng render |

- **Không** đưa thẻ thumbnail đầu nguồn (`__thumbnail__`, 0–2000 ms) vào recap.
- Thiếu bất kỳ nguồn nào của một scene (ảnh, audio) → fail ngay ở `VALIDATING`, trước khi tốn render (mục 8).

## 5A. Scene sinh mới: lời dẫn mở và thống kê

Đây là chỗ **duy nhất** Vimo được gọi LLM và TTS trong composition. Scene nguồn vẫn dùng lại nguyên TTS và ảnh đã có.

### 5A.1 Sinh gì
- **`intro` (lời dẫn mở):** 2–5 câu giới thiệu recap, nêu các chủ đề nổi bật của các nguồn trong `covers`. Hình: ảnh gốc của các nguồn đó (chuyển động như scene thường) kèm tiêu đề.
- **`statistics` (thống kê):** đọc và hiển thị số liệu của tuần: số tin, phân bố theo chương, thời lượng… từ `data` và từ chính danh sách nguồn. Hình: thẻ thông tin dùng bộ render `information_card` hiện có, không tạo ảnh mới.

### 5A.2 Phạm vi nội dung
- Lời chỉ mang tính **giới thiệu chung**: nêu các chủ đề nổi bật hoặc nói về số liệu tổng quan của tuần. **Không đi vào chi tiết từng sự kiện**
  (chi tiết đã nằm ở scene nguồn).
- Đầu vào của LLM: tiêu đề và `headline` của các project trong `covers`, `data`, `hints`.
- **Không có bước kiểm tra bám nguồn bằng code.** Vì lời chỉ là giới thiệu chung, rủi ro sai sự kiện thấp; người duyệt lời (5A.4) là lớp kiểm tra.
  Với `statistics`, con số nên lấy trực tiếp từ `data` (hiển thị và đọc đúng giá trị đã gửi), không để LLM tự tính.
- Văn phong bản tin tiếng Việt: câu ngắn, không câu hỏi gọi bình luận, không kết luận sáo rỗng, không suy diễn.

### 5A.3 Đọc (TTS) và thời lượng
- Dùng cùng nhà cung cấp, giọng, tốc độ và sample rate như `GET /v1/media/tts-settings` đang cấu hình, để nghe liền với các scene nguồn.
- Độ dài TTS xử lý theo 5B: ngắn hơn `target_duration_ms` thì ghép thêm (đệm hình), dài hơn thì **giữ nguyên**; không sinh lại, không báo lỗi vì dài.

### 5A.4 Duyệt lời trước khi đọc
- `generated_text_review: "required"` (mặc định): sau khi sinh lời, composition dừng ở **`NARRATION_REVIEW_REQUIRED`** (không phải trạng thái kết thúc, giống `SCRIPT_READY` của video thường) cho tới khi có người duyệt.
  - `GET /compositions/{id}/generated` → `[{item_index, kind, narration, estimated_duration_ms, model, prompt_version}]`.
  - `PUT /compositions/{id}/generated/{item_index}` `{narration}` → sửa lời (kiểm tra lại độ dài).
  - `POST /compositions/{id}/generated/{item_index}/regenerate` (`Idempotency-Key`) → sinh lại một scene.
  - `POST /compositions/{id}/approve-narration` (`Idempotency-Key`) → tiếp tục TTS và render.
- `auto`: không dừng; dùng cho lịch tự động đã tin cậy.
- Lời sau khi sinh/sửa được **đóng băng** theo composition: gọi lại `POST` cùng `Idempotency-Key` không sinh lại; `retry` stage `GENERATING_NARRATION` mới sinh lại.

### 5A.5 Kết quả trả về
Phần tử trong `output.items[]` của scene sinh có thêm: `narration` (lời cuối cùng được đọc), `edited` (có bị người sửa không),
`model`, `prompt_version`, `tts {provider, voice}`, `usage {input_tokens, output_tokens}`. news-story lưu lại để đối chiếu.

## 5B. Quy tắc thời lượng: ghép thêm, không cắt

Áp dụng cho TTS của scene nguồn, scene sinh mới và tổng thời lượng video.

1. **Không bao giờ cắt** TTS hay scene để vừa thời lượng. TTS dài hơn dự kiến/mục tiêu → **giữ nguyên**, video dài theo TTS. Không lỗi, không sinh lại lời vì dài.
2. **Scene sinh mới ngắn hơn `target_duration_ms`** → ghép thêm bằng cách giữ hình (và khoảng lặng/âm nền) tới đủ mục tiêu; không sinh thêm lời.
3. **Tổng ngắn hơn `target_duration_ms` của composition** → Vimo ghép thêm theo thứ tự: (a) các scene chưa được chọn của chính những nguồn đã gửi (khi `scene_ids` là tập con); (b) hết nguồn mà vẫn thiếu thì **dừng ở đó**:
   composition vẫn `COMPLETED`, kèm `warnings: [{"code": "BELOW_TARGET_DURATION", "target_ms": …, "actual_ms": …, "shortfall_ms": …}]` trong status và output.
   Vimo **không** tự thêm tin, không tự viết thêm lời để lấp chỗ trống.
4. **Chỉ "sửa" khi news-story gửi không đủ cluster:** nếu có `shortfall_ms` thì việc xử lý là news-story gửi thêm cluster (thêm `project_scenes`) rồi tạo composition mới. Vimo không sửa hộ.
5. Trần kỹ thuật (mặc định 180 phút) chỉ để bảo vệ tài nguyên máy dựng; vượt trần mới `422 TOTAL_DURATION_EXCEEDED`. Không dùng trần này để cắt bớt nội dung.

## 6. Timing câu (điều kiện của `drop_trailing_sentences`)

- Mỗi `audio.segments[]` cần thêm `sentences[{text, start_ms, end_ms}]` theo mốc audio của segment.
  Ưu tiên timepoint do TTS cung cấp (SSML `<mark>`); nếu không thì forced alignment.
- Sai số mục tiêu ≤ **150 ms** so với ranh giới nghe được. Tách câu theo `. ? !`, đúng như news-story tách lời đọc.
- Project cũ: `POST /video-projects/{id}/audio/align` (idempotent) tính timing từ file audio đã lưu, **không tạo lại TTS**.
- Request có `drop_trailing_sentences > 0` mà thiếu timing → `422 SENTENCE_TIMINGS_UNAVAILABLE`. Không đoán theo khoảng lặng.
- Đây là mục P1; P0 chạy với `drop_trailing_sentences: 0`.

## 7. Các endpoint còn lại

| Endpoint | Mô tả |
|---|---|
| `GET /compositions/{id}` | Trạng thái (7.1) |
| `GET /compositions/{id}/output` | Khi `COMPLETED` (7.2). `404`/`null` khi chưa xong |
| `GET /compositions/{id}/video` | Stream MP4, hỗ trợ `Range` và `?download=1`, cùng hành vi `/video-projects/{id}/video`. news-story phát lại qua story-api |
| `POST /compositions/{id}/cancel` | Header `Idempotency-Key`; trả trạng thái `CANCELLED` |
| `GET /compositions/{id}/generated`, `PUT …/generated/{item_index}`, `POST …/generated/{item_index}/regenerate`, `POST …/approve-narration` | Duyệt lời của scene sinh (5A.4); chỉ khi composition có `generated_scene` |
| `POST /compositions/{id}/stages/{stage}/retry` | Chạy lại một stage → `RECEIVED` |
| `GET /compositions` | Lọc `status`, `metadata.recap_group_id` (khớp chính xác); phân trang con trỏ (`limit` ≤ 200, `cursor`) |
| `DELETE /compositions/{id}` | Xóa composition và file đầu ra, **không đụng** project nguồn |

### 7.1 Trạng thái

```json
{
  "composition_id": "…", "status": "RENDERING",
  "current_stage": "RENDERING",
  "failure_code": null, "failure_message": null,
  "failed_stage": null, "failed_service": null,
  "progress": {"items_done": 7, "items_total": 22},
  "metadata": {"recap_group_id": "rcp_…"},
  "created_at": "…", "updated_at": "…", "completed_at": null
}
```

Máy trạng thái:
`RECEIVED → VALIDATING → [GENERATING_NARRATION → NARRATION_REVIEW_REQUIRED → SYNTHESIZING_AUDIO] → RENDERING → OUTPUT_VALIDATION → COMPLETED`;
nhánh `FAILED`, `CANCELLED`. Ba stage trong ngoặc vuông **chỉ có khi** composition có `generated_scene` (`NARRATION_REVIEW_REQUIRED` chỉ khi `generated_text_review: required`).
Không có bước duyệt script của nguồn.
news-story coi `COMPLETED`, `FAILED`, `CANCELLED` là kết thúc; `NARRATION_REVIEW_REQUIRED` là "chờ người duyệt lời" (không phải đang dựng, không phải lỗi); mọi trạng thái khác là "đang dựng".
news-story có poll nền cho mọi composition đang dựng (như `poll_video_project`); webhook (7.3) là tùy chọn để nhận kết quả nhanh hơn.
news-story đọc `failure_code` và `failure_message` khi `FAILED` và lưu lại.

### 7.3 Webhook khi có kết quả (tùy chọn, tăng tốc; poll vẫn là dự phòng)

news-story đã có endpoint nhận webhook **dùng chung** cho mọi sự kiện của Vimo (cả `video-projects` hiện có lẫn `compositions`):

`POST {STORY_API_PUBLIC_URL}/story-intelligence/webhooks/vimo`  (ví dụ `http://<host>/story-api/story-intelligence/webhooks/vimo`)

```json
{"event_id": "evt_…", "type": "composition.completed", "occurred_at": "2026-11-23T08:00:00Z",
 "data": {"composition_id": "…", "status": "COMPLETED", "metadata": {"recap_group_id": "rcp_…"}}}
```

| `type` | `data` bắt buộc |
|---|---|
| `composition.completed`, `.failed`, `.cancelled`, `.narration_review_required` | `composition_id` |
| `video_project.completed`, `.failed`, `.cancelled`, `.script_ready` | `video_project_id` |

- **Chữ ký:** header `X-Webhook-Signature: t=<unix giây>,v1=<hex>`, với `v1 = HMAC-SHA256(secret, "<t>." + <body thô>)`. Lệch giờ tối đa 300 s (chống phát lại). Có thể gửi nhiều `v1=` để xoay secret không gián đoạn.
  Secret do hai bên thỏa thuận ngoài tài liệu (biến `WEBHOOK_VIMO_SECRET` phía news-story); không dùng `X-Story-Api-Token`.
- **Trả lời:** `200` kể cả khi news-story không xử lý được loại sự kiện đó (`"handled": false`): **đừng retry**. `5xx` hoặc timeout (news-story gọi lại Vimo để kiểm tra và Vimo đang lỗi): **hãy retry** theo backoff. `401`: sai chữ ký/lệch giờ, đừng retry mà kiểm tra cấu hình. `404`/`503`: nguồn chưa cấu hình.
- **news-story không tin nội dung webhook.** Nó chỉ lấy id rồi đọc lại trạng thái thật từ `GET /compositions/{id}` (hoặc `/video-projects/{id}`). Sự kiện có thể trùng, đến muộn hoặc sai thứ tự mà không gây sai trạng thái; xử lý lặp là vô hại.
- **Không phải kênh duy nhất:** news-story vẫn có poll nền 5 phút/lần cho mọi composition đang dựng. Webhook chỉ làm việc nhận kết quả nhanh hơn; mất webhook không làm mất kết quả.
- Không đưa secret vào log. Body webhook không chứa nội dung script, chỉ id, trạng thái và `metadata` đã nhận.

### 7.2 Output

```json
{
  "durationMs": 1175000, "width": 1920, "height": 1080, "fps": 30,
  "videoCodec": "h264", "audioCodec": "aac", "fileSize": "104000000",
  "contentHash": "…", "validation": {},
  "items": [
    {"index": 0, "type": "card", "style": "title", "lines": ["ĐIỂM TIN TUẦN", "…"], "start_ms": 0, "end_ms": 3500},
    {"index": 1, "type": "card", "style": "chapter", "lines": ["PHẦN 1", "THẾ GIỚI", "3 tin"], "start_ms": 3500, "end_ms": 6500},
    {"index": 2, "type": "project_scenes", "video_project_id": "cmwr…", "scene_ids": ["scene_01", "scene_02"],
     "start_ms": 6500, "end_ms": 71200}
  ]
}
```

`items[]` là bản đồ phần tử trong video đã dựng. Phần tử `card` **phải** trả lại `style` và `lines`;
news-story dựa vào thẻ `chapter` (`start_ms`, `lines[1]` là tên chương) để sinh mốc chương `mm:ss Tiêu đề` cho mô tả YouTube.
Phần tử `generated_scene` trả thêm các trường ở 5A.5.

## 8. Kiểm tra ở `VALIDATING` (trước khi render)

Với mỗi `project_scenes`: project tồn tại và `COMPLETED`; `script_version` và `audio_track_id` đúng và thuộc project;
`expected_content_hash` (nếu có) khớp; mọi scene cần có audio và ảnh còn trên đĩa; `scene_ids` hợp lệ; timing câu nếu cần.
Với mỗi `generated_scene`: `covers` chỉ gồm project có trong composition; `data` ≤ 4 KB; tối đa 5 scene sinh.
Cộng: tổng thời lượng ước tính ≤ trần kỹ thuật (5B), số phần tử ≤ 80. Lỗi nào thì `FAILED` ngay với `failure_code` tương ứng (mục 9), không tốn render.

## 9. Mã lỗi

| HTTP | `code` | Khi nào |
|---|---|---|
| 400 | `INVALID_REQUEST`, `UNRECOGNIZED_KEYS` | Sai schema, thừa field |
| 404 | `SOURCE_NOT_FOUND`, `SCENE_NOT_FOUND`, `AUDIO_TRACK_NOT_FOUND`, `COMPOSITION_NOT_FOUND` | |
| 409 | `SOURCE_NOT_COMPLETED`, `CONTENT_HASH_MISMATCH`, `SOURCE_VERSION_MISMATCH`, `IDEMPOTENCY_CONFLICT` | `SOURCE_VERSION_MISMATCH`: script/audio được ghim không còn là bản hiện hành hoặc không khớp project |
| 410 | `SOURCE_ARTIFACT_MISSING` | Project còn nhưng file đã bị dọn |
| 422 | `SENTENCE_TIMINGS_UNAVAILABLE`, `TOTAL_DURATION_EXCEEDED` (chỉ khi vượt trần kỹ thuật), `TOO_MANY_ITEMS`, `UNSUPPORTED_OUTPUT_PROFILE`, `CARD_TEXT_TOO_LONG` | |
| 422 | `GENERATED_SCENE_INVALID`, `NARRATION_NOT_READY` | Tham số scene sinh sai; duyệt khi chưa có lời |
| — | `LLM_UNAVAILABLE`, `TTS_UNAVAILABLE` | Trạng thái `FAILED` + `failure_code` |
| — | `RENDER_TIMEOUT` | Trạng thái `FAILED` khi vượt `VIMO_MAX_RENDER_SECONDS` |

Các lỗi ở 409/410/422 xảy ra lúc `POST` nếu phát hiện được ngay, hoặc thành `FAILED` + `failure_code` nếu phát hiện lúc `VALIDATING`.

## 10. Giữ nguồn tồn tại

- Composition tham chiếu project nguồn ⇒ Vimo không dọn script/audio/ảnh của nguồn đó khi composition còn sống,
  hoặc trả `410 SOURCE_ARTIFACT_MISSING` rõ ràng ở `VALIDATING`.
- Chính sách lưu trữ hiện tại của Vimo: cần owner xác nhận (câu hỏi mở 1).
- Tùy chọn: `POST/DELETE /video-projects/{id}/pin` để giữ nguồn lâu hơn chính sách mặc định.

## 11. Yêu cầu phi chức năng

| Mục | Yêu cầu |
|---|---|
| Hiệu năng | Recap ~20 phút, 15 nguồn, 1080p dựng ≤ **1× thời lượng** trên máy Vimo. Tham chiếu: ffmpeg `veryfast` ngoài Vimo mất khoảng 9 phút cho bản ngang 19:35 |
| Timeout | Dùng `VIMO_MAX_RENDER_SECONDS` (10800 s) |
| Đồng thời | Tối đa N composition cùng lúc (cấu hình), phần còn lại ở `RECEIVED`; không chặn pipeline video thường |
| Ổn định | Phần nguồn: cùng request, cùng nguồn ⇒ cùng kết quả. Phần sinh: lời được sinh một lần rồi đóng băng theo composition (5A.4), nên gọi lại không đổi lời |
| LLM/TTS | Nhà cung cấp và model do Vimo chọn và cấu hình; có timeout và hạn mức token mỗi composition; chi phí và token báo trong `usage`. Lỗi LLM/TTS làm composition `FAILED` có mã rõ, không làm hỏng nguồn |
| Âm lượng | `normalize_loudness_lufs` tùy chọn, mặc định tắt. Chưa ai đo độ lệch âm lượng giữa các nguồn khác template, nên đây là rủi ro cần đo |
| Truy cập | Client server-to-server của news-story qua được lớp bảo vệ phía trước (token dịch vụ hoặc allowlist IP), không phụ thuộc User-Agent |
| Định dạng ra | H.264 + AAC 48 kHz, `faststart` (như video hiện tại) |

### Quan sát (Obskit)
news-story coi cả vòng đời recap là **một workflow** `news-recap` (run id = `recap_group_id`; các bước `select → review → render`)
và gọi Vimo trong ngữ cảnh của run đó, nên mọi request tới `/compositions` mang `traceparent` và các header `x-obskit-workflow-run-id`, `x-obskit-workflow-id`.
Yêu cầu với Vimo:
- Đọc các header đó và **tiếp tục cùng trace** (như `video-projects` hiện làm).
- Báo mỗi composition là một **job** trên worker của Vimo, gắn `workflow_run_id` lấy từ header; các stage (`VALIDATING`, `RENDERING`, `OUTPUT_VALIDATION`) là bước bên trong job đó.
- Vimo **không** tạo hay đóng bước/workflow `news-recap`; bước `render` do news-story đóng khi thấy `COMPLETED`/`FAILED`/`CANCELLED`.
- Không đưa nội dung script, prompt, đường dẫn artifact hay metadata lớn vào log/trace. Với scene sinh chỉ ghi `model`, `prompt_version`, số token, thời gian; mỗi lời gọi LLM/TTS là một span.

## 12. Tiêu chí nghiệm thu

1. `POST /compositions` với 15 nguồn (10 dọc + 5 ngang) ra **cả** 1920×1080 và 1080×1920, 30 fps, H.264/AAC 48 kHz; thời lượng bằng tổng các phần tử ±100 ms.
2. Ở cả hai tỉ lệ đầu ra, không clip nào có kiểu "ảnh nhỏ giữa nền mờ" do lồng bố cục cũ.
3. Dùng đúng `script_version` và `audio_track_id` được chỉ định: nguồn có script mới hơn → `409 SOURCE_VERSION_MISMATCH`, không âm thầm dùng bản mới.
4. Composition **không có** `generated_scene`: log không có lời gọi TTS, LLM hay tìm ảnh nào. Có `generated_scene`: chỉ có lời gọi LLM/TTS cho đúng các scene đó, không tìm ảnh mới.
5. `drop_trailing_sentences: 1` loại đúng câu hỏi cuối, không cắt vào giữa từ (kiểm tay ≥ 10 scene, sai số ≤ 150 ms) — mục P1.
6. Cùng `Idempotency-Key` hai lần → một composition; khác body → `409`.
7. Nguồn dựng lại (hash đổi) + `expected_content_hash` cũ → `409`, không tốn render.
8. Thiếu ảnh hoặc audio của một scene → `FAILED` ở `VALIDATING` với `SOURCE_ARTIFACT_MISSING`, không render.
9. `cancel` khi `RENDERING` → `CANCELLED`, không để file dở.
10. Phần tử `card` trong `output.items[]` có `style` và `lines`; mốc `start_ms` đúng so với video đã dựng (±100 ms).
11. Client Python mặc định (không giả User-Agent) không bị 403.
12. Request mang header workflow → job của composition có `workflow_run_id` và cùng `trace_id`.
13. `intro` và `statistics` sinh lời tiếng Việt đúng văn phong, mang tính giới thiệu chung (không kể chi tiết sự kiện); con số trong `statistics` đúng bằng giá trị trong `data`.
14. `generated_text_review: required` → composition dừng ở `NARRATION_REVIEW_REQUIRED`; sửa lời, duyệt, rồi tiếp tục; lời được đọc đúng bằng lời đã duyệt (`edited: true`).
15. Scene sinh dùng cùng giọng/tốc độ TTS như scene nguồn. TTS ngắn hơn `target_duration_ms` → hình được giữ tới mục tiêu; dài hơn → giữ nguyên độ dài TTS, không sinh lại, không lỗi.
16. Gọi lại cùng `Idempotency-Key` sau khi đã sinh lời → không gọi LLM lần nữa.
17. Composition có `target_duration_ms`: tổng dài hơn → giữ trọn, không cắt; ngắn hơn → ghép thêm các scene chưa chọn của nguồn đã gửi, nếu vẫn thiếu thì `COMPLETED` kèm `warnings[BELOW_TARGET_DURATION]` và **không** tự thêm lời hay tin.
18. `POST /compositions?dry_run=true` trả `estimated_duration_ms` và `shortfall_ms` đúng (±1 giây với phần nguồn), không tạo composition, không gọi LLM/TTS.

## 13. Lộ trình đề xuất

1. **P0** (mở khóa news-story): `POST/GET /compositions`, `/output`, `/video`, `cancel`; `project_scenes` (không timing câu), `card`; `output.items[]`; kiểm tra `VALIDATING`; header workflow; `?dry_run=true` (4.4).
2. **P1:** webhook (7.3, dùng chung cho `video-projects` và `compositions`); `generated_scene` (`intro` rồi `statistics`) kèm luồng duyệt lời (5A); timing câu + `drop_trailing_sentences`; `audio/align` cho project cũ; `GET /compositions` (liệt kê); giữ nguồn.
3. **P2:** `normalize_loudness_lufs`, crossfade hình, `pin`, `retry` theo stage, xuất nhiều tỉ lệ từ một request.

## 14. Câu hỏi mở cho owner vimo-ai

1. Chính sách xóa artifact hiện tại (bao lâu, theo tiêu chí nào)? Quyết định mục 10.
2. TTS đang dùng (`google-cloud-tts`, `vi-VN-Chirp3-HD-Kore`) có trả timepoint câu không, hay phải forced alignment?
3. Vimo lưu đủ cho từng project: script, audio theo scene, ảnh đã chọn (ảnh gốc, chưa nhúng chữ), timeline? Dữ liệu `/timeline` đã thấy có `visual[]` kèm `storage_uri` và `motion`; cần xác nhận ảnh trong đó là ảnh gốc hay đã ghép chữ.
4. Scene `information_card` / `animation_plan` (infographic như "6 trụ cột") được vẽ lại từ dữ liệu hay đã là ảnh sẵn trong timeline? Nếu là dữ liệu, composition dùng lại renderer đó.
5. Trần kỹ thuật 180 phút và 80 phần tử có phù hợp tài nguyên máy dựng?
6. Một recap có cần ra cả hai tỉ lệ từ một request không? Nếu có, `output` thành mảng profile.
7. Vimo muốn giữ tên `compositions` và path `/v1/compositions`, hay đã có quy ước khác? (news-story đã cài client theo path này.)
8. LLM nào (nhà cung cấp, model) Vimo dùng cho lời dẫn mở/thống kê, và hạn mức token/chi phí mỗi composition là bao nhiêu?
9. Mặc định `generated_text_review: required` có phù hợp lịch tự động hằng tuần không, hay Vimo muốn `auto`? (news-story hiện chỉ tự tạo bản nháp và chờ người gửi, nên `required` không chặn lịch.)

## 15. Yêu cầu làm rõ: trách nhiệm của các child service

Spec này nói "Vimo" như một khối. Thực tế Vimo gọi các service con (child service) cho từng việc. news-story cần biết **service nào chịu trách nhiệm
điều gì** để xử lý lỗi, trace và chi phí cho đúng. Chúng tôi chưa thấy mã Vimo nên **không đoán**; nhờ owner Vimo điền bảng dưới
(các dòng đã có sẵn là những việc spec này giao cho Vimo) và trả lời các câu hỏi bên dưới.

### 15.1 Bảng cần điền

| Việc | Service chịu trách nhiệm (Vimo lõi hay child nào) | Vimo gọi bằng (API/queue) | Lỗi trả về cho Vimo | Timeout / retry thuộc ai | Báo Obskit job ở đâu |
|---|---|---|---|---|---|
| Đọc script và audio track của project nguồn (kiểm tra `script_version`, `audio_track_id`) | | | | | |
| Viết lời cho `generated_scene` (LLM) — 5A | | | | | |
| TTS cho `generated_scene` (cùng giọng với scene nguồn) | | | | | |
| Cắt audio theo scene, `drop_trailing_sentences`, timing câu (mục 6) | | | | | |
| Ảnh/chuyển động của scene nguồn (đọc từ timeline cũ) | | | | | |
| Thẻ chữ (`card`) và thẻ thống kê (`information_card`/infographic) | | | | | |
| Dựng timeline mới, phụ đề, ghép tiếng + hình | | | | | |
| Render video, kiểm tra đầu ra (`OUTPUT_VALIDATION`) | | | | | |
| Lưu và dọn artifact (audio, ảnh, MP4); giữ nguồn (mục 10) | | | | | |
| Phát file `/compositions/{id}/video` (Range) | | | | | |

### 15.2 Câu hỏi
1. Với mỗi dòng trên: **ai là chủ** (một service duy nhất), service nào chỉ "thực thi" theo lệnh? Một việc không nên có hai chủ.
2. Khi một child service lỗi, **`failure_code` trả cho news-story do ai đặt**? Đề nghị: Vimo luôn đặt `failure_code` ở mục 9, và thêm `failed_stage` cùng `failed_service` (tên child) vào `GET /compositions/{id}` để news-story ghi vào workflow `news-recap` và biết nơi sửa.
3. **Trace và workflow:** các header `traceparent`, `x-obskit-workflow-run-id`, `x-obskit-workflow-id` mà news-story gửi có được Vimo chuyển tiếp cho **mọi** child service không? Mỗi child có tự báo Obskit job/span không, hay chỉ Vimo lõi báo?
4. **Idempotency xuyên child:** khi `retry` một stage hoặc Vimo khởi động lại giữa chừng, child nào phải idempotent (không tạo TTS/LLM hai lần, không để file dở)? Khóa idempotency truyền xuống child ra sao?
5. **Chi phí và hạn mức:** LLM/TTS do child nào gọi, hạn mức token và chi phí tính ở đâu, và `usage` trong output (5A.5) do ai tổng hợp?
6. **Lưu trữ:** artifact của composition nằm ở đâu (máy nào, service nào quản `storageUri`), service nào dọn, và việc "giữ nguồn" (mục 10) do ai thực thi?
7. **Truy cập:** child service nào cần quyền gọi lẫn nhau, và có child nào news-story cần gọi **trực tiếp** (không qua Vimo) không? Đề nghị: không; mọi thứ qua `/api/v1/compositions`.
8. **Phạm vi thay đổi:** phần nào của spec này cần **sửa ở child service** (không chỉ ở Vimo lõi), và ai là owner của từng thay đổi?

### 15.3 Yêu cầu bàn giao
- Trả lời bằng cách điền bảng 15.1 và đánh số theo 15.2; nếu một dòng thuộc child service, ghi tên child và owner.
- Cập nhật mục 14 (câu hỏi mở) của chính tài liệu này nếu câu trả lời làm đổi spec (ví dụ `failed_service`, `P0/P1` thay đổi).
- Nếu có việc nào **không ai đang chịu trách nhiệm**, nói rõ để news-story không chờ một API sẽ không có.

## Phụ lục A. Phía news-story đã cài đặt (để Vimo biết cách gọi)

- Client: `clients/vimo_client.py` — `create_composition`, `get_composition`, `get_composition_output`, `cancel_composition`, `stream_composition_video`; DTO ở `clients/dto/vimo.py` (request strict như mục 4.2, response bỏ qua field lạ).
- Chuỗi gọi: `POST /compositions` → poll `GET /compositions/{id}` → khi `COMPLETED` đọc `GET /compositions/{id}/output` → phát lại `GET /compositions/{id}/video`.
- Định danh nguồn lấy từ API Vimo hiện có tại thời điểm thêm tin: `GET /video-projects/{id}/script` (`version`), `GET /video-projects/{id}/audio` (`id`, `version`), và `video_checksum` đã lưu (khớp `contentHash` của `/output`).
- Khi Vimo ship API này, news-story chỉ cần bật `RECAP_DROP_TRAILING_SENTENCES=1` sau khi P1 xong.

## Phụ lục B. Ánh xạ sang API Vimo hiện có

| Cần | Hiện có | Thiếu |
|---|---|---|
| Dựng ghép từ nguồn | `render-assemble` (chỉ đổi ảnh một project) | Mục 4 (composition) |
| Audio theo scene | `/audio` (`segments[]`, mốc từ 0) | `sentences[]` (mục 6), mốc thống nhất |
| Ảnh/chuyển động theo scene | `/timeline` (`visual[]`) | Dùng lại trong composition (mục 5) |
| Trạng thái/huỷ/retry | Có cho `video-projects` | Tương tự cho `compositions` |
| Tải/stream video | `/video-projects/{id}/video` (Range) | `/compositions/{id}/video` |
| Viết lời và đọc cho scene mới | Luồng script + TTS của `video-projects` (cần tách dùng lại cho một scene lẻ) | `generated_scene` (5A) |
| Duyệt lời trước khi đọc | Duyệt script (`approve-script`) cho project | `approve-narration` cho composition |
