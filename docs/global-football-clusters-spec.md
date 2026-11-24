# Spec: cluster bóng đá toàn cầu (nguồn nước ngoài) → video tiếng Việt

Trạng thái: **bản nháp để duyệt**. Chưa có mã cho phần pipeline. Đã có sẵn: trang `cluster-categories/football` (nhãn "Bóng đá") và package `football` trong danh sách.

## 1. Mục tiêu

- Từ báo bóng đá nước ngoài do crawler thu thập (`football_*` trong Mongo), story tạo cluster tin và fact giữ ngôn ngữ gốc; một dịch vụ khác dịch và gộp thành fact sheet **tiếng Việt**, rồi đi qua đường sinh video hiện có (script planner → StoryPlan `vi-VN` → vimo-ai → YouTube).
- Mọi cluster nằm ở trang `/news-story/cluster-categories/football`, phân biệt bằng package `football` (`cluster_category_map.assigned_by = "football-cluster"`).
- Nguyên tắc như gov: **chạy trong StoryPipelineWorker như một stage riêng, không sửa pipeline tiếng Việt hiện có**, bền (job, lease, retry), idempotent.

Không làm trong story: dịch (thuộc dịch vụ khác), dịch toàn văn bài, tự động đăng không kiểm duyệt ở giai đoạn đầu, bình luận/dự đoán kết quả, ảnh lấy từ bài gốc.

## 2. Dữ liệu hiện có (đo ngày 24/11/2026)

Tôi **không tìm thấy định danh `global_football`** trong mã hay Mongo. Spec hiểu đó là bộ dữ liệu của crawler bóng đá: các collection `football_sources`, `football_items`, `football_item_snapshots`, `football_sync_runs`, `football_crawl_queue` (cùng cấu trúc với `gov_*`). Nếu `global_football` là thứ khác, cần đính chính trước khi làm.

| Chỉ số | Giá trị |
|---|---|
| Nguồn | 33 khai báo: 21 `active`, 8 `blocked`, 4 `no_feed` (tier 1: BBC Sport, Sky Sports, Guardian, ESPN, Marca, AS, L'Équipe, Gazzetta…; tier 2: Football365, Transfermarkt, Calciomercato…) |
| Bài | 1.952, tất cả `item_type = article`, 1.785 có toàn văn |
| **Ngôn ngữ** | **es 621, it 525, en 312, fr 280, de 78, pt 74, nl 62**: chỉ ~16% là tiếng Anh |
| Độ dài toàn văn | trung vị 2.202 ký tự, p90 5.493 |
| Ảnh | Không có trường ảnh; HTML thân bài chỉ có vài thẻ `<img>` |
| Khối lượng | Đang nạp tồn: 17–21/11 là 6–59 bài/ngày, 22/11 là 362, 23/11 là 1.167. **Tốc độ ổn định chưa biết** |
| Chất lượng | `summary` bị mã hóa HTML (`&amp;nbsp;`, `&quot;`), cần giải mã |

Hệ quả thiết kế: yêu cầu "gốc tiếng Anh" không đủ. Nếu chỉ dùng tiếng Anh thì mất ~84% dữ liệu, và các bài trùng sự kiện bằng tiếng Tây Ban Nha, Ý, Pháp là nguồn xác nhận chéo quý nhất. Spec thiết kế đa ngôn ngữ; phạm vi (chỉ `en` hay tất cả) là một quyết định mở (mục 11).

## 3. Vì sao không đổ thẳng vào `source_items`

Pipeline hiện tại gắn chặt tiếng Việt: `VietnameseNormalizer`, `VietnameseKeywordExtractor`, `EntityExtractor` (tên tỉnh, chức danh Việt), `VN_STOPWORDS`, `local_fact_extractor`, template script, `language: "vi-VN"` cứng trong `story_plan.py`. Đưa bài ngoại ngữ vào đó sẽ cho cluster và fact sai. Vì vậy:

- Giữ dữ liệu bóng đá ở collection riêng, xử lý bằng bộ NLP riêng (bất khả tri ngôn ngữ).
- **Dịch ở cuối và ở dịch vụ khác**, trên các fact đã chọn của từng cluster; fact sheet tiếng Việt nhận về mới vào đường sinh video chung.

## 4. Phân chia trách nhiệm: story gom cluster, dịch vụ khác dịch và gộp

**story (repo này):** nạp bài, nhận diện thực thể, gom cluster đa ngôn ngữ, trích fact **giữ nguyên ngôn ngữ gốc**, đóng gói và giao đi, nhận lại fact sheet tiếng Việt, kiểm tra, rồi sinh video. story **không dịch và không gộp ngữ nghĩa** các fact khác ngôn ngữ.

**Dịch vụ dịch và gộp (dịch vụ khác, gọi là `translator` trong spec):** nhận fact gốc nhiều ngôn ngữ của một cluster, dịch sang tiếng Việt, gộp các fact cùng nội dung (một tỷ số được ba báo nêu bằng ba ngôn ngữ thành một fact), trả về fact sheet tiếng Việt.

```
football_items + snapshots (crawler, chỉ đọc)
   │ A. nạp → football_articles
   ▼
 B. thực thể + số + loại sự kiện (không phụ thuộc ngôn ngữ)
   ▼
 C. gom cluster theo sự kiện (mục 5)
   ▼
 D. trích fact giữ ngôn ngữ gốc   ── fact sheet "multi" (mỗi fact có original_sentence + language)
   ▼
 E. GIAO: story → translator        (hợp đồng ở mục 7)
   ▼                                  dịch + gộp fact cùng nội dung
 F. NHẬN: translator → story        fact sheet tiếng Việt + ánh xạ fact gốc → fact Việt
   ▼  story kiểm tra số/tên (mục 7), ghi fact_sheets (revision mới, tiếng Việt)
 G. Đường chung: slot (cluster_category_id = football) → script → vimo-ai → YouTube
```

Cluster **chưa vào slot** cho đến khi bước F xong (`translation.status = "done"`).

Vị trí trong mã (theo `pipeline/gov/` làm mẫu):

| Thành phần | Nơi đặt |
|---|---|
| Thuật toán thuần (không DB, không mạng) | `backend/football/` (`entities.py`, `clustering.py`, `facts.py`) |
| Service điều phối + `Protocol` store | `backend/football/clusters.py` |
| Adapter Mongo | `backend/services/football_cluster_adapter.py` |
| Worker bền (`MongoJobWorker`) | `backend/pipeline/football/worker.py`, stage `football` trong `StoryPipelineWorker` |
| Client gọi `translator` (mọi URL, khóa, hình dạng phản hồi) | `backend/clients/translator_client.py` |
| Nhận kết quả (nếu dùng webhook) | `POST /story-intelligence/webhooks/translator`, cùng cơ chế chữ ký như webhook vimo |
## 5. NLP đa ngôn ngữ cho gom cluster

**Hiện trạng thật của story:** gom cluster dùng TF-IDF (từ và ký tự), cộng điểm thực thể, từ khóa, chuyên mục, thời gian (`similarity_calculator.py`, scikit-learn). **Không có mô hình embedding** nào được cài. Hệ quả: hai tiêu đề cùng sự kiện nhưng khác ngôn ngữ ("Mbappé signs for…" và "Mbappé ficha por…") chỉ giống nhau ở tên riêng, nên điểm TF-IDF rất thấp. Vì vậy không thể dùng nguyên bộ gom hiện tại cho nhiều ngôn ngữ.

Cả 7 ngôn ngữ trong dữ liệu (es, it, en, fr, de, pt, nl) đều dùng chữ Latin, nên tên riêng, số và ngày khớp được sau khi bỏ dấu. Đây là cơ sở để gom mà **không cần mô hình dịch hay embedding**.

**Gom hai tầng**

1. **Tầng trong cùng ngôn ngữ:** TF-IDF tiêu đề (từ và ký tự) với danh sách từ dừng theo từng ngôn ngữ, ngưỡng như pipeline hiện tại. Phần này đã giải được các bài cùng ngôn ngữ về cùng sự kiện.
2. **Tầng liên ngôn ngữ:** hai cluster (hoặc bài) khác ngôn ngữ được nối khi **khớp chữ ký sự kiện**, gồm các tín hiệu không phụ thuộc ngôn ngữ:

| Tín hiệu | Cách lấy |
|---|---|
| Khóa thực thể | Bảng alias CLB, giải, cầu thủ, HLV đa ngôn ngữ → khóa chuẩn (`team:real-madrid`). Bayern Munich = Bayern München = Baviera cùng một khóa |
| Số | Tỷ số `\d+[-–:]\d+`, phí chuyển nhượng (`£50m`, `50 millones`), tuổi, số năm hợp đồng, chuẩn hóa về một dạng |
| Ngày | Ngày trong câu và ngày đăng, cửa sổ 48 giờ |
| Loại sự kiện | Từ điển nhỏ nhiều ngôn ngữ: chuyển nhượng (`transfer`, `fichaje`, `calciomercato`, `transfert`, `Wechsel`), kết quả, chấn thương, sa thải, kỷ luật |
| Chuyên mục | Bóng đá, giải đấu |

Nối khi có ≥ 2 khóa thực thể chung, cùng loại sự kiện, ngày trong cửa sổ, và **không có mâu thuẫn số** (hai tỷ số khác nhau thì không gộp). Mọi cạnh ghi `reason_codes` để kiểm tra như `gov_join_reasons`.

**Giới hạn cần nói thẳng**
- Độ phủ phụ thuộc bảng alias. Cầu thủ hoặc đội ít tiếng không có alias sẽ không nối liên ngôn ngữ được; chúng vẫn thành cluster đơn ngôn ngữ.
- Tin không có số hay tên rõ (bình luận, phân tích chiến thuật) khó gom liên ngôn ngữ chính xác.
- Chưa đo được độ chính xác; mục 12 yêu cầu chạy khô và duyệt mẫu 20 cluster trước khi tin con số nào.

**Tùy chọn nâng cấp, chỉ làm sau khi có số đo:** thêm embedding đa ngôn ngữ (họ `paraphrase-multilingual-MiniLM` hoặc LaBSE) để nối tiêu đề cùng nghĩa khác ngôn ngữ. Cái giá: thêm phụ thuộc nặng (PyTorch hoặc ONNX, hàng trăm MB), suy luận CPU cho khoảng vài nghìn tiêu đề mỗi ngày, và một mô hình cần tải về. Chỉ bật nếu độ phủ của gom bằng chữ ký sự kiện không đạt.

**Điều kiện đủ để làm video:** ≥ 2 nguồn độc lập và ≥ 2 fact xác nhận được (sau khi `translator` gộp). Cluster 1 nguồn tạo ra nhưng ở `waiting`. `cluster_id` = `fb-` + sha1 của khóa sự kiện ổn định (loại sự kiện + thực thể chính + ngày), để chạy lại không sinh trùng.
## 6. Fact giữ nguyên ngôn ngữ gốc (bước D)

story trích **câu gốc**, không dịch, không viết lại. Bộ trích riêng cho bóng đá, không dùng `local_fact_extractor` tiếng Việt:

- Chọn câu chứa thực thể chính cùng số, tỷ số, phí, hợp đồng hoặc ngày; bỏ câu quảng cáo, bình luận chung.
- Mỗi fact mang: `original_sentence`, `original_language`, `source_id`, `url`, `published_at`, `entities` (khóa), `numbers` (đã chuẩn hóa), `event_type`.
- story **gợi ý** nhóm fact có thể trùng nhau (`merge_hints`: cùng tỷ số, cùng phí, cùng ngày và cùng thực thể) nhưng **không quyết định gộp**. Việc gộp thuộc `translator`, vì gộp đúng cần hiểu nghĩa sau dịch.
- Mỗi fact có `status` ban đầu `single_source`; số nguồn độc lập tính theo `source_id` khác nhau trong `merge_hints`. Trạng thái `confirmed` chỉ được cấp sau khi `translator` trả về và story kiểm tra.
## 7. Hợp đồng giao nhận với `translator`

**Giao (story → translator)**, theo mẫu client composition của vimo (idempotency, poll hoặc webhook):

```
POST {translator}/v1/fact-translations
Idempotency-Key: <cluster_id>:<revision>
{
  "request_id": "<cluster_id>:<revision>",
  "cluster_id": "fb-…", "revision": 3,
  "target_language": "vi",
  "event_type": "transfer",
  "facts": [ { "fact_id": "f1", "original_sentence": "…", "original_language": "es",
               "source_id": "marca", "url": "…", "entities": ["team:real-madrid"],
               "numbers": ["fee:50000000:EUR"], "merge_hints": ["g1"] }, … ],
  "glossary": { "team:man-city": "Man City", … }
}
```

**Nhận (translator → story)**, qua poll `GET …/{request_id}` hoặc webhook có chữ ký:

```
{ "request_id": "…", "status": "done|failed",
  "facts": [ { "fact_id": "v1", "sentence": "<tiếng Việt>",
               "source_fact_ids": ["f1","f4","f7"],   // các fact gốc đã gộp vào
               "certainty": "confirmed|single_source|uncertain" } ],
  "dropped": [ { "fact_id": "f9", "reason": "duplicate|low_quality" } ] }
```

**story kiểm tra trước khi nhận, tất định, không tin tưởng đầu vào** (khoảng 30 dòng, không cần LLM):
1. Mọi `source_fact_ids` phải là fact đã giao.
2. Mọi số trong câu gốc của các fact nguồn phải xuất hiện (cùng giá trị, dạng tương đương như `£50m` → `50 triệu bảng`) trong câu Việt.
3. Mọi khóa thực thể của các fact nguồn phải có mặt dưới dạng tên cho phép (glossary).
4. `certainty = confirmed` chỉ chấp nhận nếu `source_fact_ids` đến từ ≥ 2 `source_id` khác nhau.
Fact không qua kiểm tra bị loại và đếm vào chỉ số; cluster còn < 2 fact xác nhận thì `waiting`.

Khi qua: ghi `fact_sheets` revision mới, **tiếng Việt**, mỗi fact giữ `original_sentences` (danh sách) và ánh xạ nguồn, `basis: "foreign_press"`. Phần còn lại của đường video (script planner, StoryPlan `vi-VN`, vimo) dùng nguyên không sửa.

Trạng thái trên cluster: `translation: { status: pending|done|failed, request_id, attempts, last_error }`. Thất bại thì retry theo cơ chế job; không tự dịch dự phòng trong story.
## 8. Mô hình dữ liệu

Cluster (`story_clusters`):

| Trường | Giá trị |
|---|---|
| `origin` | `"football"` |
| `cluster_id` | `fb-<16 ký tự>` |
| `category_id` | `"the-thao"` (chuyên mục tự động; nhãn biên tập là `football`) |
| `source_ids`, `source_count`, `independent_source_count` | các nguồn nước ngoài |
| `source_languages` | ví dụ `["en","es","it"]` |
| `football_entity_keys`, `football_event_type`, `join_reasons` | khóa thực thể, loại sự kiện, lý do nối |
| `translation` | như mục 7 |

Fact sheet: bản nháp `multi` (fact gốc nhiều ngôn ngữ, `extraction_version: "football-cluster-v1"`) là input giao cho `translator`; bản tiếng Việt là revision mới sau khi nhận. Cả hai giữ trong `fact_sheets` với trường `language` (`multi` hoặc `vi`); đường video chỉ đọc bản `vi`.

Nhãn: `cluster_category_map(category_id="football", assigned_by="football-cluster")`.

Collection mới: `football_articles`, `football_entities` (alias), `football_cluster_jobs`, `football_cluster_state`.
## 9. Đăng video

- Thêm một lịch tự động cho kênh bóng đá, mỗi slot đặt `cluster_category_id: "football"` (cơ chế đã có sẵn trong `selector.py` và `routes_auto_publish.py`).
- **Ảnh:** cluster bóng đá không có ảnh. Giống cluster gov, bỏ điều kiện số ảnh cho `origin == "football"` và để vimo-ai tự tìm ảnh. **Không dùng lại ảnh từ bài gốc** nếu chưa có giấy phép.
- Độc quyền nhãn: slot của kênh khác loại cluster có nhãn `football` để không bị lấy mất (như đề xuất với `chinh-sach`).
- Template script đang soạn cho tin tiếng Việt; thêm template ngắn cho bóng đá (tỷ số, bối cảnh, điểm đáng chú ý) và nhãn nguồn.

## 10. Rủi ro, pháp lý, quan sát

- **Bản quyền và độc đáo nội dung:** bản dịch từ báo nước ngoài là tác phẩm phái sinh. Script phải viết lại, chỉ dùng sự kiện và số liệu, không dịch nguyên câu dài, giữ ghi nguồn trong `source_summary`, và đi qua bộ kiểm tra độc đáo hiện có (`originality_validator`). Cần người có thẩm quyền xác nhận chính sách này trước khi đăng công khai.
- **Sai thông tin chuyển nhượng:** tin đồn bị trình bày như sự thật. Fact chuyển nhượng chỉ `confirmed` khi có từ 2 nguồn tier 1 độc lập, nguồn còn lại là `single_source` và script dùng giọng "theo tin từ…".
- **Cluster gộp nhầm hai trận cùng đội:** khóa sự kiện kèm ngày, giới hạn cửa sổ 48 giờ.
- **Quan sát (svn-obskit):** worker `football` báo qua `obs.worker` và job như worker gov; số liệu chính: bài nạp, cluster tạo/cập nhật/`waiting`, câu dịch, câu bị loại do sai số.

## 11. Quyết định mở (cần chủ sản phẩm chọn)

1. **Dịch vụ `translator` là ai.** Cần một dịch vụ có khả năng dịch và gộp ngữ nghĩa (thường là mô hình ngôn ngữ lớn). Hệ sinh thái có `news-collection` (đã có collection `source_rewrites` và quy trình viết lại bài), `vimo-ai`, `yb-integration`; tôi chưa kiểm chứng dịch vụ nào đã có sẵn năng lực dịch. Hợp đồng ở mục 7 không phụ thuộc dịch vụ chọn.
2. **Phạm vi ngôn ngữ.** Chỉ `en` (312 bài, ít xác nhận chéo) hay cả 7 (đề xuất, vì tầng liên ngôn ngữ là chỗ có giá trị).
3. **Embedding đa ngôn ngữ.** Có chấp nhận thêm phụ thuộc nặng khi gom bằng chữ ký sự kiện không đủ phủ hay không (quyết định sau khi có số đo giai đoạn 1).
4. **Phạm vi giải.** Mọi giải hay top 5 châu Âu, Champions League và đội tuyển (đề xuất).
5. **Kênh đăng** và duyệt tay giai đoạn đầu (đề xuất: duyệt tay 2 tuần đầu).
6. **Tốc độ ổn định của crawler** sau khi nạp xong tồn.
## 12. Nghiệm thu

- Đơn vị: gazetteer nhận đúng alias đa ngôn ngữ (Bayern Munich = Baviera = Bayern München); gom cluster cùng sự kiện từ bài `en` + `es` + `it`, tách hai trận khác nhau của cùng một đội; xác nhận chéo theo tỷ số và phí; bộ kiểm tra nhận kết quả từ `translator` bắt được sai số, sai tên và gộp sai nguồn.
- Dữ liệu thật (chạy khô, chỉ đọc): số cluster tạo ra trên 1.952 bài; tỷ lệ cluster có ≥ 2 nguồn; độ phủ thực thể (tỷ lệ bài có ít nhất 2 khóa thực thể); mẫu 20 cluster duyệt tay về độ đúng của việc gom.
- Đầu cuối: một cluster bóng đá đi hết đường tạo video tiếng Việt và hiện ở `/news-story/cluster-categories/football` với nhãn `Bóng đá toàn cầu`.

## 13. Lộ trình

1. Bảng alias + gom hai tầng + chạy khô trên dữ liệu thật, báo cáo số liệu mục 12. Chưa ghi Mongo, chưa giao `translator`.
2. Trích fact gốc + đóng gói giao + bộ kiểm tra nhận kết quả; chạy với 10 cluster cùng `translator` thử nghiệm.
3. Worker bền + stage trong pipeline + cờ `FOOTBALL_CLUSTERS_ENABLED` (mặc định tắt).
4. Lịch đăng cho kênh bóng đá, bật có duyệt tay.
