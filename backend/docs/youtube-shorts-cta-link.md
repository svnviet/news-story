# YouTube Shorts CTA link

Status: Task 1 implemented, using LinkFlow shortlinks (Task 3's redirect,
superseded — see below) instead of the raw tagged URL. `utm_medium` capture
is already done in news-collection (`efb7110`).

## Task 1 — link back to Tin360 in auto-publish description

File: `pipeline/video/youtube_metadata.py::build_youtube_metadata` (now takes
an optional `cta_link` param) + `services/story_api_services.py`'s
`get_landing_url`/`build_youtube_cta_link` (builds the tagged landing URL from
the cluster's newest membership, then shortens it via `ShortlinkService`).
Wired into both upload paths: `pipeline/auto_publish/worker.py::_maybe_upload`
and `services/video_publish_service.py::upload`.

- Target: `news_landing.html` (existing funnel page, `noindex,follow`), not the
  canonical `/vn-vi/` SEO page.
- The CTA line sits in the description before the hashtag footer.
- Also surfaced on the dashboard's cluster detail page (`cluster_detail`'s
  `cta_link` field, `frontend/src/pages/ClusterDetail.tsx`) so an editor can
  see/copy it before the video is even uploaded.
- Requires `W3_URL` (public site domain) to be set in the deploying `.env` —
  `NewsCollectionClient` only builds a URL string from it, so an empty value
  silently produces a domain-less link. See tin360-stack's `.env.example`.

## Task 2 — pinned comment (optional secondary CTA)

Still not implemented. Blocked on: confirm whether yb-integration exposes a
"post comment on published video" endpoint. If yes, call it after publish
with the same link as Task 1. If no, skip — do not build a workaround.

## Task 3 — shortlink redirect (`/s/<code>`)

Superseded: implemented via LinkFlow (`clients/shortlink_client.py`,
`services/shortlink_service.py`, `repositories/shortlink_repository.py`) —
a third-party shortlink API (`SHORTLINK_SERVICE_URL`/`SHORTLINK_API_KEY`)
instead of a self-hosted `/s/<code>` redirect, so it didn't need to wait on
Tin360 owning a domain. `ShortlinkService.get_or_create` reuses one short
link per `(cluster_id, long_url)` and is called from
`StoryApiServices.build_youtube_cta_link`, which falls back to the plain
tagged URL if LinkFlow is unreachable or `SHORTLINK_API_KEY` is unset.

Not done: click analytics are whatever LinkFlow's own dashboard exposes --
nothing is pulled back into Tin360's own DB/dashboard yet.

## Not yet covered

news-collection's own manual-upload CTA link
(`web/app.py::_default_youtube_metadata`, a separate feature for individual
source articles rather than news-story clusters) still uses the plain tagged
URL, not a LinkFlow shortlink.

## Out of scope

On-screen link overlay in the video itself — that's vimo-ai's rendering, no
source access.
