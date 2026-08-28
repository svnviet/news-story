# YouTube Shorts CTA link

Status: not implemented. `utm_medium` capture (item 2 below) is already done
in news-collection (`efb7110`).

## Task 1 — link back to Tin360 in auto-publish description

File: `pipeline/video/youtube_metadata.py::build_youtube_metadata`

Currently only lists external source URLs under "Nguồn:" — add a line linking
to the funnel page, using the same pattern as
`news-collection/web/app.py::_default_youtube_metadata`:

```
{W3_URL}/news/{source_item_key}?utm_source=youtube&utm_medium=shorts&utm_content={source_item_key}
```

- Target: `news_landing.html` (existing funnel page, `noindex,follow`), not the
  canonical `/vn-vi/` SEO page.
- Place the line in the description before the hashtag footer.
- `source_item_key` needs to be available on `job` (check `script_snapshot` /
  `story_plan_preview` for the field, or thread it through from the cluster doc
  if missing).

## Task 2 — pinned comment (optional secondary CTA)

Blocked on: confirm whether yb-integration exposes a "post comment on
published video" endpoint. If yes, call it after publish with the same link
as Task 1. If no, skip — do not build a workaround.

## Task 3 — shortlink redirect (`/s/<code>`)

Do not start until a real domain is set up (tracked separately). Then:

- New route on news-collection: `GET /s/<code>` → 301 to the stored full URL.
- Log the click (code, target, timestamp) to Mongo on redirect.
- Switch Task 1's description link to use the short URL once live.

## Out of scope

On-screen link overlay in the video itself — that's vimo-ai's rendering, no
source access.
