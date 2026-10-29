# Đặc tả: đặt lại thumbnail cho video đã đăng (yb-integration)

Trạng thái: đề xuất, chưa triển khai. Viết ngày 2026-10-28.

## 1. Bối cảnh

Video `1VW0y60kJrM` ("Phó Thủ tướng Nguyễn Văn Thắng chỉ đạo xem xét giảm giá điện và thuế xăng") đăng lên channel mới `@tin360-chinh-sach` bằng publication job 788 và không có thumbnail.

Những gì đã xác nhận:

- story-api gửi `thumbnail_url` đúng lúc `POST /video-projects`
  (`clients/youtube_integration_client.py:84`). Project
  `vimo-cmvraifm4036jui4sck9ptzzn` lưu đúng URL
  `https://im.vimob.sbs/api/v1/images/image_756c9c41c24b4982bb5f155e5e265d10`, ảnh JPEG tải được (200).
- Job 788 kết thúc `PUBLISHED`, `attempts[0].status = success`, `error_message = null`.
  `audit_logs` không có bước đặt thumbnail (chỉ `create, validate, approve, upload_start, upload_success, publish`).
- Các job cũ (780–787, channel `@tin-360-pr`) có audit log y hệt. Điểm khác duy nhất là channel đích.

Nghi vấn: YouTube từ chối `thumbnails.set` với channel chưa xác minh số điện thoại, và yb-integration nuốt lỗi này. Việc này chưa xác nhận được vì log yb-integration không truy cập được từ repo này.

Hiện API không có cách nào đặt thumbnail sau khi video đã đăng. Chỉ có `POST /publication-jobs/{id}/retry`, mà retry job đã `PUBLISHED` có nguy cơ upload trùng video.

## 2. Mục tiêu

1. Đặt (hoặc đặt lại) thumbnail cho một video đã đăng, không upload lại video.
2. Mọi lần đặt thumbnail, kể cả lúc đăng lần đầu, phải để lại kết quả thấy được trong job (thành công hoặc lỗi kèm lý do).

Ngoài phạm vi: sinh ảnh thumbnail (vimo-ai lo), đổi title/description.

## 3. Route mới

```
POST /publication-jobs/{job_id}/thumbnail
```

### Request

```json
{
  "thumbnail_url": "https://im.vimob.sbs/api/v1/images/image_756c9c41c24b4982bb5f155e5e265d10",
  "requested_by": "story-intelligence-auto"
}
```

| Trường | Bắt buộc | Ghi chú |
|---|---|---|
| `thumbnail_url` | không | Mặc định lấy `thumbnail_url` của video project. Nếu cả hai đều không có thì trả 422. |
| `requested_by` | không | Ghi vào audit log, mặc định `"api"`. |

### Điều kiện

- Job phải có `status = PUBLISHED` và `published_video.youtube_video_id` khác rỗng. Ngược lại trả `409`.
- `thumbnail_url` phải là http(s). Tải về tối đa 2 MB, định dạng JPEG/PNG/GIF/BMP (giới hạn của YouTube `thumbnails.set`). Vi phạm trả `422`.
- Nếu `thumbnail_url` truyền vào khác URL của project, cập nhật `thumbnail_url` của project. Project đang `is_immutable` nên ghi riêng vào `publication_job`, không sửa project.

### Hành vi

1. Tải ảnh từ `thumbnail_url`.
2. Gọi YouTube Data API `thumbnails.set` với `videoId` của job, dùng token của account sở hữu `channel_id`.
3. Ghi `audit_logs` và `upload_history` (xem mục 4).
4. Trả kết quả đồng bộ. Cả bước tải ảnh và `thumbnails.set` chạy trong request, timeout 30 giây.

Idempotent: gọi lại với cùng ảnh vẫn hợp lệ và đặt lại thumbnail, không tạo job mới, không đụng tới file video.

### Response 200

```json
{
  "job_id": 788,
  "youtube_video_id": "1VW0y60kJrM",
  "thumbnail_status": "SET",
  "thumbnail_url": "https://im.vimob.sbs/api/v1/images/image_756c9c41c24b4982bb5f155e5e265d10",
  "set_at": "2026-10-28T03:12:00Z"
}
```

### Lỗi

| HTTP | `code` | Khi nào |
|---|---|---|
| 404 | `JOB_NOT_FOUND` | Không có job. |
| 409 | `JOB_NOT_PUBLISHED` | Job chưa `PUBLISHED`. |
| 422 | `INVALID_THUMBNAIL` | URL không hợp lệ, ảnh quá 2 MB hoặc sai định dạng. |
| 502 | `THUMBNAIL_FETCH_FAILED` | Không tải được ảnh từ `thumbnail_url`. |
| 403 | `CHANNEL_NOT_VERIFIED` | YouTube trả `forbidden` vì channel chưa xác minh để dùng thumbnail tuỳ chỉnh. Kèm thông điệp: "Xác minh tại youtube.com/verify". |
| 502 | `YOUTUBE_ERROR` | Lỗi YouTube khác. Trả nguyên `reason` và `message` của YouTube trong `detail`. |

Body lỗi dùng cùng dạng với các route khác của yb-integration: `{"detail": "...", "code": "..."}`.

## 4. Ghi nhận kết quả (áp dụng cả lúc đăng lần đầu)

Đây là phần quan trọng nhất: hiện lỗi thumbnail bị im lặng.

- Sau `upload_success`, worker phải đặt thumbnail nếu project có `thumbnail_url`, rồi ghi một trong hai:
  - `audit_logs`: `thumbnail_set` (`details`: `thumbnail_url`) hoặc `thumbnail_failed` (`details`: `code`, `reason`, `message`).
  - `upload_history`: `event_type = THUMBNAIL_SET` hoặc `THUMBNAIL_FAILED`, kèm `provider_status` và `provider_response`.
- Lỗi đặt thumbnail không làm job thất bại (video vẫn đăng bình thường), nhưng `GET /publication-jobs/{id}` phải trả thêm trường:

```json
"thumbnail": {
  "status": "SET | FAILED | NOT_REQUESTED",
  "error_code": "CHANNEL_NOT_VERIFIED",
  "updated_at": "2026-10-28T01:04:12Z"
}
```

Nhờ đó story-api đọc được trạng thái thay vì phải đoán.

## 5. Thay đổi bên story-api (sau khi route có)

1. `clients/youtube_integration_client.py`: thêm `set_thumbnail(job_id, thumbnail_url=None)` gọi route trên. Giữ đúng quy ước layering (`api → services → clients`).
2. `services/video_publish_service.py`: sau `_poll_upload` thấy `PUBLISHED`, đọc `thumbnail.status`. Nếu `FAILED` hoặc thiếu, ghi cảnh báo vào publication và hiển thị trong dashboard.
3. Thêm route `POST /story-intelligence/clusters/{cluster_id}/video/thumbnail` để bấm "Đặt lại thumbnail" trên dashboard. Route đọc `thumbnail_url_for(job)` rồi gọi client.
4. Test: client (payload, các mã lỗi), service (đánh dấu cảnh báo khi `FAILED`), route (404/409/200).

## 6. Kiểm thử phía yb-integration

- Job `PUBLISHED` với channel đã xác minh: `SET`, audit log có `thumbnail_set`.
- Channel chưa xác minh: `403 CHANNEL_NOT_VERIFIED`, audit log có `thumbnail_failed`, job vẫn `PUBLISHED`.
- Job chưa `PUBLISHED`: `409`.
- Ảnh > 2 MB hoặc sai định dạng: `422`.
- Gọi hai lần liên tiếp: cả hai thành công, không phát sinh job hoặc upload mới.
- Đường đăng lần đầu: thumbnail được đặt tự động và trạng thái xuất hiện trong `GET /publication-jobs/{id}`.

## 7. Câu hỏi cần chốt

1. Token OAuth của `@tin360-chinh-sach` có scope đủ cho `thumbnails.set` (`youtube` hoặc `youtube.force-ssl`) không?
2. Channel `@tin360-chinh-sach` đã xác minh số điện thoại chưa? Cần xác nhận trước khi triển khai, vì nếu chưa thì route mới chỉ trả `CHANNEL_NOT_VERIFIED`.
3. Ai sở hữu repo yb-integration và triển khai ở `yt.vimob.sbs`?
