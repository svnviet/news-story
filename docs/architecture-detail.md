# news-story: kiến trúc chi tiết theo từng trường hợp

Bản tổng quan: [architecture.md](architecture.md). Viết ngày 31/12/2026 theo code nhánh `feat/template-creator`.

Ký hiệu:
- ✅ ví dụ đã chạy qua đúng hàm trong code, chỉ đọc dữ liệu.
- 📖 mô tả theo code, chưa chạy.
- 📄 mô tả theo docstring/README, chưa đọc hết phần xử lý.

Câu ví dụ là câu tự đặt, không lấy từ bài báo.

---

## 1. Vòng đời một bài báo

```mermaid
sequenceDiagram
  participant NC as news-collection
  participant DB as MongoDB
  participant W as story-pipeline worker
  participant K as KIE
  NC->>DB: source_items
  W->>DB: nhận job gom cụm
  W->>W: trích xuất bài (câu, tên, sự kiện)
  W->>DB: article_extractions
  W->>K: mention, assertion
  W->>DB: story_clusters, cluster_memberships
  W->>W: kiểm chứng cụm
  W->>DB: fact_sheets
```

| Bước | Code | Nếu lỗi |
|---|---|---|
| Gom cụm (kèm trích xuất) | `pipeline/clustering/worker.py` | job thử lại, tối đa 3 lần |
| Kiểm chứng | `pipeline/verification/worker.py` | như trên |
| Context / FactSheet | `pipeline/context/` | chỉ chạy khi cụm còn đủ lõi fact |
| Gửi mention sang KIE | `features/article_extraction.py::send_to_kie` | ghi log, **không** làm hỏng trích xuất |

---

## 2. Trích tên thực thể

### 2.1 Từ mơ hồ: "Anh", "Pháp", "Nga" ✅

Luật nằm trong MongoDB (`entity_context_rules`). Nhiều điều kiện hơn thắng; bằng nhau thì "other".

| Câu | Kết quả | Luật quyết định |
|---|---|---|
| "**Anh** ấy đã về nhà." | không phải nước | mặc định của "anh" là `other` |
| "Thủ tướng **Anh** đến Hà Nội." | nước Anh | `anh/a7` |
| "Đại sứ quán các nước Mỹ, **Anh** và Pháp lên tiếng." | nước Anh | `anh/a3` (liệt kê cùng tên nước) |
| "**Pháp** luật Việt Nam quy định rõ." | không phải nước | `pháp/p5` (từ sau là "luật") |
| "Đội tuyển **Pháp** thắng đậm." | nước Pháp | mặc định `country` |
| "Chị **Nga** bán rau ở chợ." | tên người | `nga/n2` |
| "Tổng thống **Nga** phát biểu." | nước Nga | mặc định `country` |

Quyết định được đếm theo (từ, từ bên trái, từ bên phải). Chỗ chưa chắc được đánh dấu để duyệt.

### 2.2 Lọc tên theo cách viết (`name_filters.keep_names`) ✅

| Đầu vào (tên trích thô) | Kết quả | Lý do |
|---|---|---|
| "Ảnh: Trần Mai." → Trần Mai (người) | giữ, `role = PHOTO_CREDIT` | người chụp ảnh, không phải nhân vật |
| "Ông Nguyễn Đức Tâm…" → thêm "Đức" (địa điểm) | bỏ "Đức" | là một phần tên người |
| "Chủ tịch UBND tỉnh ký…" → (người) | bỏ | chức danh, không có tên |
| "Herbalife Việt Nam…" → (người) | đổi thành tổ chức | chữ không dấu + tên nước = thương hiệu |

### 2.3 Tên lồng nhau (`mention_rows`) ✅

| Câu | Mention | Loại | Vai | Thuộc |
|---|---|---|---|---|
| "Trường THPT Nguyễn Trãi…" | Trường THPT Nguyễn Trãi | tổ chức | SUBJECT | |
| | Nguyễn Trãi | người | PART_OF_NAME | dòng trên |
| "Công an tỉnh Nghệ An…" | Công an tỉnh Nghệ An | tổ chức | SUBJECT | |
| | Nghệ An | địa điểm | PART_OF_NAME | dòng trên |
| "Ông Nguyễn Đức Tâm…" | Nguyễn Đức Tâm | người | SUBJECT | |
| | Đức | `NONE` | PART_OF_NAME | dòng trên |

Mention chưa chắc mang lý do: `INNER_NAME`, `CAPITALS_ONLY`, `TWO_TYPES`. Chúng vào hàng đợi duyệt của KIE.

### 2.4 Bí danh → tên chuẩn ✅

Danh sách tên đã duyệt có 172 bí danh tại thời điểm chạy. Ví dụ:

| Viết trong bài | Tên chuẩn |
|---|---|
| Trump | Donald Trump |
| Putin | Vladimir Putin |
| Sở GD&ĐT | Sở Giáo dục và Đào tạo |
| Liên Hợp Quốc | Liên hợp quốc |

### 2.5 Loại tên theo ngữ cảnh bằng KIE (`entity_rules`) 📖

story-api hỏi `POST /v1/entity-rules/batch` một lần cho cả bài. Luật xét **chữ liền trái/phải** của tên.

| Trường hợp | Kết quả |
|---|---|
| Mọi chỗ xuất hiện đều `FALSE` | bỏ tên |
| Có chỗ `TRUE` hoặc không có luật | giữ |
| Hai luật cụ thể ngang nhau, trái nhau | `UNCERTAIN`, giữ |
| KIE lỗi | dùng luật của story-api, không hỏi KIE lại trong 60 giây |

---

## 3. Gom cụm

### 3.1 Tìm cụm ứng viên 📖

| Nguồn | Tìm gì | Cửa sổ |
|---|---|---|
| Gần đây | 200 cụm cùng chuyên mục mới hoạt động | 14 ngày (7 ngày với một số chuyên mục) |
| Từ tiêu đề | cụm có chung từ quan trọng | 7 ngày; pháp luật, vụ án, chính sách 30 ngày |
| Khóa bài | cụm có chung tên hiếm hoặc câu fact | như trên |

### 3.2 Hai bài có "liên kết" không

| Lý do | Điều kiện |
|---|---|
| `SHARED_SENTENCES` | ≥ 2 câu cùng nội dung |
| `SHARED_NAMES` | ≥ 2 tên người/tổ chức chung, không tính tên phổ biến (KIE thấy > 100 lần) |
| `SAME_HEADLINE` | tiêu đề giống ≥ 0,90 và điểm đủ tự gộp |
| **Bị chặn** | có mâu thuẫn thì không liên kết, dù đạt điều kiện trên |

Chỉ xét tiêu đề, tóm tắt, 3.000 ký tự đầu; câu dài hơn 60 ký tự, tối đa 25 câu.

**Câu cùng nội dung** ✅: trùng từ (Jaccard) ≥ 0,65, hoặc câu ngắn (≥ 8 từ) nằm ≥ 80% trong câu dài.

| Câu A | Câu B | Cùng? |
|---|---|---|
| "Công an tỉnh Nghệ An **đã** khởi tố bị can Nguyễn Văn A về tội lừa đảo…" | cùng câu, bỏ chữ "đã" | có |
| câu trên | "Trường Đại học Huế công bố điểm chuẩn…" | không |

**Tên chung** ✅:

| Tên chung giữa hai bài | Liên kết? |
|---|---|
| Tô Lâm, Shavkat Mirziyoyev | có |
| chỉ Lê Hà Luân | **không** (cần 2 tên hoặc 2 câu) |

**Mâu thuẫn** ✅:

| Tiêu đề A | Tiêu đề B | Mã |
|---|---|---|
| Giá vàng tăng mạnh | Giá vàng giảm sâu | `ACTION_INCREASE_DECREASE` |
| Việt Nam thắng Thái Lan | Việt Nam thua Thái Lan | `ACTION_WIN_LOSE` |
| Giá đồng đi ngang | Cửa hàng đóng muộn | không (xét đúng dấu) |

Ngoài ra: `LOCATION_CONFLICT` (hai bên có địa điểm, không trùng nhau nào) và `SPORTS_MATCHUP_CONFLICT` (hai cặp đấu khác nhau).

### 3.3 Vào cụm hay lập cụm mới ✅

Bài được so với đại diện cụm, 3 bài mới nhất và 2 bài giống nhất. Vào cụm khi **≥ 30%** số đó liên kết.

| Liên kết / đã so | Kết quả |
|---|---|
| 1/6 | cụm mới |
| 2/6 | vào cụm |
| 1/3 | vào cụm |
| 1/1 | vào cụm |

Không có hàng đợi duyệt: không đạt thì lập cụm riêng, sau này `rematch.py` có thể gộp lại.

### 3.4 Trường hợp thực tế: cụm gộp sai cũ ✅

Cụm "Điểm chuẩn xét tuyển bổ sung… Đại học Huế" có 6 bài không liên quan (tàu mắc cạn, học phí…).

- Tạo ngày 13/9 bằng **luật cũ** (gộp theo điểm số). Nội dung cả 6 bài chỉ là "Your browser does not support the video tag." nên `content_similarity` = 1,0.
- Chạy lại bằng luật hiện tại: chỉ **1/15 cặp** liên kết (hai bài điểm chuẩn). Luật mới sẽ không gộp như vậy.
- Cụm cũ vẫn còn trong dữ liệu, không tự tách.
- Điểm nội dung vẫn dùng để xếp hạng, xét `SAME_HEADLINE` và chọn bài được góp fact, nên snapshot rác vẫn nên được coi là rỗng.

---

## 4. Kiểm chứng cụm: bài nào được góp fact ✅

Cụm càng lớn, ngưỡng càng cao:

| Số bài | Ngưỡng gộp | Ngưỡng góp fact |
|---|---|---|
| 2–5 | 0,52 | 0,52 |
| 6 | 0,55 | 0,60 |
| 10 | 0,57 | 0,62 |
| 20 | 0,62 | 0,67 |
| 40 | 0,70 | 0,72 |

Ví dụ cụm 6 bài, điểm tốt nhất của mỗi bài là a=0,90 b=0,80 c=0,75 d=0,60 e=0,50 f=0,56:
→ **e, f bị tắt fact**; d đạt đúng 0,60 nên được giữ. a, b, c, d là lõi.

- Bài bị tắt fact vẫn nằm trong cụm.
- Lõi < 3 bài → `fact_core_ok = false`: không dựng fact sheet, auto-publish bỏ qua.
- Cặp bài có liên kết được tính là đủ ngưỡng.

---

## 5. Fact

### 5.1 Trạng thái 📖

| Trạng thái | Điều kiện |
|---|---|
| `confirmed` | ≥ 2 bài nguồn |
| `single_source` | 1 bài |
| mâu thuẫn | tách riêng vào `conflicting_facts` |

Câu gộp giữ **nguyên văn** một câu nguồn, không viết lại. Địa điểm khác nhau hoặc số liệu trái nhau thì không gộp.

### 5.2 So số liệu ✅

| Câu A | Câu B | Trái nhau? |
|---|---|---|
| Doanh thu đạt 665 tỷ | Doanh thu đạt 665,6 tỷ | không (làm tròn) |
| 711 mã tăng giá | 712 mã tăng giá | có |
| …hôm 12/8 | …hôm 12/9 | không (ngày không phải số liệu) |
| **Ngày** 12/8, …khởi tố | **Ngày** 12/9, …khởi tố | không |

Ngày, khoảng ngày ("1/8-31/10") và tháng kèm năm ("tháng 8/2026") không được tính là số liệu.

### 5.3 Độ ưu tiên 📖

Điểm gốc 0,30, rồi cộng trừ:

| Yếu tố | Điểm |
|---|---|
| Mỗi nguồn thêm | +0,10 (tối đa +0,25) |
| Có thời gian rõ | +0,10 |
| Chung ≥ 2 từ với tiêu đề cụm | +0,20 |
| Có thay đổi của sự kiện | +0,15 |
| Ngôn ngữ chưa chắc ("dự kiến"…) | −0,05 |

Ví dụ: 3 nguồn, có ngày, sát tiêu đề, có thay đổi = 0,30+0,20+0,10+0,20+0,15 = **0,95 → `primary`** (≥ 0,7). ≥ 0,5 là `important`, còn lại `supporting`.

Thời gian: trước ngày đăng `PAST`, cùng ngày `CURRENT`, sau đó `FUTURE_CONFIRMED` hoặc `FUTURE_UNCERTAIN`.

---

## 6. Script Plan 📖

| Trường hợp | Xử lý |
|---|---|
| Chọn template | `template_id`, hoặc `auto` theo `use_for` |
| Quá thời lượng (short-news: 35–120 giây) | cắt fact ưu tiên thấp trước; không cắt sự kiện chính |
| Fact trùng giữa các phần | bỏ, ghi `cross_section_duplicate` |
| Suy đoán không có căn cứ | bỏ, ghi `low_value_speculation` |
| Mọi thứ bị bỏ | có `reason` trong `excluded` |

Template hiện có: `short-news`, `short-news-45s`, `long-news`, `extended-news`, `qna-news`, `legal-long`, `legal-explainer-10m`, `policy-long`, `rate-update-45s`, ba template bóng đá.

TemplateCreator: video mẫu → đo và chép lời tại máy → Claude mô tả cấu trúc → nháp YAML → **người duyệt** → story-api thấy ngay. 📄

---

## 7. Video và đăng kênh 📖

```mermaid
stateDiagram-v2
  [*] --> GENERATING: submit StoryPlan
  GENERATING --> SCRIPT_READY: vimo-ai viết xong lời
  SCRIPT_READY --> GENERATING: duyệt (tay hoặc auto_approve)
  GENERATING --> VIDEO_READY
  GENERATING --> FAILED: lỗi hoặc quá hạn
  VIDEO_READY --> UPLOADING
  UPLOADING --> PUBLISHED
  UPLOADING --> UPLOAD_FAILED
  UPLOAD_FAILED --> UPLOADING: thử lại
```

| Trường hợp | Xử lý |
|---|---|
| Gửi lại cùng StoryPlan | khóa idempotency (cụm + lần sinh + hash kế hoạch) nên không tạo dự án trùng |
| story-api khởi động lại giữa chừng | `resume_pending()` gắn lại poller |
| Render lâu hơn một đợt poll | `reconcile_generating` gắn lại; quá tuổi tối đa thì đánh lỗi |
| Video ở vimo-ai đổi sau khi đã sẵn sàng | kiểm lại checksum trước khi upload |
| Facebook | đi đường riêng `facebook_publish_service` |

### 7.1 Auto-publish chọn cụm 📖

Cụm phải đạt **tất cả**:

- trạng thái `developing`/`active`, lõi fact đạt;
- đủ số bài và số ảnh tối thiểu (cụm văn bản chính phủ được miễn ảnh);
- chưa có job video, chưa đăng trên nền tảng đó;
- chưa bị gộp vào nhóm, `video_ready` khác `false`;
- không cùng chuyện với video trong tuần qua.

Xếp theo điểm xu hướng rồi độ mới. Lọc theo chuyên mục biên tập thì văn bản chính phủ đứng trước.

---

## 8. Luồng phụ 📄

| Luồng | Làm gì |
|---|---|
| Google Trends | gắn từ khóa vào cụm và thẻ video. **Không** quyết định gộp cụm |
| Nhóm cụm | đề xuất nhóm cùng sự kiện, chỉ duyệt khi đủ nội dung cho `qna-news`; có video rồi thì đóng băng |
| Hồ sơ vụ án | dựng dossier cho cụm pháp luật gần đây, chạy cùng nhịp nhóm cụm |
| Chính sách (`policy/`) | văn bản chính phủ → `policy_briefs` (mỗi fact có trích dẫn) → liên kết cụm |
| Cụm văn bản (`pipeline/gov/`) | văn bản → cụm "Chính sách", gắn tin trích dẫn nó |
| Recap tuần | hết tuần thì tạo nháp; vimo-ai dựng video |
| Bóng đá | upload video do `news-nlp-sports` dựng sẵn |

---

## 9. Duyệt tri thức trong KIE

| Trường hợp | Kết quả |
|---|---|
| Tên mới gặp | thêm vào `entities` là `candidate` |
| Duyệt `TRUE` | `approved`, story-api dùng sau tối đa 10 phút |
| Duyệt `FALSE` | `rejected` cho đúng cặp (tên, loại) |
| Model muốn đè quyết định của người | bị từ chối |
| Pattern mới ("Ảnh:", "Trường THPT") | `candidate`; bật được khi ≥ 3 bài, ≥ 2 tên, không có đánh giá trái; có đánh giá trái sau đó thì tạm ngưng |
| Gửi lại mention của một bài | câu trả lời cũ không mất (lưu theo vị trí) |

Ví dụ cùng tên khác loại: "FPT Play" là `approved` (tổ chức) và `rejected` (người).

---

## 10. Khi một phần bị hỏng 📖

| Hỏng | Ảnh hưởng |
|---|---|
| KIE tắt | dùng từ điển MongoDB; danh sách tên phổ biến giữ bản cuối. Nếu chưa từng nạp được thì **không gộp theo tên** |
| Vòng lặp nền crash | ghi log, khởi động lại sau 60 giây |
| Tunnel MongoDB đứt | story-api không làm việc được; khi khởi động thì chờ cổng 27017 tối đa khoảng 2 phút |
| vimo-ai không trả lời khi upload | dùng bản ghi checksum đã lưu |
| Không có OBSKIT_* | không gửi telemetry, hệ thống chạy bình thường |

---

## 11. Việc còn tồn

| Việc | Mức |
|---|---|
| Coi snapshot rác là rỗng; tách lại các cụm cũ gộp sai | vừa |
| Đo gộp thiếu trên dữ liệu thật | cần gắn nhãn cặp bài |
| Kiểm mẫu nhãn tên do model gán | cần người |
| Hợp nhất hai bộ trích tên | lớn |
