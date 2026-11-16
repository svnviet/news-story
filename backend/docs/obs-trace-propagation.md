# Nối trace pipeline video với OBS (cho vimo-ai, yb-integration, news-collection)

story-intelligence (news-story) báo mỗi lần tạo video lên OBS (`https://obs.vimob.sbs`)
thành **một workflow run**. Tài liệu này là hợp đồng để service khác nối vào *cùng run*,
để OBS hiện được "video này chậm/lỗi ở service nào, ở bước nào".

## 1. Hợp đồng

| | Giá trị |
|---|---|
| `workflow_id` | `news-video` |
| `workflow_name` | `news-video-pipeline` |
| **run id** | `video_generation_id` (dạng `video_<32 hex>`). OBS lưu là `run_key` |
| step do news-story báo | `script`, `render`, `upload` (retry = attempt của cùng step) |
| **trace id** | `sha256("trace:" + run_id)` lấy 32 ký tự hex đầu. Suy ra được, không cần hỏi |
| **correlation id** | `"corr-" + sha256("corr:" + run_id)` lấy 16 ký tự hex đầu |
| ai đóng run | **chỉ news-story** (`WORKFLOW_COMPLETED` khi video lên YouTube, `WORKFLOW_FAILED` khi lỗi). Service khác **không** được gọi complete/fail workflow |

Ví dụ: `run_id = video_51d17229a97d4897970c1e4e363ba573` →
`trace_id = 063ef96f1f4a5e692946a0b725207616` (đúng giá trị OBS đang giữ cho run đó).

## 2. Header news-story gửi kèm

Mọi request news-story gọi sang vimo-ai / yb-integration **thuộc một video đã có generation**
(poll trạng thái, approve script, render-assemble, lấy output, nudge/get job upload, publish)
mang:

```
traceparent:               00-<trace_id>-<span_id>-01     (W3C Trace Context)
x-correlation-id:          corr-<16 hex>
x-obskit-workflow-id:      news-video
x-obskit-workflow-name:    news-video-pipeline
x-obskit-workflow-run-id:  video_<32 hex>
```

Ngoại lệ: `create_video_project` được gọi **trước khi** generation tồn tại, nên chỉ mang
trace của HTTP request gọi vào news-story (không có `x-obskit-workflow-*`). Nối được từ
lần poll đầu tiên trở đi. Request không thuộc video nào thì không có các header này.

## 3. Service dùng Python + svn-obskit (>= 0.2.0)

Làm theo `.claude/skills/obs-integration` (`obskit init-claude`). Phần nối trace:

```python
# FastAPI: middleware tự đọc header, mọi code trong request mang sẵn trace + run id
app.add_middleware(ObservabilityMiddleware, service_name="<tên service>")
```

- **Job** do request này sinh ra: gắn vào run bằng `worker.job(job_id, workflow_run_id=<run id>)`
  (lấy từ `current_context().workflow_run_id`).
- **Step bên trong service mình** (ví dụ các stage vimo-ai `IMAGE_MAPPING`, `TTS`, `VIDEO_RENDERING`):
  ```python
  run = tracker.attach("news-video", run_id)               # không phát WORKFLOW_STARTED
  with run.step("vimo:TTS", attempt=n, max_attempts=m):    # tên khác script/render/upload
      ...
  ```
  Tên step phải **khác** `script`, `render`, `upload` (của news-story) để không đụng step đó.
  Dùng tiền tố service, ví dụ `vimo:<STAGE>`, `yb:upload`. Retry là `attempt` của cùng step.
- Nếu chạy ngoài request (worker/queue): lưu `run_id` cùng message rồi dựng lại context bằng
  `use_context(trace_id=..., workflow_id="news-video", workflow_run_id=run_id)`
  (công thức trace id ở mục 1), hoặc đưa `traceparent` vào message.
- Gọi service khác: dùng `svn_obskit.integrations.httpx.client()` để giữ header.

## 4. Service không dùng Python (vimo-ai nếu là Node/TS, v.v.)

Không cần SDK để *nối trace*; cần ba việc:

1. **Đọc** header ở mục 2; giữ `trace_id` (từ `traceparent`), `x-obskit-workflow-run-id`, `x-correlation-id`.
2. **Truyền tiếp** đúng các header đó cho mọi lời gọi ra ngoài và ghi `trace_id`, `workflow_run_id`,
   `correlation_id` vào mỗi dòng log (JSON, trường cấp cao nhất) để tìm theo run.
3. (Tùy chọn) **báo job/step lên OBS** bằng REST, header `X-API-Key`:

   `POST /jobs` — một công việc có đầu cuối rõ ràng:
   ```json
   {"service_name": "vimo-ai", "environment": "production", "instance_id": "<cố định>",
    "external_job_id": "<id của bạn>", "status": "RUNNING|COMPLETED|FAILED",
    "worker_name": "<worker>", "workflow_run_key": "<run id>", "trace_id": "<trace id>",
    "error": {"message": "...", "type": "..."}}
   ```
   `POST /events/batch` — step của workflow, `{"events": [ ... ]}`, mỗi event:
   ```json
   {"event_id": "<uuid>", "event_type": "STEP_STARTED|STEP_COMPLETED|STEP_FAILED",
    "event_version": 1, "occurred_at": "<ISO8601 UTC>",
    "source": {"service_name": "...", "service_version": "...", "environment": "production",
               "instance_id": "...", "worker_id": null},
    "context": {"workflow_id": "news-video", "workflow_run_id": "<run id>", "trace_id": "<trace id>",
                "correlation_id": "<corr>", "step_id": "vimo:TTS",
                "step_attempt_id": "<run id>:vimo:TTS:<attempt>"},
    "data": {"step_name": "vimo:TTS", "attempt_number": 1,
             "error": {"message": "..."}, "will_retry": false}}
   ```
   Cấu hình service (`/services/register`, heartbeat) và hợp đồng đầy đủ: xem
   `.claude/skills/obs-integration/SKILL.md` và mã nguồn `svn_obskit/transport`, `workflow/events.py`.

Mỗi service cần `OBSKIT_INSTANCE_ID` **cố định** (không pid, không ngẫu nhiên) và API key riêng
từ nơi lưu secret, không đưa vào code hay commit.

## 4b. yb-integration (job upload YouTube)

Header có sẵn trên các call `publish`, `get_publication_job`, nudge. Gợi ý step:
`yb:upload` (attempt tăng mỗi lần yb thử lại), lỗi YouTube đưa vào `error.message`.
`job` của yb-integration (id số, ví dụ 936) nên được báo bằng `POST /jobs` với
`workflow_run_key = <run id>` để OBS nối Job → Workflow.

## 5. Kiểm tra đã nối được chưa

Lấy `run_id` của một video: `GET /story-intelligence/clusters/{cluster_id}/video` →
`video_generation_id`. Rồi (header `X-API-Key`):

```
GET https://obs.vimob.sbs/workflow-runs?workflow_id=news-video        # tìm run_key = run id
GET https://obs.vimob.sbs/workflow-runs/<id>                          # xem step + attempt
GET https://obs.vimob.sbs/jobs?external_job_id=<id job của bạn>       # job có workflow_run_id khác null
```

Đạt khi: step của service mình xuất hiện trong run, job của mình có `workflow_run_id`,
và log của mình tìm được theo `trace_id = 063ef96f…` (ví dụ ở mục 1).
Tra cứu nhanh một video trên YouTube về run: `GET /story-intelligence/video/lookup?youtube_video_id=<id>`
trả `cluster_id`, `vimo_project_id`, `yb_job_id`; từ cluster lấy `video_generation_id`.

## 6. Còn mở

- Nếu OBS từ chối event của run đã `FAILED` rồi retry, news-story sẽ bỏ `WORKFLOW_FAILED` và chỉ để step FAILED
  (xem `services/video_workflow_tracer.py`). Service khác không bị ảnh hưởng.
- `create_video_project` chưa mang run id (xem mục 2).

## 7. news-collection (đã tích hợp)

- Instance `news-collection-web`, health URL `https://vimob.sbs/health`.
- Luồng video thủ công trên dashboard (nguồn tin → vimo-ai → yb-integration) là workflow riêng:
  `workflow_id=source-item-video`, **run id = vimo project id**, trace id suy ra bằng cùng công thức ở mục 1
  (đầu vào là project id). Step `script`, `render`, `upload`; retry là attempt của cùng step.
- Request vào news-collection kèm `traceparent` / `x-obskit-*` thì nó tiếp tục đúng trace đó;
  lời gọi ra story-api, vimo-ai và yb-integration mang các header của run hiện tại.
- Worker `traffic-log-importer`: mỗi chu kỳ import là một job.
