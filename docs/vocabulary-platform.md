# Vietnamese General News Vocabulary Platform — phương án

Kho tri thức ngôn ngữ cho tin tức đa lĩnh vực, độc lập với model provider, dùng chung cho
Classification, NER, Entity Resolution, Event Detection, Article Analysis, Script Generation.
Không huấn luyện model online.

## 1. Nguyên tắc
1. **Từ ngữ là dữ liệu, không nằm trong code.** Code chỉ giữ cơ chế: chuẩn hoá, khớp cụm dài nhất,
   phân biệt hoa thường, ranh giới từ, truy xuất.
2. **Bỏ luật cứng theo từng bước, không bỏ một lần.** Tra từ điển không tìm được tên chưa biết và không
   tự phân biệt nghĩa ("Anh" là nước hay đại từ). Model NER và một số luật cấu trúc ở lại cho đến khi
   benchmark cho thấy bỏ được.
3. **Mỗi mục có nguồn gốc:** nguồn, câu dẫn chứng, ai gán (llm / người / nhập danh mục), phiên bản.
4. **Production đọc một phiên bản đã phát hành**, quay lại được.
5. **Không đưa cả từ điển vào prompt:** tra theo nội dung bài, chỉ gửi mục liên quan.

## 2. Hai lớp, chín nhóm vốn từ
| Lớp | Nhóm |
|---|---|
| General Vietnamese Language | General Vocabulary, Phrase, Synonym, Idiom & Expression, Contextual Meaning |
| News Domain Knowledge | Domain Terminology, Named Entity, Abbreviation, Semantic Relation |

Taxonomy 9 lĩnh vực: chính trị–chính sách, pháp luật–tư pháp, kinh tế–tài chính, xã hội–đời sống,
doanh nghiệp–thị trường, khoa học–công nghệ, quốc tế–ngoại giao, môi trường–thiên tai,
văn hoá–giải trí–thể thao. Một từ có nhiều lĩnh vực; lĩnh vực gắn vào **nghĩa**, không chỉ vào từ.
Cần bảng ánh xạ với 11 `category_id` hiện có của news-story (không thay thế chúng).

## 3. Dữ liệu (MongoDB, database `vocabulary`)
| Collection | Nội dung |
|---|---|
| `terms` | dạng chuẩn, nhóm, loại entity, `aliases[]` (viết tắt, biến thể), trạng thái |
| `term_senses` | term_id, định nghĩa, `domains[]`, ví dụ |
| `domains` | taxonomy |
| `relations` | (sense, quan hệ, sense): đồng nghĩa, rộng/hẹp, nguyên nhân, hệ quả, cơ quan–chức danh |
| `contexts` | câu dẫn chứng, bài nguồn |
| `term_observations` | từ mới phát hiện, số lần gặp, ai phát hiện |
| `annotation_tasks` | việc chờ gán nhãn, lô, trạng thái |
| `term_revisions` | lịch sử thay đổi |
| `dictionary_versions` | ảnh chụp phát hành, điểm benchmark |

Khác đề xuất ban đầu: `aliases`, `term_domains`, `phrases` gộp thành trường của `terms`/`term_senses`
(MongoDB không cần bảng nối). Chuyển từ `entity_dictionary`, `entity_judgments`,
`entity_training_sentences` hiện có sang, không bỏ dữ liệu.
Chưa kiểm tra: tài khoản MongoDB của app có quyền tạo database mới hay không.

## 3b. Sửa lỗi bằng cách thêm dữ liệu

Vòng đời của từng lỗi (phát hiện, gán nhãn, sửa, chạy lại, mở lại) và phần còn thiếu so với mục này: `error-case-design.md`.

Cùng một từ đúng trong câu này, sai trong câu khác. Vì vậy không chỉ lưu "từ X là gì" mà lưu **X là gì trong ngữ cảnh nào**. Code chỉ có một bộ đọc luật cố định; luật, nhóm từ và câu kiểm chứng đều là dữ liệu.

| Collection | Nội dung |
|---|---|
| `term_senses` | các nghĩa của một từ; một nghĩa mặc định, có thể là "không phải thực thể" |
| `word_classes` | nhóm từ dùng trong luật: danh xưng (ông, bà, anh, chị), tiền tố nơi chốn (tỉnh, thành phố, miền, nước) |
| `context_rules` | `sense_id`, `effect` (chọn/chặn), điều kiện, trạng thái, phiên bản, câu dẫn chứng |
| `examples` | câu, vị trí từ, nghĩa đúng; là bộ test của mọi luật |

Điều kiện gồm một số phép cố định: từ đứng trước, từ đứng sau, nằm trong chuỗi liệt kê (`A, B, C`), nằm trong khoảng (`từ A đến B`), có viết hoa, nằm trong một tên dài hơn, câu có chứa từ thuộc nhóm, lĩnh vực của bài.

Ví dụ: X bị chặn trong "A đến B" nhưng dùng được trong "A, B, C, D":

```json
{"sense": "X", "effect": "block",  "when": {"in": "range"}}
{"sense": "X", "effect": "choose", "when": {"in": "enumeration", "min_items": 3}}
```

Với tiếng Việt: "Anh" là danh xưng khi ngay sau là tên người, là nước Anh khi sau "nước", "tại", "sang" hoặc đứng trong chuỗi liệt kê tên nước.

### Từ cụ thể đến khái quát

Chấp nhận database lớn: mặc định lưu trường hợp **cụ thể**, chỉ khái quát khi đủ bằng chứng.

| Mức | Khớp theo | Ví dụ với "Anh" | Tạo khi |
|---|---|---|---|
| 1. Cụm chính xác | đúng các từ liền trước và sau | "sang Anh du học" | sửa một câu sai |
| 2. Từ kề + nhóm | một từ cố định và một nhóm từ | "sang" + Anh | ≥ 5 trường hợp mức 1 cùng đáp án, không câu ngược |
| 3. Mẫu theo nhóm | chỉ nhóm từ và cấu trúc | [động từ di chuyển] + Anh | ≥ 20 trường hợp từ nhiều bài, không câu ngược |
| 4. Mặc định | không điều kiện | nghĩa thường gặp nhất | khi nhập từ |

Các ngưỡng 5 và 20 là điểm bắt đầu, chỉnh theo benchmark.

Quy tắc áp dụng:
- Mức cụ thể hơn thắng. Cùng mức mà mâu thuẫn thì không gán, đưa vào hàng chờ.
- Luật sai không bị sửa đè: thêm **ngoại lệ** gắn dưới nó, chỉ có hiệu lực trong ngữ cảnh hẹp hơn (cách làm Ripple-Down Rules). Câu ngoài ngữ cảnh đó giữ nguyên kết quả.
- Hai câu cùng cửa sổ từ mà khác đáp án: mở rộng cửa sổ, rồi thêm lĩnh vực bài, chủ thể khác trong câu. Vẫn không phân biệt được thì đánh dấu "mơ hồ" và chuyển cho model hoặc người.

Sửa một lỗi:
1. Lưu câu sai vào `examples` cùng đáp án.
2. Thêm ngoại lệ mức 1 dưới đúng luật vừa gây lỗi.
3. Chạy lại `examples` của từ đó. Hỏng câu nào thì thu hẹp điều kiện.
4. Định kỳ gom các trường hợp giống nhau lên mức 2, 3; giữ các câu gốc làm test.

Mỗi luật ghi số lần khớp, số lần được chấm đúng và sai. Luật sai nhiều thì hạ xuống hoặc tắt; luật không khớp lâu ngày chỉ đánh dấu, không xoá.

Tốc độ: luật được đánh chỉ mục theo từ, mỗi từ trong bài chỉ xét luật của chính nó, nên database lớn chủ yếu tốn dung lượng và bộ nhớ đệm. Cần đo khi có dữ liệu thật.

Giới hạn: loại điều kiện chưa có trong bộ đọc vẫn phải viết code. Mơ hồ cần hiểu nghĩa cả bài thì luật không giải được; `examples` là dữ liệu huấn luyện cho model ở giai đoạn 5.

## 3c. Học hằng ngày và độ tin cậy

**Thống kê trường hợp** (`case_stats`), khoá là (từ, ngữ cảnh, nghĩa):

| Trường | Ý nghĩa |
|---|---|
| `seen`, `distinct_articles`, `distinct_sources`, `last_seen_at` | độ phổ biến |
| `correct`, `wrong` theo từng người chấm: người, LLM | độ đúng |
| `conflicts` | cùng ngữ cảnh nhưng đáp án khác |

Mỗi lượt chấm lưu riêng (ai chấm, model và phiên bản hướng dẫn, câu nào) để tính lại được và gỡ được một đợt chấm sai.

**Hai con số tách nhau**
- Độ phổ biến (`seen`) chỉ quyết định **chấm cái nào trước**.
- Độ tin cậy chỉ tính từ **các lượt chấm độc lập**. Luật tự khớp thêm một lần không làm nó đáng tin hơn, nếu không sai sót sẽ tự củng cố. Bài trùng khuôn (xổ số, thời tiết) chỉ tính một lần.

Độ tin cậy là cận dưới khoảng Wilson 95% của tỉ lệ đúng, nên ít mẫu thì điểm thấp:

| Đúng / tổng lượt chấm | Độ tin cậy |
|---|---|
| 5 / 5 | 0,57 |
| 20 / 20 | 0,84 |
| 100 / 100 | 0,96 |

| Trạng thái | Điều kiện đề xuất | Dùng thế nào |
|---|---|---|
| Tin cậy | ≥ 0,85, có người kiểm mẫu | dùng tự động |
| Tạm dùng | 0,5 – 0,85 | dùng, gắn cờ, ưu tiên chấm tiếp |
| Nghi ngờ | < 0,5 hoặc có mâu thuẫn | không dùng, vào hàng chờ |

Kết quả NLP trả về kèm độ tin cậy, để dịch vụ phía sau (phân loại, sự kiện, kịch bản) tự chọn ngưỡng.

**Vòng hằng ngày:** trích bài → cộng `seen` → chọn lô cần chấm (phổ biến nhiều, độ tin cậy thấp, cộng một ít mẫu ngẫu nhiên của nhóm đang tin cậy) → LLM gán nhãn → tính lại điểm → chạy bộ test → phát hành phiên bản. Người chỉ kiểm mẫu và các mục mâu thuẫn.

LLM chấm lặp lại cùng một câu không phải bằng chứng mới; chỉ tính câu khác nhau.

## 3d. Đối chứng trường hợp không tin cậy

Trường hợp tin cậy dùng ngay. Trường hợp **nghi ngờ** hoặc **mâu thuẫn**, mỗi lần xuất hiện được đối chứng với các cụm từ liên quan.

**Cụm liên quan** (`cue_phrases`): (từ, nghĩa, cụm gợi ý, vị trí: cùng câu hoặc cùng bài, số lần đi cùng khi nghĩa đó được chấm đúng, số lần khi sai). Ví dụ nghĩa "nước Anh" của "Anh": "London", "Thủ tướng Anh", "bảng Anh"; nghĩa danh xưng: "cho biết", "kể lại" kèm tên người đứng sau.

**Ba cấu trúc tra cứu**, dựng trong bộ nhớ từ database mỗi khi có phiên bản từ điển mới:

| Cấu trúc | Dùng để | Chi phí |
|---|---|---|
| Trie / Aho-Corasick | tìm mọi từ và cụm gợi ý trong bài bằng một lượt quét | theo độ dài bài, không tăng theo số cụm |
| Cây luật (ngoại lệ lồng nhau) | đi từ luật mặc định xuống ngoại lệ cụ thể nhất khớp được | theo độ sâu cây |
| Index MongoDB (`term`, `sense`, `context_key`) | lấy thống kê và bằng chứng của đúng trường hợp đó | một truy vấn có chỉ mục |

MongoDB giữ dữ liệu; trie và cây nằm trong tiến trình, không truy vấn database cho từng từ.

**Cách đối chứng:**
1. Lấy các cụm gợi ý của từ đó có trong câu, rồi trong bài.
2. Cộng điểm cho từng nghĩa; cụm chỉ đi với một nghĩa nặng hơn cụm đi với nhiều nghĩa (log tỉ lệ số lần đúng).
3. Nghĩa đứng đầu hơn nghĩa thứ hai đủ xa thì chọn, kèm điểm và các cụm đã dùng. Không đủ thì để "mơ hồ".
4. Ghi trường hợp vào hàng chờ chấm, kèm kết quả đối chứng.

Kết quả đối chứng là dự đoán, **không tính vào số lượt đúng** cho tới khi được chấm. Cụm gợi ý cũng chỉ học từ các câu đã chấm.

## 4. Fill dữ liệu
Nguồn đầu tiên là **kết quả NLP đã lưu** (`article_extractions`, khoảng 112.000 bản): gom tên đã trích, đưa vào hàng chờ kèm câu dẫn chứng để LLM duyệt, tên xuất hiện nhiều duyệt trước (`entity_vocab.py mine-stored`). Kết quả cũ chứa cả lỗi của bộ trích, nên chỉ là ứng viên cho tới khi được duyệt.

| Đợt | Nguồn | Được gì | Gán nhãn |
|---|---|---|---|
| 0 | Danh sách đang viết cứng trong `settings/constants.py`, `entity_lexicon.py`, `entity_seed.py`, `geo_entities` | hành vi hiện tại, dưới dạng dữ liệu | không cần |
| 1 | Danh mục chính thức: đơn vị hành chính sau sáp nhập, bộ ngành, trường, mã chứng khoán; Wikidata (CC0) | entity, alias | kiểm mẫu |
| 2 | Kho ~385.000 bài: cụm lặp + độ gắn kết (PMI); mẫu "Tên đầy đủ (VT)" | viết tắt, cụm từ, thuật ngữ | LLM, người kiểm mẫu |
| 3 | Từ có tần suất cao theo lĩnh vực | nghĩa, quan hệ, đa nghĩa | LLM đề xuất, người duyệt từ đa nghĩa |
| Liên tục | Từ mới ghi lại khi trích bài | tăng dần | hằng tuần |

Không chép từ điển có bản quyền. Nguồn CC BY-SA (Wiktionary) nếu dùng phải ghi công.

## 5. Gán nhãn bằng skill
| Skill | Việc | Khi nào |
|---|---|---|
| `/vocab-fill` | nhập danh mục, khai phá kho bài, tạo `annotation_tasks` | đợt đầu, rồi hằng tuần |
| `/vocab-annotate` | gán nhóm, loại, lĩnh vực, nghĩa, alias cho một lô 200–500 mục, kèm dẫn chứng | chạy nhiều phiên cho đợt đầu |
| `/vocab-review` (thay `/entity-review`) | chấm mẫu, chạy benchmark, phát hành phiên bản | hằng tuần |

Kiểm soát chất lượng:
- Một file hướng dẫn gán nhãn chung, để các phiên chấm giống nhau.
- Mỗi mục phải trích được câu dẫn chứng có thật trong kho bài; lệnh nhập kiểm tra điều này.
- 5% số mục được gán hai lần ở hai phiên khác nhau để đo độ nhất quán.
- Người kiểm ngẫu nhiên 5–10%. Nhãn LLM chưa phải đáp án.

## 6. Đo
| Chỉ số | Trên bộ nào |
|---|---|
| NER: tỉ lệ đúng, tỉ lệ tìm được (người, tổ chức, địa danh) | ≥ 500 câu gán đủ, 20% giữ riêng |
| Phát hiện thuật ngữ, cụm từ | 100 bài gán tay theo 9 lĩnh vực |
| Phân biệt nghĩa | câu cho các từ đa nghĩa hay gặp |
| Phân loại lĩnh vực | bài có `category_id` đã kiểm |

Mốc hiện tại (59 câu, LLM gán): người 0,25 / 0,36; tổ chức 0,50 / 0,29; địa danh 0,50 / 0,67
(đúng / tìm được). Mẫu nhỏ, chỉ để tham khảo.

## 7. Lộ trình
| Giai đoạn | Làm gì | Xong khi |
|---|---|---|
| 1 | Data model, phiên bản, chuyển danh sách từ code vào database | kết quả trích trên cùng bộ bài **giống hệt** trước khi chuyển |
| 2 | Fill đợt 1, entity + alias + viết tắt; bộ benchmark 500 câu | NER tốt hơn mốc, không chỉ số nào giảm |
| 3 | Cụm từ, thuật ngữ, lĩnh vực | đo được độ phủ trên 100 bài |
| 4 | Nghĩa, quan hệ; API tra cứu theo bài cho các service khác | service đầu tiên dùng và đo được mức cải thiện |
| 5 | Gỡ từng luật cứng; cân nhắc train model | mỗi luật chỉ gỡ khi benchmark không giảm |

## 8. Cần quyết định
1. Ai phát hành phiên bản: tự động hằng tuần khi benchmark không giảm (đề xuất), hay bạn duyệt từng bản.
2. Lĩnh vực làm trước ở giai đoạn 3 (đề xuất: chính trị–chính sách, pháp luật, kinh tế).
