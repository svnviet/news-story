# Spec: sửa SEO và thumbnail của video (story-api)

Base URL: `STORY_API_PUBLIC_URL` (mặc định `http://127.0.0.1:8003`). Xác thực: header `X-Story-Api-Token`, so với biến môi trường `STORY_API_TOKEN` (để trống thì không kiểm tra; sai hoặc thiếu trả 401). `{id}` là `cluster_id`.

Mọi route dưới đây gọi vào story-api, không gọi thẳng yb-integration hay thumbnail service. story-api tự gọi `PATCH /publication-jobs/{job_id}/metadata`, `POST /publication-jobs/{job_id}/thumbnail` và `POST /api/v1/thumbnails`, với `job_id` lấy từ `yb_job_id` đã lưu trên video job.

## 1. Bảng tóm tắt

| Giá trị | Video chưa đăng | Video đã đăng (`PUBLISHED`) |
|---|---|---|
| `title`, `description`, `tags` | `PUT /story-intelligence/clusters/{id}/video/seo` | `PATCH /story-intelligence/clusters/{id}/video/seo/youtube` |
| `category_id` | không hỗ trợ (upload luôn dùng `22`) | `PATCH .../video/seo/youtube` |
| `thumbnail_text` (và ảnh nền, style) | `PUT /story-intelligence/clusters/{id}/video/thumbnail` | cùng route, tự đẩy lên YouTube |

Video đang `UPLOADING` thì cả ba nhóm đều trả `409`.

## 2. Đọc giá trị hiện tại

`GET /story-intelligence/clusters/{id}/video/seo`

```json
{
  "auto":      {"title": "...", "description": "...", "tags": ["..."]},
  "overrides": {"title": "..."},
  "effective": {"title": "...", "description": "...", "tags": ["..."]}
}
```

- `auto`: giá trị tự sinh. `overrides`: phần đã sửa tay. `effective`: giá trị sẽ gửi (hoặc đã gửi) lên YouTube.
- `404` nếu cluster chưa có video job.

## 3. title, description, tags

### Trước khi đăng: `PUT .../video/seo`

```json
{"title": "...", "description": "...", "tags": ["lãi suất agribank", "lai suat agribank"]}
```

Cả ba trường đều tùy chọn. **PUT thay toàn bộ phần sửa tay**: trường bỏ trống hoặc `null` quay về giá trị tự sinh. Giá trị được áp dụng lúc upload.

`DELETE .../video/seo` xóa hết phần sửa tay.

| Trường | Giới hạn (vi phạm trả `422`) |
|---|---|
| `title` | không rỗng, tối đa 100 ký tự |
| `description` | tối đa 5000 ký tự |
| `tags` | bỏ trùng không phân biệt hoa thường; tổng ≤ 450 byte, mỗi tag tính byte UTF-8 + 1 (dấu phẩy) + 2 nếu có khoảng trắng |

Response: cùng dạng với `GET .../video/seo`.

### Sau khi đăng: `PATCH .../video/seo/youtube`

```json
{"title": "...", "description": "...", "tags": ["..."], "category_id": "25"}
```

Cả bốn trường tùy chọn. **PATCH chỉ đổi trường được gửi.** Trường bỏ trống hoặc `null` giữ nguyên giá trị đang có trên YouTube (kể cả chỉnh tay trong YouTube Studio). Cần ít nhất một trường, nếu không trả `422`. Giới hạn `title`, `description`, `tags` như trên; `category_id` không được rỗng.

story-api chuyển yêu cầu sang `PATCH /publication-jobs/{job_id}/metadata` (`requested_by` là `story-intelligence`), rồi gộp title/description/tags vào `overrides`. `category_id` không được lưu lại và không hiện trong `GET`.

| HTTP | Khi nào |
|---|---|
| 404 | Cluster không tồn tại |
| 409 | Video chưa `PUBLISHED`, hoặc thiếu `yb_job_id` |
| 422 | Vi phạm giới hạn, hoặc không có trường nào |
| khác | Lỗi từ yb-integration được chuyển nguyên status và nội dung |

## 4. thumbnail_text

`thumbnail_text` do vimo-ai sinh khi tạo script. Muốn đổi, gọi route render lại ảnh qua thumbnail service.

`GET /story-intelligence/clusters/{id}/video/thumbnail`

```json
{
  "text": "Tiêu đề vimo-ai chọn",
  "image_id": "src-a:0",
  "image_url": "https://nguon.example/anh-nen.jpg",
  "thumbnail_url": "https://im.vimob.sbs/api/v1/images/image_...",
  "override": null
}
```

`text` và `image_url` là lựa chọn gốc của vimo-ai (ảnh nền nguồn). `thumbnail_url` là ảnh sẽ dùng khi upload. `override` có dữ liệu sau khi đã render lại.

`PUT /story-intelligence/clusters/{id}/video/thumbnail`

```json
{
  "text": "Lãi suất Agribank hôm nay, Vietcombank giảm nhẹ",
  "background_image_url": "https://nguon.example/anh-nen.jpg",
  "style": "banner",
  "width": 1280,
  "height": 720,
  "badge_text": "TIN360",
  "footer_text": ""
}
```

Mọi trường đều tùy chọn.

| Trường | Ghi chú |
|---|---|
| `text` | Bỏ trống thì dùng `thumbnail_text` của vimo-ai. Tối đa 500 ký tự. Thumbnail service tự in hoa và ngắt dòng; `,` `.` hoặc `\n` là chỗ xuống dòng |
| `background_image_url` | Ảnh nền (JPEG/PNG/WEBP, ≤ 10 MB). Bỏ trống thì dùng ảnh nguồn vimo-ai chọn |
| `style` | `banner` (mặc định) hoặc `caption` |
| `width`, `height` | Phải đi cùng nhau. Mỗi chiều 320–4096, tổng tối đa 16 triệu pixel. Mặc định banner 1280×720, caption 1080×1920 |
| `badge_text` | Chỉ banner. Mặc định `TIN360`; `""` để ẩn; `null` dùng mặc định |
| `footer_text` | Chỉ banner. Mặc định `TIN TỨC THỜI SỰ MỚI NHẤT NĂM {năm}`; `""` để ẩn |

Luồng xử lý: story-api tải ảnh nền, gọi `POST https://im.vimob.sbs/api/v1/thumbnails`, lấy `image_id`, dựng `thumbnail_url = https://im.vimob.sbs/api/v1/images/{image_id}`, lưu vào `thumbnail_override` (nên upload sau đó dùng ảnh này). Nếu video đã `PUBLISHED`, story-api gọi thêm `POST /publication-jobs/{job_id}/thumbnail` để đặt lên YouTube.

Response: giống `GET .../video/thumbnail`, `override` gồm `thumbnail_url`, `image_id`, `text`, `background_image_url`, `style`, `lines` (các dòng chữ thực tế đã in, chỉ có ở banner; dùng để kiểm tra cách ngắt dòng), `created_at`. Với video đã đăng, có thêm trường `youtube` là kết quả của yb-integration (`thumbnail_status`, `set_at`, ...).

| HTTP | Khi nào |
|---|---|
| 409 | Video đang `UPLOADING`, hoặc `PUBLISHED` nhưng thiếu `yb_job_id` |
| 415 | Ảnh nền không phải JPEG/PNG/WEBP |
| 422 | Thiếu text hoặc ảnh nền, text quá 500 ký tự, `style` sai, `width`/`height` không đi cùng nhau, tiêu đề quá dài không vừa ảnh (banner ngang tối đa 3 dòng, banner dọc tối đa 5 dòng), ảnh nền quá 10 MB; hoặc yb-integration trả `INVALID_THUMBNAIL` (ảnh sai định dạng hoặc quá 2 MB) |
| 403 | yb-integration trả `CHANNEL_NOT_VERIFIED`: kênh chưa xác minh số điện thoại |
| 502 | Thumbnail service hoặc yb-integration lỗi (`THUMBNAIL_FETCH_FAILED`, `YOUTUBE_ERROR`) |

Khi đẩy lên YouTube lỗi, story-api không lưu `thumbnail_override`.

`DELETE .../video/thumbnail` bỏ thumbnail đã render lại; lần upload sau quay về thumbnail của vimo-ai. Route này không đặt lại thumbnail cũ trên YouTube.

## 5. Hạn chế đã biết

- Thumbnail dài hơn 2 MB bị yb-integration từ chối. Với kích thước mặc định (1280×720), ảnh JPEG thường dưới mức này; `width`/`height` lớn có thể vượt.
- `PUT .../video/seo` chỉ có hiệu lực trước khi đăng; sau khi đăng phải dùng `PATCH .../video/seo/youtube`.
- Chưa có route đọc trạng thái thumbnail (`SET`/`FAILED`/`UNKNOWN`) từ `GET /publication-jobs/{job_id}` của yb-integration.
- Chưa kiểm tra việc rebuild video có xóa `seo_overrides`/`thumbnail_override` hay không.
- Các route chưa được gọi thử trên server thật.
