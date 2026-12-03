# Format kịch bản tin bóng đá quốc tế (video 40–50 giây)

Áp dụng cho cluster `origin: "football"` (xem `docs/global-football-clusters-spec.md`): fact đã được dịch vụ dịch chuyển sang tiếng Việt, mỗi fact còn giữ câu gốc và mức chắc chắn. Tài liệu này định nghĩa **cấu trúc lời dẫn, giọng văn và quy tắc cho từng loại tin**, và đã được cài thành ba template trong `backend/pipeline/scripting/templates/`.

## 1. Ba format theo loại sự kiện

Loại sự kiện (`event_type`) do bước trích thực thể xác định. Mỗi loại một template:

| Loại tin | Template | Khi nào chọn |
|---|---|---|
| Kết quả trận | `football-match-45s` | Có tỷ số cuối cùng của một trận |
| Chuyển nhượng, tin đồn | `football-transfer-45s` | Cầu thủ, HLV đổi đội, phí, hợp đồng, đàm phán |
| Chấn thương, nhân sự, kỷ luật | `football-staff-45s` | Chấn thương, sa thải, bổ nhiệm, treo giò, án phạt |

Cả ba dùng đúng bộ phần của pipeline hiện có (`hook`, `main_event`, `key_details`, `explanation`, `timeline`, `conflicting_information`, `unknown`, `closing`), thời lượng cứng 40–50 giây (`enforce: true`), giống `short-news-45s`. Chỉ khác ở **chỉ dẫn viết** cho từng phần, nên planner, StoryPlan và vimo-ai không phải sửa.

## 2. Nhịp 45 giây

| Giây | Phần | Nội dung | Độ dài |
|---|---|---|---|
| 0–3 | `hook` | Kết quả, tên và mức chắc chắn, vào thẳng | ≤ 10 từ |
| 3–10 | `main_event` | Ai, chuyện gì, ở đâu, tỷ số hoặc tình trạng | ≤ 22 từ |
| 10–30 | `key_details` | 3–4 chi tiết, mỗi câu một thông tin mới, có một câu gợi mở ở giữa | ≤ 18 từ/câu |
| 30–40 | `explanation` | Ý nghĩa: bảng xếp hạng, trận sắp tới, vị trí thiếu người | tối đa 3 câu |
| 40–45 | `unknown` / `closing` | Điều chưa rõ hoặc mốc cụ thể tiếp theo | ≤ 15 từ |

Mỗi phần tuân theo chỉ dẫn "không chào hỏi, không giới thiệu kênh, không câu đệm" của template ngắn hiện có. Mục tiêu độ dài lời dẫn khoảng 170–210 từ (4,8 từ mỗi giây theo `ScriptDurationValidator`); vimo-ai quyết định độ dài thật.

## 3. Quy tắc chung

**Mức chắc chắn là quy tắc cứng, đặc biệt với chuyển nhượng.** `status_hint` của fact quyết định cách nói:

| `status_hint` | Cách nói | Cấm |
|---|---|---|
| `official` | "đã chính thức", "CLB thông báo" | |
| `reported` | "theo Football365", "nhà báo David Ornstein cho biết" | nói như chuyện đã xảy ra |
| `rumour` | "tin đồn", "được cho là", "chưa có xác nhận" | "chốt", "ký", "đã đồng ý" |
| phủ nhận hoặc không có thông tin | "chưa có dấu hiệu", "nhà báo không biết thông tin" | biến thành xác nhận ngược |

**Nguồn:** mọi con số hoặc nhận định không phải sự kiện đã xảy ra phải nêu ai nói. Tối đa một tên nguồn mỗi câu.

**Số và tên**
- Tỷ số đọc "ba không", "hai hai". Phí đọc "bảy mươi triệu euro", giữ đơn vị tiền gốc, không tự đổi sang đồng.
- Tên cầu thủ, HLV giữ chính tả gốc (Mbappé, Haaland). CLB theo cách gọi quen của người Việt (Man City, Bayern Munich, Real Madrid, Barca).
- Chỉ dùng số liệu có trong fact đã chọn. Không tự suy ra thống kê.

**Viết lại, không dịch sát.** Câu mới, nhịp nói, giữ đúng sự kiện, con số, tên. Bộ kiểm tra độc đáo của pipeline (`originality_validator`) vẫn chạy. Phát biểu của người trong cuộc chỉ trích ngắn, kèm tên người nói.

**Khi các nguồn mâu thuẫn:** đưa vào `conflicting_information`, nêu cả hai, không tự chọn. Nếu một cách viết tên hay con số chỉ có một nguồn trong khi nhiều nguồn khác dùng cách khác, bỏ cách viết lẻ. Ví dụ dưới đây, một bài của Football Italia viết "Varla" trong khi các nguồn khác viết Varela, nên lời dẫn dùng "Varela".

**Cấm:** lời chào, giới thiệu kênh, dự đoán kết quả, nhận định về chuyên môn không có trong nguồn, "bom tấn" cho tin chưa xác nhận, mở bằng câu hỏi chung chung.

## 4. Bảng ánh xạ loại fact → phần của kịch bản

| Loại fact (bước trích fact) | Phần |
|---|---|
| `score`, `player` + `from_to` (đã xác nhận) | `main_event`, và `hook` phản chiếu nó |
| `scorer`, `fee`, `contract`, `cause`, `absence` | `key_details` |
| `table_position`, `next_match`, `squad_impact` | `explanation` |
| mốc thời gian (phút ghi bàn, ngày đàm phán, ngày kiểm tra) | `timeline` |
| fact `rumour`, thiếu xác nhận | `unknown` |
| fact hai nguồn nêu khác nhau | `conflicting_information` |
| mốc kế tiếp (trận gần nhất, kỳ chuyển nhượng) | `closing` |

## 5. Ba ví dụ dựng từ bài thật (ngày 22–24/11/2026)

Đây là **ví dụ minh họa do tôi viết tay** từ thông tin trong bài, không phải đầu ra của planner hay vimo-ai. Dùng để hiệu chuẩn giọng văn và nhịp, không đưa lên kênh.

### 5.1 Kết quả trận: Monza 3–0 Fiorentina (Serie A, vòng 12)

Nguồn: Football Italia (bài tường thuật), Gazzetta dello Sport và Tuttomercatoweb (xem trước trận). Chỉ một nguồn tường thuật, nên cluster loại này cần thêm nguồn nữa mới đủ điều kiện đăng theo spec.

> **Hook:** Monza đè bẹp Fiorentina ba không.
> **Main event:** Tối thứ Hai ở vòng mười hai Serie A, Monza thắng Fiorentina ba không trên sân nhà.
> **Key details:** Varela lập cú đúp, bàn mở tỷ số đến từ chấm phạt đền ngay trước giờ nghỉ giải lao, sau pha chạm tay trong vòng cấm. Jay Robinson ghi bàn còn lại. Với hai bàn này, Varela đã có mười một bàn sau mười một trận ra sân ở Serie A. Fiorentina từng có cơ hội đầu tiên ở phút thứ sáu nhưng cú sút yếu vào khung thành bỏ ngỏ bị thủ môn Thiam cứu thua.
> **Explanation:** Monza lên hạng mười bốn, thoát khỏi nhóm xuống hạng sau bốn trận thua liên tiếp. Fiorentina rơi xuống thứ mười sáu, chỉ hơn nhóm xuống hạng một điểm.
> **Closing:** Fiorentina cần điểm ngay ở trận tới để rời vùng nguy hiểm.

### 5.2 Chuyển nhượng, tin đồn: Chelsea và Alex Scott

Nguồn: Football365 dẫn nhà báo David Ornstein (The Athletic). Một nguồn, trạng thái `reported` kèm phủ nhận, không phải thương vụ đã chốt.

> **Hook:** Chelsea chưa nhắm Alex Scott, theo nhà báo Ornstein.
> **Main event:** David Ornstein cho biết ông không nắm thông tin Chelsea chuẩn bị chiêu mộ tiền vệ Alex Scott của Bournemouth vào tháng Giêng.
> **Key details:** Trước đó có tin Scott là mục tiêu hàng đầu của Chelsea, trước cả Manu Kone hay Lamine Camara. Ông cũng không biết Chelsea hỏi mua Kone hoặc Camara. Ornstein nói ông không kỳ vọng nhiều vào hoạt động chuyển nhượng của Chelsea mùa đông này.
> **Explanation:** Chelsea từng suýt có Camara từ Monaco ngày cuối kỳ chuyển nhượng hè, nhưng Monaco đổi ý vì có thể bán ông với giá bảy mươi triệu euro ở kỳ sau, khiến thương vụ đổ vỡ.
> **Unknown:** Chưa có thông báo chính thức nào về mục tiêu của Chelsea trong tháng Giêng.
> **Closing:** Kỳ chuyển nhượng mùa đông mở cửa vào tháng Giêng.

### 5.3 Chấn thương: Raya của Arsenal

Nguồn: Guardian, ESPN, Sky Sports, Football365 (tiếng Anh) và Tuttomercatoweb (tiếng Ý): nhiều nguồn độc lập, trạng thái `confirmed`. HLV Arteta là nguồn phát biểu.

> **Hook:** Thủ môn Raya vắng mặt trận gặp Dortmund.
> **Main event:** Thủ môn David Raya của Arsenal không thể ra sân ở Champions League gặp Borussia Dortmund vì chấn thương vai.
> **Key details:** Raya rời sân ở hiệp hai trận hòa hai hai trước Newcastle với nghi ngờ trật khớp vai. Anh được chụp cộng hưởng từ khi đội trở về London và vắng mặt buổi tập hôm thứ Hai. Kepa Arrizabalaga dự kiến thế chỗ trong trận gặp Dortmund. Arteta cho biết Raya không cần phẫu thuật và chấn thương có vẻ không quá nghiêm trọng.
> **Explanation:** Raya vẫn có thể kịp trận gặp Man City vào Chủ nhật.
> **Unknown:** Cần kiểm tra thêm vào ngày mai để biết chắc.
> **Closing:** Arsenal gặp Man City vào Chủ nhật.

Số từ lời dẫn: ví dụ 5.1 có 141 từ, 5.2 có 139 từ, 5.3 có 121 từ (đếm theo khoảng trắng); đều dưới mức 170–210 từ mục tiêu, tương đương khoảng 25–30 giây. Ví dụ ngắn hơn mục tiêu vì chỉ dựa trên vài câu của bài; vimo-ai thường mở rộng lời dẫn từ fact (ghi nhận: nó chỉ đọc khoảng 40% khối lượng fact thô). Cần đo bằng bản dựng thật trước khi kết luận độ dài.

## 6. Việc cần làm để dùng được trong pipeline

1. **Chọn template theo loại sự kiện.** Hiện mỗi mục lịch có đúng một `template_id`. Có hai cách: (a) tạo ba mục lịch, mỗi mục một template, thêm bộ lọc `football_event_type` vào bộ chọn cluster; hoặc (b) thêm ánh xạ `template_by_event_type` vào mục lịch và để worker chọn template theo cluster. Cách (b) gọn hơn và đề xuất.
2. **`event.category_id` của fact sheet bóng đá phải khác `the-thao`** (ví dụ `bong-da-quoc-te`, không có file overlay) để overlay `the-thao` không ghi đè chỉ dẫn của template. Đã có test giữ điều này.
3. **`status_hint` phải đi cùng fact đến tận planner.** `fact_role_mapper` hiện chỉ biết `status` (`confirmed` / `single_source`) và độ ưu tiên; `rumour` và `reported` cần được ánh xạ thành `certainty` (`attributed`, `uncertain`) trong StoryPlan để vimo-ai nhận đúng mức chắc chắn. Việc này chưa làm.
4. **Đo bằng bản dựng thật** ba loại tin trước khi tin vào độ dài, nhịp, giọng văn ở trên.
