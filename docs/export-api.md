# Prompt: tích hợp API dữ liệu tin tức (cluster + fact)

Bạn cần lấy dữ liệu tin tức đã gom nhóm (cluster) và trích xuất sự kiện (fact) từ hệ thống news-story
để cải thiện service của mình. Viết client theo đúng đặc tả sau.

## Kết nối
- Base URL: `https://story.vimob.sbs/story-api`
- Header bắt buộc: `X-Story-Api-Token: <READ_TOKEN>` (token chỉ đọc, chỉ dùng được với GET).
- Đọc token từ biến môi trường `STORY_API_TOKEN`; không ghi cứng vào code, không commit, không gọi từ trình duyệt.
- Đặt User-Agent riêng cho client, timeout 90 giây.

## API chính: export cluster kèm fact
`GET /story-intelligence/export/clusters`

| Tham số | Ý nghĩa |
|---|---|
| `category_id` | `thoi-su`, `phap-luat`, `kinh-doanh`, `the-gioi`, `giao-duc`, `suc-khoe`, `cong-nghe`, `giai-tri`, `the-thao`, `tam-su`, `y-kien` |
| `cluster_category_id` | Mục biên tập, ví dụ `chinh-sach` |
| `entity` | Tên người, tổ chức hoặc địa điểm, khớp đúng cả tên (không phân biệt hoa thường) |
| `fact_status` | `confirmed` (đã xác nhận) hoặc `single_source` (một nguồn). Bỏ trống: cả hai |
| `q` | Chuỗi con trong tiêu đề |
| `updated_since` | Thời điểm ISO 8601. Mặc định: 7 ngày gần nhất |
| `after` | Con trỏ `next_after` của lần gọi trước; khi có `after` thì `updated_since` bị bỏ qua |
| `min_facts` | Số fact tối thiểu, mặc định 1 |
| `limit` | Mặc định 50, tối đa 100 |

Trả về:

```json
{
  "items": [{
    "cluster_id": "...", "title": "...", "category_id": "phap-luat", "status": "developing",
    "keywords": ["..."], "entities": {"people": [], "organizations": [], "locations": []},
    "article_count": 1, "source_count": 1,
    "first_published_at": "2026-12-27T09:00:00Z", "last_activity_at": "2026-12-27T09:18:06Z",
    "fact_sheet_revision": 1, "updated_at": "2026-12-27T09:20:00Z",
    "facts": [{"fact_id": "fact_001", "fact_key": "fact:...", "text": "...", "status": "single_source",
               "event_time": null, "priority": "important", "independent_source_count": 1,
               "entities": [{"type": "ORGANIZATION", "name": "..."}]}],
    "timeline": [], "conflicting_facts": [], "unknowns": []
  }],
  "count": 1, "next_after": "2026-12-27T09:20:00|<id>", "has_more": true
}
```

## Cách đồng bộ
1. Lần đầu: gọi với `updated_since` là mốc muốn bắt đầu.
2. Khi `has_more` = true: gọi tiếp với `after=next_after`. Một trang có thể ít hơn `limit`, thậm chí rỗng,
   mà vẫn còn dữ liệu (do bộ lọc), nên chỉ dừng khi `has_more` = false.
3. Lưu `next_after`. Lần sau gọi với `after` đó để chỉ nhận phần mới hoặc được dựng lại.
4. Upsert theo `cluster_id`: cùng cluster có thể trả lại với `fact_sheet_revision` cao hơn, hãy thay toàn bộ fact.
5. Gọi định kỳ 5–15 phút một lần, gọi tuần tự, không gọi song song.

## API phụ (GET)
- `/story-intelligence/curation/clusters`: danh mục rút gọn (`category_id`, `q`, `since_days`, `min_facts`, `sort`, `limit`, `after`).
- `/story-intelligence/curation/clusters/{cluster_id}/facts`: fact của một cluster.
- `/story-intelligence/cluster-categories`: danh sách mục biên tập.

## Lỗi
- 400: tham số sai. 401: thiếu hoặc sai token. 5xx hoặc timeout: thử lại với giãn cách tăng dần.

## Lưu ý về dữ liệu
- Fact được trích tự động từ báo. `single_source` chưa được nguồn thứ hai xác nhận: không trình bày như sự thật đã kiểm chứng.
- Kiểm tra `conflicting_facts` trước khi dùng số liệu.
- Fact chưa được phân loại theo kiểu sự kiện.
