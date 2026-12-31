# Vòng đời case sai (Error Case) và nhãn theo từng lần xuất hiện

Trạng thái: **bản thiết kế để duyệt, chưa có code hay bảng nào.** Số liệu đo ngày 2026-12-30.

Mục tiêu: một lỗi đã phát hiện được theo đến khi có bằng chứng là đã sửa, và tự mở lại nếu tái xuất hiện.

Tài liệu này không thay `vocabulary-platform.md`. Mục 3b–3d ở đó đã quyết: nhãn gắn với ngữ cảnh, câu gốc
giữ làm test, luật sai được thêm ngoại lệ chứ không sửa đè (Ripple-Down Rules), độ tin cậy chỉ tính từ lượt
chấm độc lập. Code hiện tại chưa làm những điều đó cho tên riêng.

## 1. Hiện trạng

```
story-api ── tên mới thấy ──> KIE ── tên đã duyệt / đã loại, luật ──> story-api
                               ▲
              Learning Engine ─┘  hàng chờ + nhãn (model qua review_cli.py, người qua trang web)

Bài ──> trích tên ──> tên "rejected" bị bỏ ngay ──> entity_rules (tên + từ trước + từ sau) ──> giữ / bỏ
```

| Cần có | Đang có |
|---|---|
| Nhãn theo từng lần xuất hiện | Không. Nhãn gắn vào "loại:tên" (2.913 lượt, đều của model) |
| Câu làm bằng chứng | Tối đa 3 câu mới nhất mỗi tên, không có mã bài; `knowledge_evidence` trống |
| Ngoại lệ cho tên đã loại | Không. Tên bị bỏ trước khi luật được hỏi |
| Luật cho nhiều tên | Không. Mỗi luật một tên |
| Ngoại lệ lồng nhau | Không. `entity_rules` phẳng, chỉ so độ cụ thể |
| Chạy lại lỗi cũ sau khi sửa | Không |
| Theo dõi đã sửa hay chưa | Không |

Ngoại lệ: từ mơ hồ ("Anh", "Pháp", "Nga") đã có nhãn theo câu (`context_cases`, 588 câu, 359 đã gán).

### Lỗi đang mở

1. **12 luật "Ảnh" (`entity_rules`) bắt nhầm.** Bộ đọc bỏ dấu câu, nên "hình ảnh TRẦN MAI" cũng bị FALSE như
   "Ảnh: TRẦN MAI". Đề xuất tắt (`status='disabled'`), chưa làm.
2. **Verdict của model có tác dụng ngay** trên production, không qua bước xác minh.

Hai lỗi này là hai case đầu tiên nên đưa vào hệ thống mới.

## 2. Ba khái niệm

| | Là gì |
|---|---|
| Mention | Một lần một tên xuất hiện trong một bài, kèm ngữ cảnh. Vừa là bằng chứng vừa là test |
| Error case | Một vấn đề cần giải quyết, gom nhiều mention cùng kiểu sai |
| Annotation task | Một lần nhờ gán nhãn. Một case có thể có nhiều task |

Nguyên nhân phải được ghi trước khi sửa, vì cách sửa khác nhau:

| `root_cause` | Ví dụ | Sửa ở đâu |
|---|---|---|
| `KNOWLEDGE` | thiếu tên, sai loại trong từ điển | dữ liệu KIE |
| `RULE` | luật "Ảnh" bỏ dấu hai chấm | luật hoặc bộ đọc luật |
| `SYSTEM` | NER cắt cụt "Cục Văn" | code, model, pipeline |

## 3. Dữ liệu

Đặt trong database `learning` (Postgres) của Learning Engine.

**`mentions`**

| Cột | Ghi chú |
|---|---|
| `id`, `name`, `type` | |
| `article_id`, `start_pos` | cùng với `name`, `type` là khoá duy nhất |
| `sentence` | đủ để chạy lại; không đưa vào log hay commit |
| `predicted`, `extractor_version` | hệ thống đã làm gì, bằng phiên bản nào |
| `expected`, `reviewer_type`, `reviewer` | `expected` trống nếu chưa gán |
| `case_id` | có thể trống |

**`error_cases`**

| Cột | Ghi chú |
|---|---|
| `id`, `target_type` | đợt đầu chỉ `ENTITY`; sau này `FACT`, `RELATION`, `CLASSIFICATION` |
| `signature` | khoá gom trùng: loại lỗi + tên hoặc mẫu ngữ cảnh. Một lỗi lặp 1.000 lần vẫn là một case |
| `error_category` | cắt cụt, sai loại, chú thích ảnh, nhập tên với chức danh, ... |
| `root_cause`, `status`, `occurrences`, `severity` | |
| `created_at`, `resolved_at` | |

**`case_attempts`**: `case_id`, `proposed_fix`, `target_component`, `version` (của tri thức hoặc code),
`test_result`, `created_at`.

**`case_events`**: `case_id`, trạng thái cũ và mới, ai, lý do, lúc nào. Chỉ thêm, không sửa.

## 4. Vòng đời

```
DETECTED ─> PENDING_ANNOTATION ─> ANNOTATED ─> ANALYZING ─> FIX_PROPOSED ─> TESTING ─┬─> RESOLVED
                                                   ▲                                 │       │
                                                   └────────────── FAILED <──────────┘       │
                                                   ▲                                         │
                                                   └───────────── REOPENED <── sai trở lại ──┘
Chấp nhận không sửa: ACCEPTED_RISK (bắt buộc ghi lý do)
```

**Phát hiện từ đâu** (tín hiệu đang có): nhãn khác với dự đoán; hai luật mâu thuẫn; người báo lỗi; so sánh
định kỳ của Learning Engine. Đợt đầu không tự đoán lỗi từ tín hiệu nào khác.

**Chỉ được `RESOLVED` khi đủ cả:**

1. `expected` do LLM, người hoặc danh mục tham chiếu gán (quyết định ngày 2026-12-30: LLM gán nhãn).
   Luôn ghi ai gán; nhãn của người thắng nhãn model.
2. Chạy lại các mention của case cho đúng kết quả.
3. Mention có cả hai nhãn: chỗ phải bỏ **và** chỗ phải giữ. Ví dụ "Ảnh: X" và "hình ảnh X".
4. Bộ mention đã gán nhãn của những tên liên quan không có câu nào đang đúng thành sai.
5. Có ghi phiên bản của giải pháp.

## 5. Luật: cây ngoại lệ

Khi một luật cho kết quả sai, thêm luật con hẹp hơn dưới đúng luật đó. Dừng khi mọi mention đã gán nhãn của
luật đều đúng; hết điều kiện để tách mà vẫn lẫn thì để `UNCERTAIN`. Điều kiện chỉ lấy từ ngữ cảnh đã thấy.

```
mặc định: tên người ─> giữ
└─ đứng ngay sau "Ảnh:" ─> bỏ            (một luật, cho mọi tên)
   └─ ngoại lệ, khi có mention chứng minh
```

`entity_rules` cần thêm:

| Thay đổi | Để làm gì |
|---|---|
| `parent_id` | ngoại lệ lồng nhau |
| tên để trống = mọi tên | một luật cho mọi chú thích ảnh |
| điều kiện thấy được dấu câu | phân biệt "Ảnh:" với "hình ảnh" |

Để luật TRUE cứu được tên đã loại, bộ trích tên phải hỏi luật **trước** khi bỏ tên `rejected`. Đây là thay đổi
ở story-api, phải đo trước và sau trên cùng bài thật.

Luật chung có phạm vi rộng hơn luật một tên, nên chạy thử (đếm số mention bị đổi) trước khi bật.

## 6. Trách nhiệm

| Engine | Làm gì |
|---|---|
| NLP trong story-api | gửi mention (tên, bài, câu, kết quả) |
| KIE | giữ tri thức và luật, trả lời, phát hành phiên bản |
| Learning Engine | mention, error case, gán nhãn, nguyên nhân, kiểm thử, mở lại |

## 7. Lộ trình

| Bước | Làm | Xong khi |
|---|---|---|
| P0 | Bảng `mentions`, `error_cases`, `case_events`; nhập tay hai lỗi ở mục 1 | hai case xem và đổi trạng thái được |
| P1 | story-api gửi mention cho các tên đang có case | case có câu thật cả hai nhãn |
| P2 | Chạy lại mention của case (`case_attempts`) | một lần sửa cho ra số đúng/sai trước và sau |
| P3 | Luật cây, luật cho mọi tên, điều kiện dấu câu | case "chú thích ảnh" đạt `RESOLVED` |
| P4 | Tự chạy lại sau mỗi phiên bản; mở lại case | lỗi tái xuất hiện tự thành `REOPENED` |

Làm trọn một loại lỗi (chú thích ảnh) qua P0–P3 trước khi mở rộng loại khác, Knowledge Tree hay semantic.

## 8. Cần quyết định

1. ~~Ai xác nhận `expected`?~~ LLM gán: gặp tên có vẻ sai thì đọc tiếp các lần xuất hiện đến khi gặp một
   chỗ đúng hoặc hết dữ liệu (đã ghi vào skill `kie-review`). Còn mở: người có kiểm mẫu không, bao nhiêu?
2. Trước khi có vòng này, có tiếp tục cho model gán nhãn hàng loạt (đang có tác dụng ngay) không?
3. Lưu mention cho mọi tên, hay chỉ tên đang có case (đề xuất, để database không phình)?
4. `clustering_training_pairs` và `script_outline_cases` (MongoDB `ml`) giữ riêng hay sau này gộp vào error case?

## Bản thử: mở rộng ngữ cảnh đến khi chắc (2026-12-30)

`backend/measure_context_widening.py`, chỉ đọc, chưa gắn vào hệ thống. Mỗi tên xét từ hẹp đến rộng (tên, tên
kèm một từ bên cạnh, từ chung quanh, dạng chữ); dừng ở mức đầu tiên có đủ ví dụ đã gán nhãn và đủ đồng nhất.
Không mức nào đủ thì vào hàng chờ duyệt; câu trả lời được học ở lần chạy sau.

Học từ 100 bài dev, chấm trên 100 bài giữ kín: F1 63,7 (luật hiện tại) và 64,7 (mở rộng ngữ cảnh). Khoảng 70%
ứng viên còn "chưa chắc", và trong số đã quyết chỉ khoảng 8/10 đúng: 100 bài là quá ít để học. Hàng chờ lấy từ
200 bài ngoài bộ chuẩn (`~/news-story-backups/ner-gold/review.jsonl`, có câu trong bài nên để ngoài repo).
