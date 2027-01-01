# Đề xuất: từ đặc tả "NLP Extraction System 1.0" đến hệ thống đang chạy

Ngày 2026-12-30. Bản đề xuất để duyệt, chưa đổi code hay dữ liệu theo bản này.

## Kết luận

Đặc tả đúng hướng, nhưng **không nên xây mới**. story-api đã làm một phần lớn Phase 1–2. Chỗ thiếu nhất không
phải tính năng hay bảng mới, mà là **không đo được đúng sai** và **lỗi không quay lại được hệ thống**.

Đề xuất: làm trọn vòng "đo, sửa, đo lại" cho **Entity** trước, trên dữ liệu đã có.

## 1. Hiện trạng đo được

`article_extractions` (MongoDB), lấy mẫu ngẫu nhiên 3.000 bài (events: 1.000 bài):

| Chỉ số | Giá trị |
|---|---|
| Bài đã trích xuất | khoảng 109 nghìn / 392 nghìn bài nguồn (28%) |
| Mention mỗi bài | 20,9, có vị trí đầu cuối và câu bằng chứng |
| Mention đã liên kết tới thực thể (`entity_id`) | **0%** |
| Mention được bộ kiểm tra đánh `valid` | 98% (không phải độ chính xác: chưa ai đối chiếu) |
| Mention có vai trò (`role_mentions`) | 5,5% |
| Bài có sự kiện | 19% |
| Bộ trích | underthesea + luật, không có dependency parser |

Fact đã có `subject`, `predicate`, `value`, nguồn, độ tin cậy và ba nhóm: xác nhận, một nguồn, mâu thuẫn.

## 2. Đặc tả so với hiện trạng

| Hạng mục | Hiện trạng | Thiếu |
|---|---|---|
| Document, câu, vị trí | Có (`evidence_units`) | |
| Entity, Mention | Có | liên kết thực thể; chỉ 3 loại |
| Entity Resolution | Alias qua từ điển | liên kết, phân biệt nghĩa, đồng tham chiếu |
| Phrase | KIE tự rút 27.762 cụm | story-api không dùng |
| Event | Một phần (19% bài) | độ phủ, taxonomy |
| Relation | Chưa có | toàn bộ |
| Fact | Có | gắn chủ thể vào thực thể |
| Rule | Có, ở **hai nơi** (MongoDB và KIE) | một nguồn duy nhất, ngoại lệ lồng nhau |
| Versioning | Bản trích xuất có phiên bản | phiên bản tri thức đã dùng |
| Error case, regression test | Chưa có | toàn bộ |
| Đánh giá (precision, recall) | Chưa có bộ chuẩn | toàn bộ |
| Đa ngôn ngữ | Tiếng Việt | chưa cần |

## 3. Chỗ cần sửa trong đặc tả

1. **Phạm vi quá rộng cho một đợt.** 13 loại thực thể, 18 loại sự kiện, 12 quan hệ, đa ngôn ngữ, training model.
2. **Không có ngưỡng đạt.** Cần con số, ví dụ precision tên người trên bộ chuẩn.
3. **Không nói lỗi nào làm hại sản phẩm.** Nên ưu tiên lỗi làm sai gom cluster và kịch bản video.
4. **MONEY, DATE, POSITION không nên là thực thể:** hai cái đầu là giá trị, chức vụ là vai trò.
5. **Thiếu "vai trò của mention"** (người chụp ảnh khác nhân vật trong tin). Đây là gốc của lỗi "Ảnh:".
6. **Ai gán nhãn chuẩn chưa rõ.** Bạn đã chọn LLM; nếu cùng một model vừa đoán vừa chấm thì số đo dễ đẹp
   hơn thật, nên cần một mẫu nhỏ người kiểm.

## 4. Đề xuất theo giai đoạn

| GĐ | Làm | Xong khi |
|---|---|---|
| 0 | Tắt 12 luật "Ảnh" bắt nhầm; tạm dừng đánh FALSE hàng loạt | không còn luật đã biết là sai |
| 1 | **Bộ chuẩn:** 200 bài, gán mention (đúng/sai, ranh giới, loại, vai trò) và đo | có precision, recall cho 3 loại |
| 2 | **Vòng sửa lỗi:** error case, gom lỗi, chạy lại bộ chuẩn sau mỗi thay đổi | một loại lỗi giảm đo được |
| 3 | Sửa ba lỗi nhiều nhất theo số đo (dự đoán: tên cắt cụt, sai loại, chú thích ảnh) | precision tăng, recall không giảm |
| 4 | **Liên kết thực thể** (`entity_id` đang 0%) | tỉ lệ liên kết đúng trên bộ chuẩn |
| 5 | Sự kiện, quan hệ, gắn fact vào thực thể | theo số đo của từng loại |

Làm GĐ 1 trước mọi thay đổi khác: không có nó thì 45 nghìn tên chờ duyệt, cây luật hay bảng mới đều không
chứng minh được là tốt hơn.

## 5. Database

Điều chỉnh so với `nlp-database-design.md`:

- **Mention lưu ở Postgres của KIE** (schema `nlp`, quyết ngày 2026-12-30 vì dữ liệu có cấu trúc cần truy vấn
  cha con, vai, duyệt). Bài báo và bằng chứng vẫn ở MongoDB.
- Thêm ít nhất: nhãn chuẩn (`annotation`), `error_case`, `case_event`, đặt ở database của Learning Engine,
  trỏ tới bài và vị trí mention. Nhãn lưu kèm đoạn văn để chạy lại được khi bản trích xuất đổi phiên bản.
- Bảng `type` (loại là dữ liệu) và `rule` dạng cây giữ trong thiết kế, làm ở GĐ 3 khi số đo cho thấy cần.

## 6. Cần bạn quyết

1. Đồng ý làm GĐ 0 và 1 trước không?
2. 200 bài chuẩn lấy theo đâu: trộn các chuyên mục (đề xuất), hay chỉ pháp luật và chính sách?
3. Bạn có kiểm một mẫu nhãn (khoảng 20 bài) để biết LLM chấm đúng đến đâu không?

## 7. Kết quả ngày 2026-12-30

**Bộ chuẩn:** 200 bài, 1.060 tên (260 người, 397 tổ chức, 403 địa danh) và 32 chú thích ảnh.
Nhãn do model gán, **chưa có người kiểm**. Nhãn: `baselines/ner-gold-2026-12-30.json`; câu của bài nằm ngoài
repo (`~/news-story-backups/ner-gold/`). Công cụ đo: `backend/measure_ner.py`.

100 bài "dev" dùng để xem lỗi và sửa; 100 bài "test" chỉ xem điểm. Số dưới đây là trên bài test.

| Đường dữ liệu | Dùng cho | Precision | Recall | F1 | Thay đổi |
|---|---|---|---|---|---|
| cluster (tiêu đề + câu tóm tắt) | gom cluster, tên của cluster | 91 | 50 | 64 | không |
| facts (theo câu) | fact sheet, kịch bản | 74 | 61 | 67 | không |
| article (`article_extractions`) | kho từ điển, KIE quan sát | 70 → 70 | 50 → 58 | 59 → 64 | đã sửa |

- `article`: dùng thêm tên người, tổ chức của bộ trích theo câu; tên chỉ có trong chú thích ảnh vẫn giữ là người, ghi vai `PHOTO_CREDIT`; bỏ từ đơn đầu câu,
  tên viết hoa bị nhận là người, tên dính qua hai dòng; bỏ học hàm trước tên; giải mã `&nbsp;`.
  `ARTICLE_EXTRACTION_VERSION` 7 → 8. **Không làm đổi cluster hay video.**
- `cluster`: thử thêm tên từ bộ trích theo câu (recall 44 → 55 trên dev, precision người 88 → 74). Trên bộ
  test gom cluster 120 bài, luật đang chạy cho kết quả y hệt, nên **không đưa vào**.
- `facts`: thử bộ lọc rác, chỉ hơn 0,2 điểm, nên không đưa vào.
- 12 luật KIE "ảnh" đã tắt (sao lưu trong `~/news-story-backups/`).

Lúc đo số này chưa có error case, liên kết thực thể, sự kiện và quan hệ; trạng thái mới ở mục 8.
Chỗ yếu nhất còn lại là **recall tổ chức** (khoảng 38-53%) và **tên bị cắt cụt**.

## 8. Đã làm được bao nhiêu (2026-12-30)

"Xong code" nghĩa là đã có code và test, **chưa chạy trên production**: KIE và story-api đang chạy code cũ cho
đến khi được khởi động lại (cần bạn đồng ý), và chưa có dữ liệu thật trong các bảng mới.

| GĐ | Trạng thái | Còn thiếu |
|---|---|---|
| 0 Tắt luật sai, dừng đánh FALSE hàng loạt | Xong | |
| 1 Bộ chuẩn và đo | Xong phần chính | người kiểm mẫu nhãn; chưa chấm riêng vai và ranh giới |
| 2 Vòng sửa lỗi | Xong code: hàng chờ mention chưa chắc, câu trả lời (`nlp.answer`), mẫu học được (`nlp.pattern`), nhóm lỗi, tập chạy lại | khởi động lại; người trả lời hàng chờ và bật mẫu |
| 3 Sửa lỗi nhiều nhất | Một phần: chú thích ảnh, từ đơn đầu câu, tên dính dòng, học hàm; tên lồng nhau mọi độ sâu | tên cắt cụt, recall tổ chức |
| 4 Liên kết thực thể | Xong code: KIE liên kết theo tên hoặc bí danh đã duyệt | chưa đo tỉ lệ đúng; hai người trùng tên vẫn gộp làm một |
| 5 Sự kiện, quan hệ, fact | Một phần: gửi những gì bộ trích đã có (bảng dưới) | chất lượng chưa đo được; độ phủ thấp |

**GĐ 5, đếm trên 200 bài bộ chuẩn và 1.000 fact sheet mới nhất** (chỉ là độ phủ; không có nhãn chuẩn cho sự kiện,
quan hệ, fact nên **không biết đúng bao nhiêu**):

| Loại | Lấy từ đâu | Số đếm |
|---|---|---|
| Sự kiện | hành động trong tiêu đề hoặc tóm tắt, kèm tên cùng câu | 30 gửi được trên 39 bộ trích thấy; 16 có chủ thể, 8 có đối tượng |
| Quan hệ `HOLDS_ROLE` | chức vụ viết cạnh tên người | 74 |
| Fact | phần có cấu trúc của fact sheet (vị từ, giá trị, số văn bản) | 490 fact ở 48/1.000 sheet, trên tổng 34.097 fact |

Phần lớn fact trong fact sheet là nguyên một câu của bài, không có vị từ, nên không gửi (KIE không lưu câu bài
báo ở dạng fact). Fact gắn theo cluster (`cluster:<id>`) và chưa trỏ tới mention. Chưa có quan hệ nào khác vì
bộ trích hiện tại không cho bằng chứng.

**Tên lồng nhau** (200 bài): 273 trên 1.607 mention nằm trong một tên dài hơn, 17 ở độ sâu 2; 53 mention được
đánh dấu chưa chắc. Điểm trích tên không đổi quá 0,4 điểm F1 so với `baselines/ner-2026-12-30-after.json`.

Ngoài kế hoạch: mention ghi vào Postgres (quan hệ cha con, vai `PART_OF_NAME`, `PHOTO_CREDIT`).
