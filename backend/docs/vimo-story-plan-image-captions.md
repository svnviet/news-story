# StoryPlan: image captions (yêu cầu thay đổi cho vimo-ai)

Gửi cho: **news-vimo-ai / news-video-orchestrator** (service nhận StoryPlan).
Từ: story-intelligence (news-story). Trạng thái: **chờ vimo-ai chấp nhận schema**;
phía story-intelligence đã code xong, đang tắt (`SI_STORY_PLAN_IMAGE_CAPTIONS=false`).

## Vấn đề

`image_sources[]` hiện chỉ có `source_id` + `image_urls`. Để biết ảnh nào hợp cảnh nào,
vimo-ai phải nhìn ảnh (mô hình thị giác). Báo gốc đã có sẵn chú thích cho từng ảnh
(ví dụ "Các bị can (từ trái sang): Giả Thanh Vũ, Hiếu Hiền, ... - Ảnh: Công an cung cấp"),
nên gửi chú thích kèm ảnh thì ghép ảnh–cảnh được bằng văn bản, không cần mô hình lớn.
Trên case Hứa Minh Đạt: 93 ảnh sau khi bỏ trùng, 89 ảnh có caption, 51 ảnh có credit.

## Thay đổi schema (chỉ thêm, tất cả tùy chọn)

Endpoint **không đổi**, áp dụng cho cả hai:

- `POST /api/v1/story-plans/estimate` (StoryPlan trần)
- `POST /api/v1/video-projects` (`{"story_plan": ..., "thumbnail_image_url"?}`)

`story_plan.image_sources[]` thêm 2 trường:

```jsonc
{
  "source_id": "6b24992e24c40f59c3764666",
  "image_urls": ["https://.../a.jpeg", "https://.../b.jpeg"],   // GIỮ NGUYÊN, vẫn bắt buộc
  "article_title": "Quách Ngọc Tuyên, Hứa Minh Đạt ... bị bắt tạm giam",   // mới, tùy chọn, <= 300 ký tự
  "images": [                                                    // mới, tùy chọn
    { "url": "https://.../a.jpeg",
      "caption": "Các bị can (từ trái sang): Giả Thanh Vũ, Hiếu Hiền, ...",  // tùy chọn, 8..200 ký tự
      "credit": "Công an cung cấp" },                            // tùy chọn, <= 80 ký tự
    { "url": "https://.../b.jpeg" }                              // ảnh không có caption vẫn hợp lệ
  ]
}
```

Ràng buộc story-intelligence đảm bảo khi gửi:

1. `images[i].url == image_urls[i]` (cùng thứ tự, cùng độ dài). `thumbnail_image_id` của response
   vẫn là `<source_id>:<index>` trỏ vào `image_urls`, nên không đổi.
2. Không có URL trùng; caption trùng (cùng ảnh đăng lại) đã bị loại.
3. Caption đã được làm sạch: bỏ phần "Ảnh: ..." (đưa sang `credit`), bỏ chú thích chung chung
   ("Ảnh minh họa"). Không có `caption` nghĩa là ảnh không có mô tả dùng được.
4. Khi `images` vắng mặt, hành vi y hệt hiện tại.

## Việc vimo-ai cần làm

1. **Chấp nhận** `article_title` và `images` (hiện schema `extra=forbid` trả
   `400 VALIDATION_ERROR / UNRECOGNIZED_KEYS: 'article_title', 'images'` ở `image_sources.N`).
   Không cần đổi response.
2. **IMAGE_MAPPING / IMAGE_ACQUISITION**: ghép ảnh vào cảnh bằng `caption` + `article_title`
   (trùng tên riêng, từ khóa với `visualIntent`/narration của cảnh) trước khi dùng mô hình thị giác.
   Chỉ dùng thị giác cho ảnh không có `caption`.
3. **Hiển thị (tùy chọn)**: in `caption` cỡ chữ nhỏ dưới ảnh, kèm `credit` ("Ảnh: ...") để ghi nguồn.
4. Ghi vào tài liệu contract: các trường mới, giới hạn độ dài, và quy tắc `images` khớp `image_urls`.

## Cách kiểm tra khi vimo-ai đã sẵn sàng

Estimate không tốn provider. Với plan có `images`, `POST /api/v1/story-plans/estimate` phải trả 200
(hiện trả 400). Sau đó bật phía story-intelligence: `SI_STORY_PLAN_IMAGE_CAPTIONS=true`
và restart story-api. Tắt lại bằng `false` nếu cần quay về.

## Phía story-intelligence (đã làm)

| Thay đổi | File |
|---|---|
| DTO `ImageItem`; `ImageSource.article_title`, `.images` (kiểm tra khớp `image_urls`) | `backend/clients/dto/vimo.py` |
| Làm sạch caption, tách credit, bỏ trùng | `backend/pipeline/video/image_captions.py` |
| Gắn vào `_build_image_sources` (cờ `with_captions`) | `backend/pipeline/video/story_plan.py` |
| Cờ cấu hình `SI_STORY_PLAN_IMAGE_CAPTIONS` (mặc định tắt) | `backend/settings/config.py`, `backend/.env.example` |
| Test | `backend/tests/video/test_image_captions.py` |

Không đổi: endpoint, header (`X-API-Key`, `Idempotency-Key`), response, `render-assemble`.
Chưa làm: ghép ảnh vào fact/cảnh bên phía story-intelligence (vimo-ai quyết định theo `caption`).

## Rủi ro

- Caption báo chỉ nói ảnh là gì, không nói ảnh thuộc thời điểm nào của sự kiện.
- `rights_status` của ảnh đang là `unknown`; việc dùng ảnh và ghi nguồn không đổi theo thay đổi này.
