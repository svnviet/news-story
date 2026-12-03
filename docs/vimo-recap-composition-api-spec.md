# Recap tuần: phân vai news-story / vimo-ai và API phụ thuộc

> Trạng thái: **Draft v2** · 2026-11-22 · Người đọc: owner `vimo-ai`, owner `news-story` (story-intelligence).
> Bản giao riêng cho owner vimo-ai (chỉ phần Vimo cần làm): [vimo-ai-compositions-api-spec.md](vimo-ai-compositions-api-spec.md).
> v2 thay v1: Vimo **tự ghép nối và dựng video mới** từ script và TTS đã tạo của các video nguồn (không cắt MP4 đã render).
> `news-story` chỉ tạo và quản lý **group cluster**, sắp thứ tự, rồi gửi sang Vimo.

## 1. Phân vai

| | news-story | vimo-ai |
|---|---|---|
| Chọn tin cho recap | Tạo group `weekly_recap` theo trigger hằng tuần; cho gộp, thêm, bớt, sắp xếp cluster | — |
| Tham chiếu nguồn | Gửi danh sách có thứ tự: mỗi mục là `video_project_id` (+ chương) của video đã hoàn tất | Tự đọc script, TTS (audio), ảnh, timeline của từng nguồn |
| Dựng | Không dựng, không cắt, không tải MP4 | Ghép nối, dựng timeline mới, render **video mới** |
| TTS / LLM | Không | Scene nguồn: dùng lại audio đã có, không TTS/LLM mới. Scene sinh mới (lời dẫn mở, thống kê): Vimo **được phép** gọi LLM viết lời và TTS đọc (chi tiết ở tài liệu Vimo, mục 5A) |
| Kết quả | Lưu `composition_id`, theo dõi trạng thái, phát file qua story-api | Trả MP4, mốc chương, trạng thái |
| Đăng YouTube | Gọi `yb-integration` như video thường | — |

## 2. Vì sao Vimo dựng lại thay vì cắt MP4

Đã dựng thử một bản recap 19:35 bằng cách cắt các MP4 đã render rồi nối (ffmpeg, ngoài Vimo). Chạy được nhưng bộc lộ giới hạn:

| Quan sát | Hệ quả |
|---|---|
| Video nguồn đã có bố cục riêng: clip 9:16 là ảnh nhỏ giữa nền mờ + phụ đề | Đặt vào khung 16:9 chỉ còn ảnh rất nhỏ, khó xem. 10/15 tin trong thử nghiệm là 9:16, 5/15 là 16:9 (45 video của tuần: 33 dọc, 12 ngang; `long-news`/`extended-news` có cả hai). Dựng lại từ ảnh gốc của từng scene theo tỉ lệ đầu ra tránh được việc này. |
| File nguồn (`storageUri`) nằm trên máy Vimo (`C:\Users\viet\Vimo-ai\artifacts\...`) | news-story phải tải từng MP4 qua API; tốn băng thông, và chỉ Vimo đọc được artifact gốc. |
| Mỗi video kết bằng một câu hỏi gọi bình luận ("Quý vị đánh giá thế nào…") | Recap phải bỏ câu này. `audio.segments[].wordTimings` luôn `[]` nên chỉ đoán được theo khoảng lặng, có chỗ lệch 1,9 giây và phải bỏ một tin. |
| `/audio` và `/output` dùng hai mốc lệch nhau 2 giây (thẻ thumbnail `__thumbnail__` 0–2000 ms) | Dễ cắt sai nếu ghép tay. |
| Gọi `https://ai.vimob.sbs/api/...` bằng User-Agent mặc định của Python bị **403** (`curl` thì qua) | Client server-to-server có thể bị chặn bởi lớp bảo vệ phía trước. |

## 3. Tài nguyên Vimo cần mở: `composition`

Quy ước giữ như API hiện tại: tiền tố `/api/v1`, header `Idempotency-Key` cho mọi `POST`, DTO strict (từ chối field lạ), thời lượng bằng mili-giây, thời gian ISO-8601 UTC.

### 3.1 `POST /api/v1/compositions`  (`Idempotency-Key` bắt buộc)

```json
{
  "title": "Điểm tin tuần 2026-W47",
  "language": "vi-VN",
  "output": {"width": 1920, "height": 1080, "fps": 30},
  "audio": {"fade_in_ms": 50, "fade_out_ms": 200, "normalize_loudness_lufs": null},
  "items": [
    {"type": "card", "style": "title",
     "lines": ["ĐIỂM TIN TUẦN", "16 - 21/11/2026", "15 tin nổi bật"], "duration_ms": 3500},
    {"type": "card", "style": "chapter",
     "lines": ["PHẦN 1", "ĐỐI NGOẠI - APEC", "5 tin"], "duration_ms": 3000},
    {"type": "project_scenes",
     "video_project_id": "cmwr7c0j701otuiu0vyf3lgfc",
     "script_version": 1,
     "audio_track_id": "cmwr7ipjf01qzuiu0ppalekw4",
     "audio_version": 1,
     "expected_content_hash": "4899c6aa…",
     "scene_ids": null,
     "drop_trailing_sentences": 1},
    {"type": "card", "style": "outro", "lines": ["Tin360", "Điểm tin tuần"], "duration_ms": 3000}
  ],
  "metadata": {"recap_group_id": "grp_…", "week": "2026-W47", "origin": "news-story"}
}
```

Quy tắc:
- `items` theo đúng thứ tự phát, tối đa **80** phần tử. Thời lượng theo quy tắc "ghép thêm, không cắt" (tài liệu Vimo, mục 5B): chỉ có trần kỹ thuật (mặc định 180 phút), `target_duration_ms` tùy chọn.
- `project_scenes`: lấy các scene của một project nguồn. `scene_ids: null` = tất cả scene theo thứ tự gốc.
  `drop_trailing_sentences: n` bỏ `n` câu cuối của **scene cuối được chọn** (dùng để loại câu hỏi gọi bình luận).
  Nguồn phải ở trạng thái `COMPLETED` và còn đủ script, audio, ảnh.
- **Định danh nguồn (news-story cung cấp, Vimo tự xác định script và TTS):** `video_project_id` bắt buộc;
  `script_version`, `audio_track_id`, `audio_version` là điểm ghim (pin) tùy chọn nhưng news-story luôn gửi.
  Vimo dùng đúng script version và audio track đó, không lấy "bản mới nhất". Nếu project nguồn đã có script/audio mới hơn
  hoặc ghim không tồn tại → `409 SOURCE_VERSION_MISMATCH` / `404 AUDIO_TRACK_NOT_FOUND`. news-story chỉ gửi định danh, không gửi nội dung script hay audio.
- `expected_content_hash` (tùy chọn): khác hash hiện tại của nguồn → `409 CONTENT_HASH_MISMATCH` (nguồn đã dựng lại).
- `card`: nền màu đặc (`#0f1b33` mặc định), tối đa 3 dòng chữ căn giữa, font có dấu tiếng Việt, fade 400 ms, không TTS; Vimo chèn khoảng lặng cùng thông số âm thanh đầu ra.
  `style` ∈ `title|chapter|outro`.
- `output` do người gọi chọn; Vimo bố cục từng scene theo tỉ lệ này (xem 4).
- `metadata`: JSON ≤ 4 KB, lưu nguyên và trả lại ở mọi `GET`, không diễn giải.
- Phản hồi `202`: `{ "composition_id": "…", "status": "RECEIVED" }`.
  Cùng `Idempotency-Key` + cùng body → trả composition cũ; cùng key khác body → `409 IDEMPOTENCY_CONFLICT`.

### 3.2 Endpoint còn lại

| Endpoint | Mô tả |
|---|---|
| `GET /compositions/{id}` | `status`, `current_stage`, `failure_code`, `failure_message`, `created_at`, `updated_at`, `completed_at`, `stage_runs[]`, `progress {items_done, items_total}`, `metadata` |
| `GET /compositions/{id}/output` | Khi `COMPLETED`: `videoUri`, `durationMs`, `width`, `height`, `fps`, `videoCodec`, `audioCodec`, `fileSize`, `contentHash`, `validation`, và `items[]` (3.3) |
| `GET /compositions/{id}/video` | Stream MP4, hỗ trợ `Range` và `?download=1`, như `/video-projects/{id}/video` |
| `POST /compositions/{id}/cancel` | → `CANCELLED` |
| `POST /compositions/{id}/stages/{stage}/retry` | Chạy lại một stage → `RECEIVED` |
| `GET /compositions` | Lọc `status`, `metadata.recap_group_id` (khớp chính xác); phân trang con trỏ |
| `DELETE /compositions/{id}` | Xóa composition và file đầu ra, không đụng project nguồn |

Trạng thái: `RECEIVED → VALIDATING → RENDERING → OUTPUT_VALIDATION → COMPLETED`, nhánh `FAILED`, `CANCELLED`. Không có bước duyệt script. news-story poll nền như `poll_video_project` (mục 9.9); webhook là tùy chọn tăng tốc (tài liệu Vimo, mục 7.3).

### 3.3 `output.items[]` — bản đồ phần tử trong video

```json
{"index": 4, "type": "project_scenes", "start_ms": 9500, "end_ms": 31200,
 "video_project_id": "cmwr…", "scene_ids": ["scene_01","scene_02","scene_03"],
 "chapter": "ĐỐI NGOẠI - APEC"}
```
Phần tử `card` trả thêm `style` và `lines` đã gửi, ví dụ `{"type":"card","style":"chapter","lines":["PHẦN 1","THẾ GIỚI","3 tin"],"start_ms":3500,"end_ms":6500}`;
news-story dựa vào đó để sinh mốc chương (`chapters.txt`) cho mô tả YouTube.

## 4. Vimo dùng lại gì, dựng mới gì

| Dùng lại từ nguồn (không tạo mới) | Dựng mới trong composition |
|---|---|
| Audio TTS của từng scene (cắt từ `audio.segments[]` theo `startMs/endMs`) | Timeline tổng, mốc thời gian mới |
| — | **Scene sinh mới** `generated_scene` (lời dẫn mở, thống kê): LLM viết lời, TTS đọc; xem tài liệu Vimo mục 5A |
| Ảnh/hình đã chọn cho từng scene và chuyển động (`timeline.visual[]`: `storage_uri`, `motion`, `crop_mode`) | Bố cục theo `output.width/height` (không lồng bố cục dọc vào khung ngang) |
| Văn bản scene: `headline`, `subtitle`, `narration` (nguồn của phụ đề) | Phụ đề đốt lại theo khung đầu ra |
| Thẻ đồ họa/infographic của scene `information_card` (xem câu hỏi mở 5) | Thẻ chữ (`card`), fade âm hình, hạ tầng render |

Không đưa thẻ thumbnail đầu nguồn (`__thumbnail__`) vào recap.

## 5. Timing câu cho audio (điều kiện để `drop_trailing_sentences` chính xác)
- Mỗi `audio.segments[]` phải có `sentences[{text, start_ms, end_ms}]`, tính theo mốc audio của segment. Ưu tiên timepoint do TTS cung cấp (SSML `<mark>`), nếu không thì forced alignment.
- Sai số mục tiêu ≤ **150 ms** so với ranh giới nghe được; tách câu theo `. ? !` như news-story đang tách lời đọc.
- Project cũ: `POST /video-projects/{id}/audio/align` (idempotent) tính timing từ file audio đã lưu, không tạo lại TTS.
- Thiếu timing mà request có `drop_trailing_sentences` → `422 SENTENCE_TIMINGS_UNAVAILABLE`. Không đoán theo khoảng lặng.

## 6. Giữ nguồn tồn tại
- Composition tham chiếu project nguồn ⇒ Vimo không dọn script/audio/ảnh của nguồn đó khi composition còn sống, hoặc trả `410 SOURCE_ARTIFACT_MISSING` ngay ở `VALIDATING`, trước khi tốn render.
- Chính sách lưu trữ hiện tại của Vimo: cần owner xác nhận (câu hỏi mở 1). Tùy chọn `POST/DELETE /video-projects/{id}/pin`.

## 7. Yêu cầu phi chức năng

| Mục | Yêu cầu |
|---|---|
| Hiệu năng | Recap ~20 phút, 15 nguồn, 1080p dựng ≤ **1× thời lượng** trên máy Vimo. Tham chiếu: dựng thử bằng ffmpeg `veryfast` mất khoảng 9 phút cho bản ngang 19:35. |
| Timeout | Dùng chung `VIMO_MAX_RENDER_SECONDS` (10800 s) → `FAILED` với `RENDER_TIMEOUT`. |
| Đồng thời | Tối đa N composition cùng lúc (cấu hình), phần còn lại ở `RECEIVED`; không chặn pipeline video thường. |
| Âm lượng | `normalize_loudness_lufs` tùy chọn, mặc định tắt. Dựng thử **chưa đo** độ lệch âm lượng giữa các nguồn khác template. |
| Truy cập | Client server-to-server của news-story qua được lớp bảo vệ phía trước (token dịch vụ hoặc allowlist IP), không phụ thuộc User-Agent. |
| Quan sát | Theo [obskit-workflow-tracing-spec.md](obskit-workflow-tracing-spec.md): mỗi composition là một workflow; `VALIDATING`/`RENDERING`/`OUTPUT_VALIDATION` là step; thuộc tính `recap_group_id`. |

## 8. Mã lỗi Vimo (`{ "code", "message", "details" }`)

| HTTP | `code` |
|---|---|
| 400 | `INVALID_REQUEST` |
| 404 | `SOURCE_NOT_FOUND`, `SCENE_NOT_FOUND`, `COMPOSITION_NOT_FOUND` |
| 404 | (thêm) `AUDIO_TRACK_NOT_FOUND` |
| 409 | `SOURCE_NOT_COMPLETED`, `CONTENT_HASH_MISMATCH`, `SOURCE_VERSION_MISMATCH`, `IDEMPOTENCY_CONFLICT` |
| 410 | `SOURCE_ARTIFACT_MISSING` |
| 422 | `SENTENCE_TIMINGS_UNAVAILABLE`, `TOTAL_DURATION_EXCEEDED`, `TOO_MANY_ITEMS`, `UNSUPPORTED_OUTPUT_PROFILE`, `CARD_TEXT_TOO_LONG` |

## 9. news-story: group recap và API

news-story chỉ quản lý **group**, không dựng video. Group mới thuộc loại **`weekly_recap`**, tách khỏi `same_event`/`topic_series`
(không bị khóa thành viên theo các loại đó, không bị `GroupProposalWorker` tự duyệt hay tự loại thành viên, không bao giờ "materialize" thành cluster tổng hợp).

### 9.1 Mô hình

```json
{
  "group_id": "grp_…", "group_type": "weekly_recap",
  "week": "2026-W47", "period": {"from": "2026-11-16", "to": "2026-11-22"},
  "title": "Điểm tin tuần 16-22/11/2026",
  "status": "draft",
  "chapters": [{"chapter_id": "ch_01", "title": "ĐỐI NGOẠI - APEC"}],
  "items": [
    {"cluster_id": "9f4b9389-…", "chapter_id": "ch_01",
     "video_project_id": "cmwr…", "video_generation_id": "video_…", "content_hash": "4899c6aa…",
     "script_version": 1, "audio_track_id": "cmwr…", "audio_version": 1,
     "drop_trailing_sentences": 1}
  ],
  "output": {"width": 1920, "height": 1080, "fps": 30},
  "vimo": {"composition_id": null, "status": null, "sent_at": null, "completed_at": null, "failure": null},
  "revision": 1, "created_at": "…", "updated_at": "…"
}
```

- Thứ tự = thứ tự `items`. Mỗi item chụp lại (`video_project_id`, `video_generation_id`, `content_hash`) tại thời điểm thêm,
  để biết nguồn có bị dựng lại sau đó không.
- Điều kiện thêm cluster: có video job `PUBLISHED` (`upload_status`) với `video_status: READY` và `vimo_project_id`. Không thỏa → `409`.
- Trạng thái: `draft → sent → rendering → completed`, nhánh `failed`, `cancelled`. Sau khi `sent`, chỉ `GET` được; muốn sửa phải `reopen` (chỉ từ `failed`/`cancelled`/`completed`).

### 9.2 API (`/story-intelligence/recap-groups`, header `X-Story-Api-Token`)

| Gọi | Mô tả |
|---|---|
| `POST /trigger-weekly` | Body `{week?: "2026-W47", dry_run?: false}`; mặc định là tuần vừa qua (Thứ Hai–Chủ Nhật, giờ VN). Idempotent theo tuần: gọi lại trả group cũ (`200`) thay vì tạo trùng; tạo mới trả `201`. Chọn tin theo luật 9.3, tạo group `draft`. **Không tự gửi sang Vimo.** `dry_run` trả `picked` và `rejected` (kèm `reason`) mà không ghi gì và không gọi Vimo. Tin Vimo không có script/TTS bị bỏ qua và liệt kê trong `skipped`. |
| `POST /` | Tạo group thủ công: `{title, period?, cluster_ids?[]}` |
| `GET /`, `GET /{id}` | Danh sách / chi tiết (kèm tóm tắt từng cluster: tiêu đề, danh mục, ngày đăng, `youtube_url`, thời lượng, tỉ lệ khung) |
| `POST /{id}/clusters` | `{cluster_ids[], position?}` thêm vào; cluster đã có thì bỏ qua |
| `DELETE /{id}/clusters` | `{cluster_ids[]}` bớt đi |
| `PUT /{id}/order` | `{cluster_ids: [...]}` sắp lại; phải là hoán vị đúng của tập hiện tại, nếu không `422` |
| `PUT /{id}/chapters` | `{chapters:[{chapter_id?, title}], assignments:{cluster_id: chapter_id}}` |
| `PATCH /{id}` | `title`, `output`, `period`, `drop_trailing_sentences` (mặc định cả group, 0–3), `item_drop` (`{cluster_id: số câu}` ghi đè theo cluster) |
| `POST /{id}/refresh-sources` | Đọc lại `script_version`, `audio_track_id`, `content_hash` từ Vimo cho mọi mục (khi video nguồn đã dựng lại) |
| `POST /{id}/merge` | `{source_group_ids[], mode: "append"\|"interleave"}` gộp các group `weekly_recap` `draft` khác vào group này (loại trùng cluster, giữ thứ tự), rồi đánh dấu các group nguồn `merged` |
| `POST /{id}/send` | Kiểm tra (9.4) rồi gọi `POST /compositions` của Vimo; lưu `composition_id`; `Idempotency-Key = group_id + revision`. Trả `202`. `?dry_run=true` chỉ kiểm tra và trả body sẽ gửi. |
| `GET /{id}/status` | Poll Vimo, cập nhật `vimo.*`, trả trạng thái |
| `POST /{id}/cancel`, `POST /{id}/reopen` | Hủy composition / mở lại để sửa |
| `GET /{id}/video` | Phát MP4 composition qua story-api (Range), kiểu như `/clusters/{id}/video/file` |
| `GET /{id}/chapters.txt` | Mốc chương `mm:ss Tiêu đề` từ `output.items[]`, để dán vào mô tả YouTube |

Mọi lệnh sửa tăng `revision` và dùng khóa lạc quan: hai người sửa cùng lúc thì người sau nhận `409`. `409` nếu group không ở `draft`.
`DELETE /{id}/clusters` nhận danh sách trong body JSON (cần client hỗ trợ body cho DELETE).

### 9.3 Luật chọn tin của `trigger-weekly` (đã cài đặt, `services/recap_selector.py`)
1. Video đã đăng (`upload_status: PUBLISHED`, `video_status: READY`) trong tuần, có `vimo_project_id`.
2. Loại: cluster đã gộp vào group `same_event` (`folded_into_group_id`); danh mục trong `RECAP_EXCLUDE_CATEGORIES`;
   tin có từ khóa trong `RECAP_EXCLUDE_KEYWORDS` (mặc định tin hình sự/xử án: bắt, khởi tố, truy nã, tạm giữ, sát hại, giết, ma túy, lừa đảo, xét xử, tử vong, tù, bị cáo, bị can).
   Bước này tránh vô tình đưa lại nội dung hình sự nêu tên cá nhân; người duyệt vẫn thêm tay được.
3. Chia chương theo `category_id` của cluster (thứ tự cố định: thời sự, thế giới, chính sách, kinh doanh, sức khỏe, giáo dục, pháp luật, công nghệ, thể thao, giải trí, tâm sự, ý kiến; danh mục trống vào "TIN KHÁC").
4. Chọn **xen kẽ giữa các chương**: mỗi vòng lấy tin tốt nhất của từng chương, tối đa `RECAP_MAX_PER_CHAPTER` (5) mỗi chương và `RECAP_MAX_ITEMS` (15) tổng.
   Trong một chương, tin nhiều bài báo hơn (`article_count`) lên trước, rồi đến điểm trend. (Xếp thẳng theo điểm trend toàn cục đã thử trên dữ liệu thật: nhóm giải trí chiếm 5/15 chỗ và các tin lớn bị loại.)
5. Vượt `RECAP_MAX_MINUTES` (mặc định **60**, đã nâng từ 25 để khớp quy tắc "dài hơn thì giữ lại") thì bỏ dần tin kém quan trọng nhất. Trần này chỉ chặn việc chọn tự động; thêm tay không bị chặn.
6. Kết quả xếp theo chương rồi theo giờ đăng. Luôn là `draft` để người duyệt; vẫn cần người xem lại, vì mức quan trọng chỉ là xấp xỉ.

### 9.4 Kiểm tra trước khi gửi (`send`)
- ≥ 3 cluster; mọi cluster còn video hợp lệ; `content_hash` hiện tại của Vimo khớp bản chụp (không khớp → báo cho người dùng chọn tiếp tục hay cập nhật).
- Gọi `POST /compositions?dry_run=true` của Vimo để lấy `estimated_duration_ms` và `shortfall_ms`; ≤ trần kỹ thuật của Vimo (mặc định 180 phút).
- Thứ tự và chương đầy đủ (mỗi cluster có chương nếu group có chương).

### 9.5 Trigger hằng tuần
- Một vòng lặp trong story-api (`services/recap_weekly_loop.py`, cùng mô hình `GroupProposalWorker`): từ Thứ Hai 06:00 (UTC+7) trở đi, nếu tuần trước chưa có group thì gọi `trigger-weekly`. Kiểm tra mỗi 15 phút; service tắt vào Thứ Hai thì tạo bù khi chạy lại.
  Cấu hình: `RECAP_WEEKLY_ENABLED`, `RECAP_WEEKLY_WEEKDAY` (0 = Thứ Hai), `RECAP_WEEKLY_HOUR`, `RECAP_WEEKLY_CHECK_INTERVAL_SECONDS`.
- Worker Obskit `recap-weekly`; mỗi lần thực sự tạo group là một job (thuộc tính `week`). Lượt kiểm tra không có việc không tạo job.
  Job chỉ là lớp vỏ của bước đầu workflow `news-recap` (mục 9.7).
- Tùy chọn `RECAP_AUTO_SEND=false` (mặc định). Chỉ bật sau khi tin cậy luật chọn.

### 9.7 Workflow Obskit `news-recap`
Cả vòng đời recap là **một workflow** (`workflow_id: news-recap`, `run id = group_id`, trace id suy ra từ run id), không phải các job rời nhau:

| Bước | Bắt đầu | Kết thúc |
|---|---|---|
| `select` | `trigger-weekly` / tạo tay bắt đầu chọn tin | Tạo xong group (metadata: số mục, số tin bị bỏ qua, tuần). Lỗi → `select` fail và workflow fail, không để lại group |
| `review` | Ngay sau `select` | `send` thành công (người duyệt đã sửa xong) |
| `render` | `send` | Vimo `COMPLETED` → workflow hoàn tất; `FAILED` → bước và workflow fail; `cancel` → workflow cancelled |

- `reopen` bắt đầu lượt thử mới của `review`; `send` tiếp theo là lượt mới của `render`. Số lượt = số composition đã đóng + 1 (lấy từ `vimo_history`), nên không cần lưu thêm trạng thái.
- Group bị `merge` vào group khác: workflow của group nguồn kết thúc ở trạng thái cancelled.
- Mọi lời gọi sang Vimo (`create`/`get`/`cancel` composition) chạy trong ngữ cảnh của run này, nên mang `traceparent` và `x-obskit-workflow-run-id`; Vimo nên tiếp tục cùng trace (mục 7, Quan sát).
- Đăng YouTube chưa thuộc workflow này. Khi có bước đăng recap, thêm bước `upload` sau `render` theo cùng cách với workflow `news-video`.
- Cài đặt: `services/recap_workflow_tracer.py`; hook do `RecapGroupService` gọi, mọi hook nuốt lỗi của chính nó.

### 9.8 Scene sinh mới: lời dẫn mở và thống kê (đề xuất, chưa cài đặt phía news-story)
Quy tắc "Vimo không gọi LLM" đã được bỏ cho **scene sinh mới**: Vimo viết lời bằng LLM và đọc bằng TTS (tài liệu Vimo, mục 5A). Scene nguồn vẫn dùng lại nguyên TTS.
Phía news-story sẽ cần:
- Trường group `generated: [{kind: "intro"|"statistics", position, hints?, enabled}]`; mặc định bản nháp hằng tuần có `intro` ngay sau thẻ tiêu đề.
  `PATCH /{id}` sửa; `send` đưa thành `generated_scene` trong body gửi Vimo.
- `data` cho `statistics` do news-story tính từ group (số tin, tin theo chương, tổng thời lượng nguồn), không do người gọi gõ tay; người dùng chỉ thêm `hints`.
- Trạng thái group mới `awaiting_narration` khi Vimo báo `NARRATION_REVIEW_REQUIRED`, và các route chuyển tiếp: `GET /{id}/generated`, `PUT /{id}/generated/{item_index}`,
  `POST /{id}/generated/{item_index}/regenerate`, `POST /{id}/approve-narration`. Hiện `refresh_status` gộp mọi trạng thái không kết thúc thành `rendering`, nên cần sửa.
- Workflow `news-recap` (9.7) thêm bước `narration` giữa `review` và `render`, chỉ khi group có scene sinh: bắt đầu khi `send`, kết thúc khi `approve-narration`.
- Lưu lời Vimo đã sinh (`narration`, `model`, `prompt_version`, `edited`) từ `output.items[]` vào group để đối chiếu và hiển thị.
- Đây là nội dung do mô hình viết đăng công khai: giữ mặc định `generated_text_review: required`, và để một người đọc lời trước khi cho phát hành.
- Thời lượng: group có `target_duration_ms` (mặc định `RECAP_TARGET_MINUTES` = 20 phút) gửi kèm. Vimo ghép thêm khi ngắn, giữ trọn khi dài (tài liệu Vimo, mục 5B).
  Nếu Vimo trả `shortfall_ms > 0` (kể cả ở `send?dry_run=true`), news-story báo cho người duyệt "thiếu N phút, hãy thêm cluster"; **thêm cluster là cách sửa duy nhất**, Vimo không tự sửa.
- Đã chốt: `RECAP_MAX_MINUTES` của bộ chọn tin nâng từ 25 lên 60 phút (cấu hình được), nên bản nháp tự động ~20 phút không bị cắt tin.

### 9.9 Nhận kết quả từ Vimo: poll nền dùng chung + webhook dùng chung (đã cài đặt)
- **Poll nền dùng chung:** không có thread/loop riêng cho recap. Vòng reconcile sẵn có của auto-publish (`services/auto_publish_worker_loop.py`, mỗi 5 phút, cùng chỗ với `video-reconcile`)
  gọi thêm `RecapGroupService.reconcile`: đọc lại mọi group `sent`/`rendering` từ Vimo, nên kết quả được ghi nhận dù không ai gọi `/status` và dù không có webhook.
  Group nằm lâu hơn `VIMO_MAX_RENDER_SECONDS` bị chuyển `failed` (`RENDER_TIMEOUT`) thay vì chờ mãi. Có việc mới báo một job Obskit `recap-reconcile`; tick rảnh không tạo job.
- **Webhook dùng chung:** một endpoint `POST /story-intelligence/webhooks/{source}` cho mọi nguồn (hiện `vimo`), xác thực bằng HMAC (`X-Webhook-Signature`), không dùng `X-Story-Api-Token`.
  `WebhookDispatcher` chọn handler theo nguồn và tiền tố loại sự kiện; thêm nguồn mới chỉ cần đăng ký handler. Nguồn chưa đặt secret trả `503` (tắt).
  - `composition.*` → làm mới group sở hữu composition đó (`refresh_status`).
  - `video_project.*` → nếu video cluster còn `GENERATING` thì đảm bảo có poller (poll sẵn có tự dừng nếu đã có).
  - Webhook chỉ là tín hiệu đánh thức: trạng thái luôn đọc lại từ Vimo; sự kiện trùng/lệch thứ tự vô hại; loại sự kiện hoặc id lạ trả `200 handled:false` (không gây retry).
- Cấu hình: `WEBHOOK_VIMO_SECRET`, `WEBHOOK_MAX_SKEW_SECONDS` (300). Mã: `api/routes_webhooks.py`, `services/webhook_signature.py`, `services/webhook_dispatcher.py`, `services/vimo_webhook_handlers.py`.

### 9.6 Dữ liệu và bảo trì
- Collection mới `recap_groups` (`repositories/recap_group_repository.py`; không dùng `cluster_groups`, tránh lẫn luồng `GroupProposalWorker`). Chỉ mục: `group_id` duy nhất; `week` duy nhất một phần (chỉ khi `week` là chuỗi, nên các group thủ công có `week: null` không va nhau). Chỉ mục được tạo khi story-api khởi động.
- Group `topic_series` `grp_6f5c309e9d0d4087` đã tạo thử ("Điểm tin tuần 16-21/11/2026", 11 cluster) dùng sai mô hình; sau khi có loại mới, chuyển sang `weekly_recap` rồi reject nó.

## 10. Tiêu chí nghiệm thu
Vimo:
1. Composition 15 nguồn (10 dọc + 5 ngang) ra 1920×1080 và 1080×1920, 30 fps, H.264/AAC 48 kHz, thời lượng bằng tổng các phần tử ±100 ms.
2. Không clip nào bị đặt vào khung không phải tỉ lệ gốc kiểu "ảnh nhỏ giữa nền mờ" ở cả hai tỉ lệ đầu ra.
3. `drop_trailing_sentences: 1` loại đúng câu hỏi cuối, không cắt vào giữa từ (kiểm tay ≥ 10 scene, sai số ≤ 150 ms).
4. Cùng `Idempotency-Key` hai lần → một composition; khác body → 409.
5. Nguồn dựng lại (hash đổi) + `expected_content_hash` cũ → 409, không tốn render.
6. Hủy khi `RENDERING` → `CANCELLED`, không để file dở.
7. Composition không có scene sinh: log không có lời gọi TTS/LLM nào. Có scene sinh: chỉ gọi cho đúng các scene đó.
8. Client Python mặc định (không giả User-Agent) không bị 403.

news-story:
9. `trigger-weekly` gọi hai lần cùng tuần → một group; `dry_run` không ghi gì.
10. Thêm/bớt/sắp xếp/gộp đúng; `order` sai tập → 422; sửa group đã `sent` → 409.
11. `send` với nguồn thiếu video → 409 kèm danh sách cluster lỗi; `send` hợp lệ → có `composition_id`.
12. Không group `weekly_recap` nào bị `GroupProposalWorker` chạm vào; cluster có thể đồng thời thuộc `same_event`/`topic_series` và `weekly_recap`.

## 11. Lộ trình đề xuất
1. **P0:** Vimo `POST/GET /compositions` + `project_scenes` + `card` + `output.items[]`; news-story `recap-groups` (tạo, sửa, sắp xếp, gộp, `send`, `status`), chưa có timing câu (không dùng `drop_trailing_sentences`).
2. **P1:** timing câu + `drop_trailing_sentences`; backfill; giữ nguồn; `trigger-weekly` + vòng lặp hằng tuần; `chapters.txt`.
3. **P2:** `normalize_loudness_lufs`, crossfade hình, `pin`, `RECAP_AUTO_SEND`.

## 12. Câu hỏi mở
1. Chính sách xóa artifact hiện tại của Vimo (bao lâu, tiêu chí nào)? Quyết định mục 6.
2. TTS đang dùng (`google-cloud-tts`, `vi-VN-Chirp3-HD-Kore`) có trả timepoint câu không, hay phải forced alignment?
3. Vimo lưu đủ cho từng project: script, audio theo scene, ảnh đã chọn, timeline? Dữ liệu `/timeline` đã thấy có `visual[]` kèm `storage_uri` và `motion`; cần xác nhận ảnh gốc (không phải ảnh đã nhúng chữ).
4. Trần kỹ thuật 180 phút / 80 phần tử có phù hợp tài nguyên máy dựng?
5. Scene `information_card` / `animation_plan` (infographic, ví dụ "6 trụ cột") được vẽ lại từ dữ liệu hay đã là ảnh sẵn trong timeline? Nếu là dữ liệu, Vimo dùng lại renderer đó trong composition.
6. Một recap có cần xuất cả hai tỉ lệ (9:16 và 16:9) từ một request không? Nếu có, `output` thành mảng profile.
7. Phía news-story: mốc "tuần" tính Thứ Hai–Chủ Nhật theo giờ VN, kích hoạt Thứ Hai 06:00 — có đúng ý?

## Phụ lục. Dựng thử bằng ffmpeg (tham chiếu)
- 15 video nguồn tải qua `GET /video-projects/{id}/video`; mốc scene từ `GET /video-projects/{id}/output`.
- Bỏ 2 giây đầu (thẻ thumbnail), cắt đến hết scene cuối trừ câu hỏi gọi bình luận (đoán theo khoảng lặng).
- Chuẩn hóa H.264 CRF 21, 30 fps, AAC 160 kbps 48 kHz stereo, fade âm 50 ms vào / 200 ms ra; nối bằng concat demuxer.
- Thẻ chữ: nền `#0f1b33`, Arial Bold, fade 400 ms.
- Kết quả: bản ngang 1920×1080 dài 19:35 (104 MB); bản dọc 1080×1920 đang dựng.
- Hạn chế: xem mục 2.
