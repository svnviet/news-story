# vimo-ai integration notes

Running log of vimo-ai API changes relevant to this repo's clients
(`clients/vimo_client.py`) — entries are notes received from the vimo-ai
side, not necessarily changes already consumed here. Check each entry's
"action needed" line.

## 2026-08-29 — `71e367a`: image relevance verification before render

`IMAGE_ACQUISITION` now verifies each candidate image (local OCR
text-coverage pre-filter, then a Gemini relevance check against the scene's
headline/narration) before assigning it to a scene, logging every judgment
for future training data.

- `GET :id/media-plan` — each `MediaAsset` gains two optional fields:
  `relevanceScore` (0-1), `relevanceReason` (string). Non-breaking.
- Timing change: images are now available as soon as the script is
  awaiting approval (previously only after `POST :id/approve-script`). If a
  review UI wants to show images alongside the script, call
  `GET :id/media-plan` in parallel with `GET :id/script` up front instead
  of waiting for approval.
- **Action needed here: none.** Not yet consumed by this repo's
  `VimoClient`/`get_media_plan()` (see `clients/vimo_client.py`) since
  nothing here currently reads `relevanceScore`/`relevanceReason`.
- **Deployment status to production (`ai.vimob.sbs`) was not confirmed**
  as of this note — the OpenAPI spec doesn't type the media-plan response,
  and there's no version/build endpoint to check a deployed git SHA
  against. Verifying would require either direct server/SSH access to that
  host, or triggering a real (costed) video generation to inspect a fresh
  media-plan response.
