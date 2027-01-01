# Kiến trúc: NLP cung cấp story pack và template theo loại tin, LLM kể chuyện

Cập nhật: 2026-12-29. Trạng thái: **mới làm được một phần**. Đường LLM và story pack chưa có.

## 1. Quyết định của chủ dự án

- NLP (news-story) mở rộng từ fact pack sang **story pack**: facts, nguồn, ảnh, NER và cấu trúc gợi ý (ví dụ timeline).
- LLM phía sau được mở rộng câu chuyện và tự cải thiện. Phân bổ fact không được quá gắt.
- **Mỗi template dùng cho một loại tin**, và thêm loại tin mới phải dễ.
- news-story **không kiểm tra lại plan/script** (không chặn scene thiếu nguồn).
- Độ dài video do service khác quyết định.
- Phạm vi: tất cả luồng (tin nóng, pháp luật, bóng đá, recap).

Vấn đề đang cân: LLM quyết hết thì không ổn định, còn NLP quyết cấu trúc thì quá cứng. Hướng ở mục 3 là đề xuất, **chưa được duyệt**.

## 2. Hiện trạng trong code

Kịch bản vẫn do `ScriptPlanner.build()` quyết định. Chưa có lời gọi LLM nào trong `backend/pipeline`. vimo-ai viết lời đọc theo plan.

### Template theo loại tin

Mỗi file trong `backend/pipeline/scripting/templates/` có thể khai báo `use_for`:

```yaml
use_for:
  categories: [phap-luat]   # bỏ trống = mọi lĩnh vực
  min_facts: 30
  max_facts: 500            # tuỳ chọn
```

Khi `template_id` là `auto`, `content_choice.py` chọn template khớp. Template có nêu lĩnh vực được ưu tiên hơn template dùng chung. Thêm loại tin mới = thêm một file YAML.

| Template | `auto` chọn khi | Thời lượng |
|---|---|---|
| `short-news-45s` | dưới 30 fact | 40–50s |
| `legal-long` | từ 30 fact, `phap-luat` | 180–1800s |
| `policy-long` | từ 30 fact, `chinh-sach` | 180–1800s |
| `long-news` | từ 30 fact, còn lại | 180–300s |
| `short-news`, `extended-news`, `qna-news`, `rate-update-45s`, `football-*` (3) | chỉ khi gọi đích danh | |

`categories/*.yaml` là overlay theo lĩnh vực, chỉ ghi đè `key_details` và `explanation`.

### Đã đổi khác

- `ScriptScene.fact_ids` được phép rỗng; `VideoProjectOutput` nhận thêm `overview` (`clients/dto/vimo.py`).
- `content_choice.yaml`: câu dẫn ngược không được mở đầu, và fact "phải nói" được đưa lên trước ở video ngắn.

Các thay đổi trên chưa commit. Chỉ có hiệu lực đầy đủ sau khi restart API.

### Chỗ còn hở

- Không schedule nào dùng `auto`; slot đang ghim template, có slot không đúng loại tin (ví dụ `suc-khoe` dùng `legal-long`).
- API schedule chưa nhận `auto`.
- `chinh-sach` là chuyên mục biên tập của cluster, còn `auto` đọc lĩnh vực trong fact sheet, nên `policy-long` có lẽ không bao giờ được chọn.
- Thể thao, kinh doanh, công nghệ... chưa có template riêng.
- Ngưỡng và danh sách câu đang nằm trong YAML; CLAUDE.md yêu cầu dữ liệu ngôn ngữ nằm trong DB.

## 3. Hướng đề xuất (chưa duyệt)

| Lớp | Ai quyết | Nội dung |
|---|---|---|
| Loại tin | template (`use_for`) | khung gợi ý cho từng loại tin |
| Nguyên liệu | NLP | story pack, điểm và vai trò đề xuất cho từng fact |
| Cách kể | LLM | thứ tự scene, cách mở, nhấn mạnh, mở rộng trong khung |

Template trở thành **gợi ý cho LLM** thay vì khuôn cắt fact. Fact không được phân bổ nằm trong `pool` và LLM vẫn dùng được.

"Tự cải thiện": ghi lại plan và kết quả duyệt/đăng, con người đưa bài học vào template hoặc dữ liệu. LLM không tự sửa luật.

### Story pack

```json
{
  "cluster_id": "...",
  "pack_version": 1,
  "template_hint": "legal-long",
  "facts": [{"fact_id": "f_01", "text": "...", "role_hints": [{"role": "main_event", "score": 0.9}], "certainty": "confirmed", "source_ids": ["..."]}],
  "sources": [{"source_id": "...", "name": "...", "url": "...", "published_at": "..."}],
  "images": [{"image_id": "...", "url": "...", "caption": "...", "fact_ids": ["..."]}],
  "entities": [{"name": "...", "type": "PER|ORG|LOC", "fact_ids": ["..."]}],
  "structure_hints": {"timeline": [{"fact_id": "...", "at": "..."}], "conflicts": [{"a_fact_id": "...", "b_fact_id": "..."}]},
  "category_id": "..."
}
```

### Plan LLM trả về

```json
{
  "pack_version": 1,
  "scenes": [{"scene_id": "scene_01", "order": 1, "narration": "...", "headline": "...", "subtitle": "...", "fact_ids": ["f_01"], "image_ids": ["..."]}]
}
```

`fact_ids` để truy nguồn và ghép ảnh. news-story không dùng nó để chặn plan.

**Rủi ro đã chấp nhận:** đoạn không có nguồn có thể được đăng tự động.

### Đã chốt: lớp LLM là vimo-ai (video orchestration)

news-story không tự gọi LLM để viết kịch bản. "Plan LLM trả về" ở trên là plan do vimo-ai tạo.

| | news-story | vimo-ai |
|---|---|---|
| Đầu ra/đầu vào | gửi story pack và `template_hint` | nhận pack, chọn cách kể, viết và dựng |
| Template | `use_for` (loại tin), vai trò fact cần có | chỉ dẫn từng phần, hook, độ dài, phong cách hình ảnh |
| `TemplateCreator` | tạm nằm ở repo này | đích chuyển sang khi vimo-ai đọc được template |

Chưa chuyển `TemplateCreator` và phần "cách kể" khi vimo-ai chưa nhận được, vì `ScriptPlanner` vẫn đang dùng template.

Cần vimo-ai trả lời:

1. Nhận story pack qua trường mới hay mở rộng `StoryPlan.narrative_template`?
2. Template "cách kể" do vimo-ai lưu ở đâu, và `TemplateCreator` thêm vào bằng API nào?
3. vimo-ai có dùng được phong cách hình ảnh và loại phần mới không?

## 4. Tổ chức lại `script_planner.py` (theo mẫu `pipeline/entity/`)

```
scripting/
  allocation/
    candidates.py     # ứng viên: fact + vai trò đề xuất + điểm
    providers.py      # mỗi nguồn đề xuất độc lập (certainty, loại fact, thời gian, xung đột)
    resolver.py       # gom đề xuất; fact yếu vào pool
    rules.py          # ngưỡng và từ khoá đọc từ dữ liệu
  pack/story_pack.py
  observer.py         # số fact mỗi vai trò, tỉ lệ vào pool
  planner.py          # ScriptPlanner; giữ chữ ký generate()
```

`build()` là đường chính sinh nội dung, nên không xoá khi đường mới chưa được đo.

## 5. Thứ tự triển khai

1. Sửa chỗ hở của `auto` (API nhận `auto`, đọc chuyên mục biên tập), rồi đổi slot sau khi chủ dự án xem danh sách.
2. Tách `script_planner.py` theo mục 4, output phải giống hệt trước và sau.
3. Build story pack song song với `build()`, so sánh trên cùng các cụm tin thật.
4. vimo-ai nhận story pack; news-story gửi theo đường mới sau một cờ cấu hình.
5. Chuyển auto-publish sang đường mới, giữ đường cũ làm fallback, rồi mới bỏ code cũ.

Ghi dữ liệu production cần dry run và sao lưu trước. Restart API cần được đồng ý.

## 6. Câu hỏi còn mở

- Ba câu hỏi cho vimo-ai ở mục 3.
- Loại tin nào cần template riêng trước?
