# Spec: cluster bóng đá từ báo nước ngoài + RSS tiếng Việt → video tiếng Việt

Trạng thái: **bản làm rõ, chờ duyệt trước khi viết mã pipeline.** Đã có: nhãn và trang `cluster-categories/football`, bảng alias + bộ trích thực thể + gom cluster chạy khô (`backend/football/`), ba template kịch bản (`docs/football-news-script-format.md`). Chưa có: stage pipeline, ghép RSS, giao dịch dịch vụ dịch.

Số liệu trong tài liệu đo ngày 24–27/11/2026 trên dữ liệu thật. Crawler đang nạp tồn (363 / 1.171 / 880 bài ngày 22 / 23 / 24/11), nên **số lượng mỗi ngày ổn định chưa biết**; các số dưới đây dùng để so tỷ lệ, không để dự báo sản lượng.

## 1. Những điều đã chốt

1. Cluster nằm ở nhóm biên tập `football` (nhãn "Bóng đá"), trang `/news-story/cluster-categories/football`, đứng cạnh "Chính sách" trên Dashboard. Cả hai nhóm do pipeline điền, **không gán tay**.
2. story tạo cluster và trích **fact giữ nguyên ngôn ngữ gốc**. story không dịch.
3. **Dịch và gộp fact khác ngôn ngữ do một dịch vụ khác làm** (gọi là `translator`). story nhận lại fact tiếng Việt và kiểm tra.
4. Cluster bóng đá được **ghép thêm RSS thể thao tiếng Việt** làm thông tin bổ sung (không phải gốc), giống cách cluster gov ghép RSS.
5. Gốc của cluster là bài báo nước ngoài; RSS tiếng Việt chỉ thêm góc nhìn trong nước, ảnh và fact tiếng Việt.

## 2. Thông tin nguồn

Dữ liệu do crawler bóng đá ghi (story chỉ đọc): `football_sources`, `football_items`, `football_item_snapshots`, `football_sync_runs`, `football_crawl_queue`. Tôi không tìm thấy định danh `global_football` trong mã hay Mongo; spec hiểu đó là bộ dữ liệu này. Nếu khác, cần đính chính.

| Mục | Giá trị đo được |
|---|---|
| Nguồn | 33 khai báo: 21 `active`, 8 `blocked`, 4 `no_feed` (tier 1: BBC Sport, Sky Sports, Guardian, ESPN, Marca, AS, L'Équipe, Gazzetta…; tier 2: Football365, Transfermarkt, Calciomercato, Tuttomercatoweb…) |
| Bài | 3.490 bài trong 10 ngày (19–26/11); toàn bộ `item_type = article`; khoảng 90% có toàn văn |
| Ngôn ngữ | es, it, en, fr, de, pt, nl. Tiếng Anh chỉ khoảng 16%; Tây Ban Nha và Ý chiếm nhiều nhất |
| Trường dùng được | `title`, `summary` (bị mã hóa HTML, cần giải mã), `language`, `source_id`, `tier`, `published_at`; snapshot: `text_content`, `content_html` |
| Toàn văn | trung vị 2.202 ký tự, p90 5.493 |
| Ảnh | Không có trường ảnh. Cluster bóng đá không có ảnh riêng; ảnh lấy từ RSS ghép vào hoặc vimo-ai tìm |
| Loại sự kiện (bộ trích hiện tại) | `other` 68%, `staff` 14%, `transfer` 11%, `preview` 6%, `result` 1% |
| RSS tiếng Việt | 1.316 cluster `category_id = "the-thao"` từ 20/11; chỉ 18% có tên đội trong tiêu đề |

Lý do dùng nhiều ngôn ngữ chứ không chỉ tiếng Anh: tiếng Anh chỉ là 16% bài, và các bài khác ngôn ngữ về cùng sự kiện là nguồn xác nhận chéo quý nhất.

## 3. Vì sao không đổ vào `source_items`

Pipeline hiện tại gắn chặt tiếng Việt: chuẩn hóa, từ khóa, thực thể (tỉnh, chức danh), từ dừng, bộ trích fact, template kịch bản, `language: "vi-VN"` trong StoryPlan. Đổ bài ngoại ngữ vào đó sẽ cho cluster và fact sai. Vì vậy dữ liệu bóng đá được xử lý bằng bộ NLP riêng (`backend/football/`), đi vào pipeline qua một stage riêng như stage `gov`, và chỉ nhập lại đường chung ở cuối, khi đã có fact sheet tiếng Việt.

## 4. Cluster bóng đá là gì (định nghĩa)

Lần chạy khô trước cho thấy gom tự do bằng chuỗi nối thực thể sinh ra nhóm theo **chủ đề** (cả tuần của một CLB lớn) chứ không theo **sự kiện**; nhóm chạm trần 15 bài. Spec đổi sang **cluster theo khóa tất định**: mỗi bài thuộc tối đa một cluster, và cluster có khóa nhìn thấy được.

Có hai loại cluster làm video, mỗi loại một khóa và một template kịch bản.

### 4.1 Cluster TRẬN (`match`)

- **Khóa:** cặp hai đội (đều là đội nhận diện chắc chắn trong tiêu đề) và ngày đá; các bài trong khoảng ±1 ngày của cùng cặp đội thuộc cùng một trận.
- **Gồm:** xem trước trận, tường thuật, phản ứng sau trận, chấn thương và phát biểu xoay quanh trận đó.
- **Template:** `football-match-45s` (chuỗi "Báo ngoại nói gì sau trận" khi có ≥ 3 ngôn ngữ).
- **Đo thử trên dữ liệu thật:** 173 khóa trận; 46 khóa có ≥ 2 nguồn; 27 có ≥ 2 ngôn ngữ; 11 có ≥ 3 ngôn ngữ. Ví dụ: Fiorentina–Monza 31 bài (en, es, it), PSG–Roma 28 bài (4 ngôn ngữ), Liverpool–Man Utd 26 bài (5 ngôn ngữ), Man City–Napoli 25 bài.
- **Cặp đội đá hai lần trong tuần** (giải và cúp, hai lượt): tách thành hai trận khi khoảng cách ngày > 1 hoặc khi tỷ số khác nhau.

### 4.2 Cluster CÂU CHUYỆN (`story`): chuyển nhượng, chấn thương, nhân sự

- **Khóa:** người (cầu thủ hoặc HLV, theo họ bỏ dấu) và loại sự kiện (`transfer` hoặc `staff`); các bài trong khoảng 96 giờ.
- **Gồm:** một vụ chuyển nhượng, một ca chấn thương, một vụ sa thải hoặc bổ nhiệm của một người.
- **Template:** `football-transfer-45s` hoặc `football-staff-45s`.
- **Đo thử:** 145 câu chuyện có ≥ 2 nguồn trong cửa sổ 96 giờ (61 chuyển nhượng, 84 nhân sự hoặc chấn thương). Ví dụ: Yoro (13 bài), Calhanoglu (11), Endrick (11), Raya (10).
- **Người trùng họ:** phân biệt bằng đội cùng xuất hiện; không phân biệt được thì tách cluster, không gộp.

### 4.3 Không làm cluster video ở giai đoạn này

- Tổng hợp theo đội trong ngày (143 cặp đội–ngày có ≥ 3 nguồn): giữ làm ý tưởng giai đoạn sau.
- Bài bình luận, phỏng vấn, phân tích chung, tin xã hội: không thuộc khóa trận hay câu chuyện, **để ngoài cluster**. Hai loại 4.1 và 4.2 phủ khoảng **19% số bài** (683/3.490); phần còn lại là bài không gom được. Tỷ lệ này thấp là đặc tính của dữ liệu (68% bài là tin chung), không phải lỗi.

### 4.4 Thứ tự gán bài vào cluster

1. Bài có đúng hai đội nhận diện chắc chắn trong tiêu đề → cluster TRẬN.
2. Ngược lại, bài có người trong tiêu đề và loại `transfer` hoặc `staff` → cluster CÂU CHUYỆN.
3. Còn lại → không vào cluster.

Một bài không thuộc hai cluster.

## 5. Cách tạo cluster, từng bước

Mọi bước là thuật toán thuần (không DB, không mạng) trong `backend/football/`, chạy trong stage `football` của pipeline.

**Bước 1. Nạp.** Đọc `football_items` + `football_item_snapshots` (chỉ đọc), giải mã HTML, bỏ bài không có tiêu đề hoặc ngày. Lưu bản chuẩn hóa vào `football_articles`.

**Bước 2. Trích thực thể** (phương án chi tiết ở 5.1). Đầu ra mỗi bài: `entities`, `title_entities`, `scores`, `fees`, `event_type`.

**Bước 3. Gán cluster** theo mục 4.4: tính khóa trận hoặc khóa câu chuyện.

**Bước 4. Ghép bài vào cluster đã có.** Cluster TRẬN: bài mới có cùng cặp đội trong ±1 ngày của cluster đó thì vào; tỷ số mâu thuẫn thì tạo cluster mới. Cluster CÂU CHUYỆN: bài mới có cùng người và loại trong 96 giờ thì vào. Cluster không bao giờ lớn quá 40 bài.

**Bước 5. Điều kiện làm video.** Cluster có ≥ 2 nguồn độc lập và (sau khi dịch và gộp) ≥ 2 fact xác nhận được. Chưa đủ thì ở trạng thái `waiting`: vẫn lưu nhưng không vào slot.

**Bước 6. Định danh ổn định.** `cluster_id` = `fb-m-` hoặc `fb-s-` cộng 16 ký tự sha1 của khóa (cặp đội và ngày đầu tiên; hoặc người, loại và ngày đầu tiên). Chạy lại cùng dữ liệu cho cùng id. Bài mới vào cluster không đổi id.

**Bước 7. Cập nhật khi có bài mới.** Mỗi cluster có chữ ký (danh sách bài, ngày). Chữ ký đổi thì tạo job cập nhật (như `gov_cluster_jobs`), tăng revision fact sheet, giao lại `translator` nếu fact đổi.

**Bước 8. Trích fact gốc** (6.1) và **giao dịch vụ dịch** (mục 7).

**Bước 9. Ghép RSS tiếng Việt** (5.2).

**Bước 10. Ghi.** Ghi `story_clusters` (origin `football`), `fact_sheets`, nhãn `cluster_category_map(football, assigned_by "football-cluster")`.

### 5.1 Trích thực thể (bước 2)

Thuần quy tắc, không LLM, không mô hình tải về.

1. **Chuẩn hóa:** giải mã HTML, bỏ dấu và hoa thường để so khớp (độ dài chuỗi giữ nguyên để kiểm tra chữ hoa ở bản gốc).
2. **Bảng alias (`backend/football/aliases.yaml`):** CLB, đội tuyển, giải đấu của năm giải lớn và vài giải khác; mỗi mục có khóa chuẩn, alias nhiều ngôn ngữ (Bayern Munich = Bayern München = Baviera) và biệt danh tiếng Việt (Pháo thủ, Quỷ đỏ, Man xanh, Lão bà, Kền kền trắng, Gà trống, Hùm xám, MU). Alias "yếu" (từ chung như `Como`, `Nice`, `Madrid`) chỉ nhận khi viết hoa và có nửa trọng số. Bảng do người duyệt; danh sách tự dò chỉ là hàng đợi.
3. **Người (cầu thủ, HLV):** không có hạt giống. Nhận diện bằng cụm viết hoa không trùng đội hay giải, lọc từ chung bằng kho văn bản (từ thường xuất hiện chữ thường ≥ 3 lần thì không phải tên), khóa theo họ bỏ dấu. Độ nhiễu còn cao (xem mục 9).
4. **Số:** tỷ số (chỉ nhận khi tiêu đề có ≥ 1 đội), phí chuyển nhượng nhiều ngôn ngữ (`£50m`, `50 millones`, `50 milioni`, `50 Mio.`…).
5. **Loại sự kiện:** từ điển khoảng 10 từ khóa mỗi loại mỗi ngôn ngữ; tiêu đề tính gấp 3 so với đoạn đầu. Hiện 68% bài là `other`; mục tiêu giai đoạn 1 là giảm xuống dưới 50% bằng cách mở rộng từ điển và nhận diện tường thuật từ nội dung (không chỉ tiêu đề).

### 5.2 Ghép RSS tiếng Việt (bước 9)

Cluster RSS thể thao tiếng Việt (`category_id = "the-thao"`) được ghép vào cluster bóng đá làm thông tin bổ sung. Không cần dịch: chạy cùng bộ trích thực thể trên `canonical_title` của cluster RSS.

**Điều kiện ghép:**
- chung ít nhất một đội lõi của cluster bóng đá (đội xuất hiện trong tiêu đề của ≥ 1/3 số bài);
- hoạt động nằm trong [đầu cluster − 24 giờ, cuối cluster + 48 giờ];
- cluster TRẬN hai đội: RSS khớp một trong hai đội và loại tương thích; trận lớn cần thêm một thực thể chung (đội đối thủ hoặc người) để tránh khớp tràn;
- xếp hạng theo số thực thể chung và độ gần thời gian, **tối đa 10 cluster RSS mỗi cluster bóng đá**; mỗi liên kết ghi `reason_codes`.

**Đo thử:** trong 147 nhóm bóng đá có đội lõi, 98 nhóm (67%) có ≥ 1 cluster RSS ứng viên, 74 nhóm có ≥ 3. Đội lớn khớp quá nhiều (Liverpool–Man Utd có 71 ứng viên), nên bắt buộc xếp hạng và giới hạn. Phần lớn cluster RSS chỉ có 1 bài, nên đây là bổ sung chứ không thay cho fact gốc.

**Dùng thế nào:** cluster RSS ghép vào nằm trong `member_cluster_ids` (như cluster gov), bộ chọn ảnh hiện có dùng được ảnh của chúng; fact tiếng Việt của chúng nằm ở nhánh thông tin thêm, `basis: "news"`, tối đa 10 fact. Fact gốc từ báo nước ngoài vẫn là phần chính.

## 6. Fact giữ nguyên ngôn ngữ gốc

story trích **câu gốc**, không dịch, không viết lại; bộ trích riêng cho bóng đá (không dùng bộ trích tiếng Việt).

### 6.1 Cách trích (bước 8)

1. **Tách câu** theo từng ngôn ngữ (bảo vệ số thập phân, chữ viết tắt, `¿ ¡`, câu trích dẫn trực tiếp). Bỏ boilerplate theo danh sách từng nguồn ("Suscríbete", "Leggi anche", "Read more", "Abonnez-vous").
2. **Chấm điểm câu ứng viên:** thực thể chính của cluster (+2); số đúng loại sự kiện, ví dụ tỷ số cho trận, phí cho chuyển nhượng (+2); từ khóa sự kiện (+1); đoạn đầu (+1); dài 8–45 từ; loại câu hỏi và câu quảng cáo. Chỉ khoảng 9% câu vừa có số vừa có tên riêng, nên bước chọn phải chặt.
3. **Chọn tối đa 3 câu mỗi bài, 30 fact mỗi cluster;** loại câu gần trùng trong cùng ngôn ngữ.
4. **Loại fact và mức chắc chắn:** trận (`score`, `scorer`, `result_context`); chuyển nhượng (`player`, `from_to`, `fee`, `contract`) kèm `status_hint` đa ngôn ngữ `official` / `reported` / `rumour`; phát biểu trực tiếp (`statement`, kèm người nói). `status_hint` là trường quan trọng nhất để tin đồn không bị đọc như sự thật.
5. **Cấu trúc fact:** `{fact_id, fact_type, original_sentence, original_language, source_id, url, published_at, entities[], numbers[], status_hint, score}`.
6. **`merge_hints`:** nhóm fact cùng `(event_type, thực thể, số chuẩn hóa)` xuyên ngôn ngữ; story chỉ gợi ý, `translator` quyết gộp.
7. **Đóng gói** thành fact sheet nháp `language: "multi"`, `basis: "foreign_press"`.

**Nghiệm thu:** trung vị ≥ 8 fact mỗi cluster đủ điều kiện; ≥ 90% fact trong mẫu 100 câu là câu thông tin đúng; mọi fact chuyển nhượng có `status_hint`; kiểm tra tay 20 nhóm `merge_hints`, ≥ 90% thật sự cùng nội dung.

## 7. Hợp đồng với dịch vụ `translator`

**Giao (story → translator)**, theo mẫu client composition của vimo (idempotency, poll hoặc webhook):

```
POST {translator}/v1/fact-translations
Idempotency-Key: <cluster_id>:<revision>
{ "request_id": "<cluster_id>:<revision>", "cluster_id": "fb-m-…", "revision": 3,
  "target_language": "vi", "event_type": "match|transfer|staff",
  "facts": [ { "fact_id": "f1", "original_sentence": "…", "original_language": "es",
               "source_id": "marca", "url": "…", "entities": ["team:real-madrid"],
               "numbers": ["fee:50000000:EUR"], "status_hint": "reported", "merge_hints": ["g1"] } ],
  "glossary": { "team:man-city": "Man City" } }
```

**Nhận (translator → story)**, qua poll hoặc webhook có chữ ký như vimo:

```
{ "request_id": "…", "status": "done|failed",
  "facts": [ { "fact_id": "v1", "sentence": "<tiếng Việt>", "source_fact_ids": ["f1","f4"],
               "certainty": "confirmed|single_source|uncertain" } ],
  "dropped": [ { "fact_id": "f9", "reason": "duplicate|low_quality" } ] }
```

**story kiểm tra, tất định, không dùng LLM:**
1. Mọi `source_fact_ids` là fact đã giao.
2. Mọi số trong câu gốc của các fact nguồn còn trong câu Việt (cùng giá trị, dạng tương đương như `£50m` → `50 triệu bảng`).
3. Mọi khóa thực thể của fact nguồn có mặt dưới tên cho phép (glossary).
4. `certainty = confirmed` chỉ chấp nhận khi `source_fact_ids` đến từ ≥ 2 `source_id`; fact `rumour` không thành `confirmed`.

Fact không qua bị loại và đếm vào chỉ số.

Khi qua: ghi `fact_sheets` revision mới, tiếng Việt, mỗi fact giữ `original_sentences` và ánh xạ nguồn, `basis: "foreign_press"`. Trạng thái trên cluster: `translation: {status: pending|done|failed, request_id, attempts, last_error}`. Thất bại thì retry theo cơ chế job; story không tự dịch dự phòng.

## 8. Mô hình dữ liệu

Cluster (`story_clusters`):

| Trường | Giá trị |
|---|---|
| `origin` | `"football"` |
| `cluster_id` | `fb-m-<16 ký tự>` (trận) hoặc `fb-s-<16 ký tự>` (câu chuyện) |
| `football_kind` | `"match"` hoặc `"story"` |
| `football_key` | khóa: cặp đội + ngày, hoặc người + loại + ngày |
| `category_id` | `"the-thao"` |
| `source_ids`, `source_count`, `independent_source_count`, `source_languages` | nguồn nước ngoài |
| `football_entity_keys`, `football_event_type`, `join_reasons` | thực thể, loại sự kiện, lý do gom |
| `member_cluster_ids` | cluster RSS tiếng Việt ghép vào (≤ 10) |
| `translation` | như mục 7 |

Fact sheet: bản nháp `multi` (fact gốc, `extraction_version: "football-cluster-v1"`) là đầu vào giao cho `translator`; bản tiếng Việt là revision mới sau khi nhận. Cả hai có trường `language` (`multi` hoặc `vi`); đường video chỉ đọc bản `vi`. Nhãn: `cluster_category_map(category_id="football", assigned_by="football-cluster")`.

Collection mới: `football_articles`, `football_cluster_jobs`, `football_cluster_state`. Bảng alias là file `aliases.yaml` trong mã, không phải collection.

## 9. Đo chất lượng và duyệt

Chưa có số độ chính xác thật; mọi mục tiêu dưới đây phải đo bằng chạy khô (chỉ đọc) trước khi bật.

| Chỉ số | Mục tiêu |
|---|---|
| Bài có ≥ 1 thực thể (đội hoặc người) | ≥ 80% (hiện 99%) |
| Độ chính xác nhận diện CLB và giải (mẫu 100 bài) | ≥ 95% |
| Độ chính xác nhận diện người (mẫu 100 bài) | ≥ 85% (hiện nhiễu: `actualizado`, `traumtor`, `stamford` lọt qua) |
| Bài `other` | < 50% (hiện 68%) |
| Cluster trận: bài trong cluster thật sự cùng một trận (mẫu 20) | ≥ 90% |
| Cluster câu chuyện: bài thật sự cùng một vụ (mẫu 20) | ≥ 85% |
| Cluster có ≥ 3 ngôn ngữ | báo cáo số lượng |
| Cluster RSS ghép đúng chủ đề (mẫu 20) | ≥ 85% |

**Quy trình duyệt:** chạy khô xuất bảng 20 cluster nhiều ngôn ngữ nhất và 20 cluster ngẫu nhiên; bạn gắn đúng hoặc sai từng bài; điều chỉnh bảng alias và từ điển rồi chạy lại. Chỉ khi đạt mục tiêu mới nối vào pipeline.

## 10. Đăng video

- Lịch tự động cho kênh bóng đá: mỗi slot đặt `cluster_category_id: "football"` (cơ chế có sẵn). Template chọn theo `football_kind` và loại sự kiện (cần thêm ánh xạ `template_by_event_type` vào mục lịch, chưa làm).
- **Ảnh:** cluster bóng đá không có ảnh. Bỏ điều kiện số ảnh cho `origin == "football"`; ảnh lấy từ RSS ghép vào, còn lại vimo-ai tự tìm. **Không dùng ảnh từ bài gốc nước ngoài** nếu chưa có giấy phép.
- Độc quyền nhãn: slot của kênh khác loại cluster có nhãn `football`.
- `status_hint` phải đi tới StoryPlan (ánh xạ sang `certainty` của vimo-ai); chưa làm.

## 11. Rủi ro

- **Bản quyền:** bản dịch từ báo nước ngoài là tác phẩm phái sinh. Chỉ dùng sự kiện và số liệu, viết lại lời, ghi nguồn trong `source_summary`, qua bộ kiểm tra độc đáo hiện có. Cần người có thẩm quyền xác nhận chính sách trước khi đăng công khai.
- **Tin đồn:** fact chuyển nhượng chỉ `confirmed` khi có từ 2 nguồn độc lập; nguồn còn lại là `single_source` và script dùng giọng "theo tin từ…".
- **Gộp nhầm hai trận cùng cặp đội:** khóa kèm ngày, tách theo tỷ số và khoảng cách ngày.
- **Chính sách nội dung của YouTube** với video tạo hàng loạt từ nguồn tin của người khác: có thể hạn chế kiếm tiền. Chưa kiểm chứng điều khoản hiện hành; giảm rủi ro bằng góc nhìn riêng và duyệt tay giai đoạn đầu.
- **Quan sát (svn-obskit):** worker `football` báo qua `obs.worker` và job như worker gov; chỉ số: bài nạp, cluster tạo/cập nhật/`waiting`, fact bị loại do sai số, RSS ghép được.

## 12. Quyết định còn mở

1. **Dịch vụ `translator` là ai.** Cần dịch và gộp ngữ nghĩa (thường là mô hình ngôn ngữ lớn). Có `news-collection` (đã có collection `source_rewrites`), `vimo-ai`, `yb-integration`; chưa kiểm chứng dịch vụ nào có sẵn năng lực dịch. Hợp đồng ở mục 7 không phụ thuộc lựa chọn này.
2. **Phạm vi ngôn ngữ:** chỉ `en` hay cả 7 (đề xuất cả 7).
3. **Phạm vi giải:** mọi giải hay top 5 châu Âu, Champions League, đội tuyển (đề xuất).
4. **Kênh đăng** và duyệt tay giai đoạn đầu (đề xuất duyệt tay 2 tuần).
5. **Tốc độ ổn định của crawler** sau khi nạp xong tồn: quyết định sản lượng video mỗi ngày.
6. **Embedding đa ngôn ngữ:** chỉ cân nhắc nếu khóa đội và người không đủ phủ; thêm phụ thuộc nặng, quyết định sau số đo giai đoạn 1.

## 13. Lộ trình

1. **Giai đoạn 1 (chạy khô):** chuyển bộ gom từ chuỗi nối sang khóa trận và khóa câu chuyện (mục 4), cải thiện loại sự kiện (< 50% `other`) và lọc người; xuất bảng 40 cluster để duyệt; đo bảng ở mục 9. Chưa ghi Mongo.
2. **Giai đoạn 2:** trích fact gốc, đóng gói, bộ kiểm tra kết quả `translator`, chạy với 10 cluster cùng `translator` thử nghiệm.
3. **Giai đoạn 3:** ghép RSS, stage `football` bền trong pipeline, cờ `FOOTBALL_CLUSTERS_ENABLED` (mặc định tắt).
4. **Giai đoạn 4:** lịch đăng cho kênh bóng đá, bật có duyệt tay.
