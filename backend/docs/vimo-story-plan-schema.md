# StoryPlan contract v2 (tối giản) — news-story → vimo-ai

`POST /v1/video-projects`  ·  Header: `Idempotency-Key` (bắt buộc)
`POST /v1/story-plans/estimate` nhận cùng `story_plan`.

## Phân vai
| news-story (NLP) quyết định | vimo-ai (LLM/TTS) quyết định |
|---|---|
| Loại tin (`category`) | Số cảnh, thứ tự cảnh, cách chia section |
| Fact nào được chọn, **loại fact**, **độ ưu tiên**, **số lượng** | Lời đọc, giọng văn, nhịp, hook/closing |
| Độ chắc chắn của fact (`certainty`) | Bổ sung kiến thức nền khi thiếu fact |
| Ảnh có sẵn của cluster | Chọn ảnh cho cảnh, thumbnail, tiêu đề YouTube |

Template của news-story chỉ dùng để chọn loại tin, loại fact ưu tiên và số lượng fact; không gửi sang dưới dạng hướng dẫn viết.

## Request body
```jsonc
{
  "story_plan": {
    "story_plan_id": "string",
    "story_plan_version": 1,
    "language": "vi-VN",
    "category": "string",             // loại tin: thoi-su | chinh-sach | ...
    "headline": "string",             // <= 160 ký tự
    "target_duration_seconds": 60,    // >= 10
    "facts": [                        // >= 1, đã sắp theo ưu tiên giảm dần
      {
        "fact_id": "string",          // duy nhất
        "fact_type": "main_event",    // enum bên dưới
        "statement": "string",        // nội dung fact
        "certainty": "confirmed"      // confirmed | probable | uncertain
      }
    ],
    "image_sources": [                // ảnh có sẵn của cluster; có thể rỗng
      { "source_id": "string", "image_urls": ["string"] }
    ]
  }
}
```

### `statement`
Nội dung của fact: một câu tiếng Việt đứng độc lập, lấy từ bài nguồn (không viết lại), đã gộp và khử trùng.
Ví dụ: `"Đã tìm thấy 891 bộ hài cốt liệt sĩ (23/6–2/11)."`. vimo-ai viết lời đọc từ câu này.
Với `fact_type = question`, `statement` là câu hỏi chuẩn.

### `fact_type` (enum)
| Giá trị | Ý nghĩa |
|---|---|
| `main_event` | Sự kiện chính |
| `key_detail` | Chi tiết quan trọng (số liệu, đối tượng, địa điểm) |
| `explanation` | Nguyên nhân, bối cảnh, giải thích |
| `timeline` | Mốc thời gian không trùng với fact khác |
| `question` | Câu hỏi chuẩn của một khối hỏi–đáp; các fact đi liền sau nó (đến fact `question` kế tiếp) là câu trả lời |
| `conflict` | Các nguồn mâu thuẫn nhau |
| `unknown` | Điều chưa rõ / chưa xác nhận |

### Quy ước thứ tự và số lượng
- `facts[]` sắp theo ưu tiên giảm dần; thứ tự mảng là độ ưu tiên, không có field `priority`.
- Số fact đã bị giới hạn theo template trước khi gửi; vimo-ai không cần tự cắt.
- Fact đã khử trùng: timeline trùng được gộp; số liệu cùng chỉ số ở nhiều mốc chỉ còn mốc mới nhất kèm "(tính đến …)".

## Thay đổi so với v1
| | Field | Ghi chú |
|---|---|---|
| Thêm | `facts[].fact_type` | bắt buộc |
| Bỏ | `facts[].source_ids` | fact đã gộp nên không còn ý nghĩa; độ tin cậy nằm ở `certainty` |
| Đổi tên | `sources[]` → `image_sources[]` | chỉ còn `source_id`, `image_urls` |
| Bỏ | `sources[].article_url`, `sources[].title` | |
| Bỏ | `story_plan.event_type` | luôn là `story-cluster` |
| Bỏ | `story_plan.editorial_profile` | vimo-ai tự suy từ `category`, `fact_type`, thời lượng |
| Bỏ | `story_plan.narrative_template` | thay bằng `fact_type` + thứ tự mảng |
| Bỏ | `output_profile`, `voice_profile` (cấp request) | vimo-ai dùng mặc định `youtube_shorts_60s` / `vi_news_default` |

Giữ nguyên: `Idempotency-Key`, mọi endpoint khác (`render-assemble`, `approve-script`, `cancel`, `retry`, `image-search`) và toàn bộ response, gồm `thumbnail_image_id` dạng `<source_id>:<index>`.

## Việc cần vimo-ai làm
1. Chấp nhận schema trên (hiện `extra=forbid`): thêm `facts[].fact_type`; đổi `sources` thành `image_sources` (`source_id`, `image_urls`); bỏ yêu cầu `source_ids`, `article_url`, `title`, `event_type`.
2. Dùng `fact_type`, thứ tự mảng và `certainty` để quyết định cấu trúc cảnh; fact `question` cùng các fact đi liền sau nhóm thành một đoạn hỏi–đáp.
3. Tự điền `output_profile` / `voice_profile` mặc định khi thiếu.
4. Nếu đang dùng `article_url`/`title` (ví dụ ghi nguồn, thumbnail) hoặc `source_ids` (ghép ảnh theo fact), báo lại để giữ phần đó.
5. Thời gian chuyển tiếp: nhận cả v1 và v2.
