# Spec: cluster bóng đá toàn cầu (nguồn nước ngoài) → video tiếng Việt

Trạng thái: **bản nháp để duyệt**. Chưa có mã cho phần pipeline. Đã có sẵn: trang `cluster-categories/football` (nhãn "Bóng đá") và package `football` trong danh sách.

## 1. Mục tiêu

- Từ báo bóng đá nước ngoài do crawler thu thập (`football_*` trong Mongo), tạo cluster tin, fact sheet **bằng tiếng Việt**, rồi đi qua đường sinh video hiện có (script planner → StoryPlan `vi-VN` → vimo-ai → YouTube).
- Mọi cluster nằm ở trang `/news-story/cluster-categories/football`, phân biệt bằng package `football` (`cluster_category_map.assigned_by = "football-cluster"`).
- Nguyên tắc như gov: **chạy trong StoryPipelineWorker như một stage riêng, không sửa pipeline tiếng Việt hiện có**, bền (job, lease, retry), idempotent.

Không làm trong phạm vi này: dịch toàn văn bài, tự động đăng không kiểm duyệt ở giai đoạn đầu, bình luận/dự đoán kết quả, ảnh lấy từ bài gốc.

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
- **Chỉ dịch ở cuối**, trên các fact đã chọn của từng cluster, rồi đưa fact sheet tiếng Việt vào đường sinh video chung.

## 4. Kiến trúc

```
football_items + football_item_snapshots  (crawler, chỉ đọc)
        │  A. nạp  → football_articles (đã chuẩn hóa, giải mã HTML)
        ▼
   B. nhận diện thực thể bóng đá (CLB, giải, cầu thủ, HLV) → khóa chuẩn theo mọi ngôn ngữ
        ▼
   C. gom cluster theo sự kiện (tin chuyển nhượng, trận đấu, chấn thương…)
        ▼
   D. trích fact theo ngôn ngữ gốc, xác nhận chéo giữa nguồn
        ▼
   E. dịch fact sang tiếng Việt (giữ câu gốc, kiểm tra số và tên)
        ▼
   F. story_clusters (origin "football") + fact_sheets (tiếng Việt) + nhãn "football"
        ▼
   Đường chung: auto-publish slot (cluster_category_id = football) → script → vimo-ai → YouTube
```

Vị trí trong mã (theo `pipeline/gov/` làm mẫu):

| Thành phần | Nơi đặt |
|---|---|
| Thuật toán thuần (không DB, không mạng) | `backend/football/` (`entities.py`, `clustering.py`, `facts.py`) |
| Service điều phối + `Protocol` store | `backend/football/clusters.py` |
| Adapter Mongo | `backend/services/football_cluster_adapter.py` |
| Worker bền (`MongoJobWorker`) | `backend/pipeline/football/worker.py`, bật bằng cờ vào `StoryPipelineWorker` như stage `football` |
| Client dịch | `backend/clients/translation_client.py` (mọi URL/khóa nằm ở đây, đúng tầng `clients/`) |

## 5. Nhận diện thực thể (B), không dùng LLM

- Bảng gazetteer `football_entities`: CLB, đội tuyển, giải đấu, cầu thủ, HLV; mỗi mục có `key` chuẩn (ví dụ `team:real-madrid`) và alias đa ngôn ngữ (Real Madrid / Real / Madrid; Bayern Munich / Bayern München / Bayern / Baviera; Inter / Internazionale).
- Nguồn dựng bảng: (1) tên đội trong tiêu đề các nguồn tier 1; (2) bảng alias biên tập tay cho top giải (Premier League, La Liga, Serie A, Bundesliga, Ligue 1, Champions League, đội tuyển); (3) cầu thủ: cụm viết hoa xuất hiện cùng đội, gom theo dạng không dấu.
- Khớp không phân biệt dấu và hoa thường, theo ranh giới từ. Khóa thực thể là thứ để so khớp giữa các ngôn ngữ.
- Độ phủ là rủi ro chính: tên cầu thủ lạ không có alias sẽ không gom được. Đo độ phủ ở nghiệm thu (mục 10).

## 6. Gom cluster (C)

Hai bài cùng cluster khi **cùng sự kiện**, quyết bằng quy tắc xác định (union-find như `gov_clustering`):

- Cạnh `same_event`: trong 48 giờ, chung ít nhất 2 khóa thực thể (hoặc 1 đội + 1 cầu thủ), cùng loại sự kiện.
- Loại sự kiện từ từ khóa đa ngôn ngữ nhỏ: chuyển nhượng (`transfer`, `fichaje`, `calciomercato`, `transfert`…), kết quả trận (tỷ số dạng `\d+[-–:]\d+` kèm hai đội), chấn thương, sa thải/bổ nhiệm HLV, kỷ luật.
- Cạnh phụ `similar_title`: Jaccard trên token tiêu đề sau khi thay tên bằng khóa thực thể.
- Giới hạn kích thước nhóm để tránh gộp tràn (như `MAX_GROUP_SIZE` của gov); tin tổng hợp ("tin chuyển nhượng hôm nay") loại ra.
- **Điều kiện đủ để làm video:** ≥ 2 nguồn độc lập (tier 1 tính 1, tier 2 tính 1) và ≥ 2 fact `confirmed`. Cluster 1 nguồn vẫn được tạo nhưng ở trạng thái `waiting`, không vào slot.
- `cluster_id` = `fb-` + sha1 của khóa sự kiện ổn định (loại sự kiện + thực thể chính + ngày), để chạy lại không sinh trùng.

## 7. Fact và dịch (D, E)

**Trích fact** theo ngôn ngữ gốc (bộ trích riêng, không dùng `local_fact_extractor` tiếng Việt):
- Câu chứa thực thể chính, số, tỷ số, phí chuyển nhượng, hợp đồng, ngày.
- Mỗi fact: `original_sentence`, `original_language`, `source_id`, `url`, `numbers`, `entities` (khóa).
- **Xác nhận chéo giữa ngôn ngữ** bằng thực thể và số: hai câu cùng tỷ số/phí/ngày/đội thì gộp thành một fact `confirmed`, `independent_source_count` tăng. Fact 1 nguồn là `single_source`.

**Dịch sang tiếng Việt** (một lần mỗi phiên bản fact sheet):
- Dịch câu của các fact được chọn, tối đa 15–25 câu mỗi cluster, không dịch toàn văn.
- Giữ tên riêng đúng chính tả gốc (Mbappé, Haaland); tên CLB theo bảng Việt hóa cố định (Man City, Bayern Munich, Real Madrid, Barca).
- **Kiểm tra bắt buộc sau dịch:** mọi chữ số trong câu gốc phải xuất hiện trong bản dịch (hoặc dạng tương đương: `£50m` → `50 triệu bảng`); mọi tên thực thể giữ nguyên. Sai thì dịch lại một lần, vẫn sai thì loại fact đó. Không bao giờ để bản dịch sai số lên video.
- Lưu `sentence` (tiếng Việt) và `original_sentence`; cache theo hash `(câu gốc, phiên bản prompt/mô hình)`.
- Nhà cung cấp dịch cắm qua `TranslationClient` (xem mục 11): mô hình ngôn ngữ lớn hoặc dịch máy. Chi phí tỷ lệ với số cluster × số câu, kiểm soát bằng giới hạn và cache.

## 8. Mô hình dữ liệu

Cluster (`story_clusters`):

| Trường | Giá trị |
|---|---|
| `origin` | `"football"` |
| `cluster_id` | `fb-<16 ký tự>` |
| `category_id` | `"the-thao"` (chuyên mục tự động; nhãn biên tập là `football`) |
| `source_ids`, `source_count`, `independent_source_count` | các nguồn nước ngoài |
| `football_entity_keys`, `football_event_type` | khóa thực thể và loại sự kiện |
| `source_languages` | ví dụ `["en","es","it"]` |

Fact sheet (`fact_sheets`): cùng khuôn với hiện tại (`confirmed_facts`, `single_source_facts`, `timeline`, `source_summary`), thêm `extraction_version: "football-cluster-v1"`, mỗi fact có `original_sentence`, `original_language`, `basis: "foreign_press"`.

Nhãn: `cluster_category_map(category_id="football", assigned_by="football-cluster")`.

Collection mới: `football_articles` (bài chuẩn hóa), `football_entities` (gazetteer), `football_cluster_jobs` và `football_cluster_state` (như `gov_cluster_*`), `football_translations` (cache dịch).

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

1. **Nhà cung cấp dịch.** Dùng API mô hình ngôn ngữ (cần khóa API và chi phí; dịch tốt, xử lý được văn phong) hay dịch máy chuyên dụng (rẻ hơn, kém tự nhiên). Dự án chưa có client LLM nào.
2. **Phạm vi ngôn ngữ.** Chỉ `en` (312 bài, 7 nguồn, ít xác nhận chéo) hay cả 7 ngôn ngữ (đề xuất).
3. **Phạm vi giải.** Mọi giải hay chỉ top 5 châu Âu, Champions League và đội tuyển (đề xuất).
4. **Kênh đăng** và tần suất; có duyệt tay trước khi đăng ở giai đoạn đầu không (đề xuất: có, 2 tuần đầu).
5. **Tốc độ ổn định của crawler** sau khi nạp xong tồn: quyết định có đủ cluster cho mục tiêu video mỗi ngày không.

## 12. Nghiệm thu

- Đơn vị: gazetteer nhận đúng alias đa ngôn ngữ (Bayern Munich = Baviera = Bayern München); gom cluster cùng sự kiện từ bài `en` + `es` + `it`, tách hai trận khác nhau của cùng một đội; xác nhận chéo theo tỷ số và phí; kiểm tra sau dịch bắt được sai số và sai tên.
- Dữ liệu thật (chạy khô, chỉ đọc): số cluster tạo ra trên 1.952 bài; tỷ lệ cluster có ≥ 2 nguồn; độ phủ thực thể (tỷ lệ bài có ít nhất 2 khóa thực thể); mẫu 20 cluster duyệt tay về độ đúng của việc gom.
- Đầu cuối: một cluster bóng đá đi hết đường tạo video tiếng Việt và hiện ở `/news-story/cluster-categories/football` với nhãn `Bóng đá toàn cầu`.

## 13. Lộ trình

1. Gazetteer + gom cluster + chạy khô trên dữ liệu thật, báo cáo số liệu mục 12. Chưa dịch, chưa ghi Mongo.
2. Trích fact + xác nhận chéo + cổng kiểm tra dịch, dùng nhà cung cấp dịch đã chọn; chạy với 10 cluster.
3. Worker bền + stage trong pipeline + cờ `FOOTBALL_CLUSTERS_ENABLED` (mặc định tắt).
4. Lịch đăng cho kênh bóng đá, bật có duyệt tay.
