# Phương án sửa cách gom cluster (đề xuất, chưa làm)

## Vấn đề đã xác nhận (vụ Quyền Linh, 28 bài, đang là 8 cluster)

- Chỉ so **bài mới** với cluster có sẵn. Hai cluster sinh ra song song không được gộp lại.
- Khác chuyên mục thì gần như phải trùng tiêu đề (>= 0,90) mới được gộp.
- Tên người, tên công ty chỉ lấy từ tiêu đề và tóm tắt. Tên chưa duyệt trong KIE bị cắt hoặc bỏ.
- Lỗi bỏ dấu ("đồng" thành "đóng") chặn gộp nhầm. Đã sửa code, chưa restart.

## Mục tiêu

Một cluster = một **vụ việc** (khởi tố, phản hồi, diễn biến tiếp theo). Bài bình luận được gắn vào nếu
có đủ bằng chứng. Đây là giả định, cần chủ dự án xác nhận.

## Bốn loại bằng chứng cho một cặp bài

| Bằng chứng | Lấy từ đâu | Đã đo |
|---|---|---|
| Nội dung: độ giống toàn văn | đang có | Gộp cluster từ 0,6: 27/28; từ 0,5: 28/28 nhưng kéo nhầm 1 nhóm |
| KIE của bài: tên người, tổ chức trong tiêu đề, tóm tắt, thân bài | từ điển KIE | Chung >= 2 tên không phổ biến: 28/28, 0 bài lạ (sau khi duyệt 5 tên) |
| Facts: câu fact trùng, con số chung | tách câu từ bài, không cần LLM | Câu trùng >= 1: 350/378 cặp cùng vụ, 0/1275 cặp khác. Số chung >= 3: 327/378, 21/1275 |
| KIE của facts: tên nằm trong chính câu fact trùng hoặc câu có con số chung | ghép hai nguồn trên | **Chưa đo** |

Số đo trên 28 bài cùng vụ và 30 bài ngẫu nhiên. Bài ngẫu nhiên quá dễ tách: **chưa biết nguy cơ gộp nhầm
giữa hai vụ giống nhau.**

## Quy tắc đề xuất (chốt theo phép đo cuối tài liệu)

Hai bài **được nối** khi có một trong hai:

1. trùng **từ 2 câu fact**;
2. chung **từ 2 tên riêng KIE** không phổ biến.

Hai cluster được gộp khi **từ 30% cặp bài được nối**. Chặn: hai bài cách nhau quá cửa sổ thời gian, hoặc
hai cặp đấu khác nhau. Độ giống nội dung và tiêu đề chỉ dùng để xếp hạng ứng viên.

## Hai chỗ áp dụng

1. **Khi có bài mới:** ứng viên gồm cả cluster có chung tên KIE hiếm (mọi chuyên mục). Bài được nối thì
   vào cluster, không cần trùng tiêu đề.
2. **Bước gộp cluster mới:** chạy định kỳ trên cluster vừa thay đổi. Gộp khi từ 30% cặp bài được nối.
   Ghi lại quyết định vào `cluster_rematch_runs`.

Gộp cluster **khó đảo ngược**: lúc đầu chỉ chạy thử (ghi danh sách đề xuất), người duyệt, không tự gộp
cluster đã đăng video.

## Tri thức KIE

- Tên đầy đủ (từ 2 âm tiết) thấy ở nhiều nguồn nhưng chưa duyệt: dùng làm bằng chứng gom, chưa coi là đã duyệt.
- Tên bị cắt ("Công ty Nghệ") phải sửa ở bộ trích xuất.

## Cách làm trong code

- `LinkEvidence`: một lớp cho mỗi loại bằng chứng; `ClusterService` chỉ hỏi "hai bài có nối không, vì sao".
- Đặc trưng của bài (tên, câu fact, con số) tính một lần, lưu cùng `article_extractions`.
- `ClusterMergeService` cho bước gộp.

## Các bước

| Bước | Nội dung | Điều kiện đi tiếp |
|---|---|---|
| 1 | Thêm vào tập test các vụ dễ lẫn (Hứa Minh Đạt, một vụ hóa đơn khác, hai trận đấu) | có bộ cặp "phải tách" |
| 2 | Cài bằng chứng và quy tắc, đo trên tập test | vụ Quyền Linh >= 27/28, không gộp hai vụ |
| 3 | Chạy thử bước gộp trên production, chỉ đọc | chủ dự án duyệt danh sách đề xuất |
| 4 | Bật bằng cờ cấu hình, restart API | được chủ dự án đồng ý |

## Đo trên tập 5 vụ (88 bài, `docs/baselines/cluster-test-set.json`)

Số bài mỗi cluster trong từng vụ; muốn một số duy nhất. Gộp khi từ 30% cặp bài được nối.

| Cách gom | Free Land (15) | Arsenal-MU (15) | Quyền Linh (28) | Phim giang hồ (15) | Liverpool-Tottenham (15) |
|---|---|---|---|---|---|
| Đang chạy | 9,3,1,1,1 | 15 cluster 1 bài | 18,4,2,2,1,1 | 9 + 6 bài lẻ | 2 + 13 bài lẻ |
| + gộp: chung >= 2 tên | 15 | 8 + 7 bài lẻ | 28 | 14,1 | 5,2 + 8 bài lẻ |
| + gộp: quy tắc đề xuất ban đầu | 15 | 5,2 + lẻ | 27,1 | 13,1,1 | 5,3,2,2 + lẻ |
| + gộp: **>= 1 câu fact trùng hoặc >= 2 tên chung** | 15 | 8,2 + lẻ | **28** | 14,1 | 7,3,2,2,1 |

- Không quy tắc gộp nào trộn thêm hai vụ. Một cluster trộn đã có sẵn ở cách đang chạy: hai bài "Dự đoán kết quả ... Ngoại hạng Anh" của hai trận khác nhau.
- Quy tắc đề xuất ban đầu **kém hơn** quy tắc đơn giản ở dòng cuối.
- Tin trước trận vẫn bị chia nhiều mảnh.
- Giới hạn: quy tắc được chọn trên chính tập này; 88 bài, nhãn theo tiêu đề do model gắn; chỉ tính tên KIE đã thấy không quá 100 lần.

## Thêm 5 vụ cùng người khác việc (tập 120 bài)

- Luật "1 câu fact trùng hoặc >= 2 tên chung" gộp nhầm hai hội nghị khác nhau (Nông nghiệp và Tư pháp) mà cùng một Thủ tướng dự. Đòi thêm hành động, con số hoặc 3 tên đều không ngăn được.
- Đổi thành **>= 2 câu trùng hoặc >= 2 tên chung**: không còn trộn thêm vụ nào; Quyền Linh 28/28, Free Land 15/15, phim giang hồ 14/15.
- Thêm điều kiện hành động vào phần tên không cải thiện gì trên tập này, còn tách thêm Free Land và Arsenal-MU. Tập chưa có hai việc khác nhau cùng chung từ 2 tên, nên chưa đánh giá được trường hợp đó.

## Đã cài luật mới (2026-12-30)

`pipeline/clustering/link_evidence.py`: hai bài nối nhau khi chung >= 2 câu fact hoặc >= 2 tên không phổ biến
(KIE thấy quá 100 lần là phổ biến), hoặc cùng một tiêu đề đăng lại; vào cluster khi nối >= 30% bài được so.
Đo bằng `backend/measure_link_rule.py` trên 120 bài (số bài mỗi mảnh), không mảnh nào trộn hai vụ:

| Vụ | Luật cũ | Luật mới, từng bài |
|---|---|---|
| Quyền Linh (28) | 18,4,2,2,1,1 | 28 |
| Free Land (15) | 9,3,1,1,1 | 15 |
| Phim giang hồ (15) | 9 + 6 bài lẻ | 14,1 |
| Arsenal-MU (15) | 15 bài lẻ | 5,3,2 + 5 bài lẻ |
| Trấn Thành - ca sĩ mặt nạ (5) | 3,1,1 | 5 bài lẻ (kém hơn) |

Chưa làm: lịch gộp cluster với cluster và hoàn tác. Cluster cũ chưa có `candidate_keys` cho tới khi có bài mới.
