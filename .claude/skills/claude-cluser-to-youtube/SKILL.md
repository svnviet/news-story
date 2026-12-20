---
name: claude-cluser-to-youtube
description: End-to-end workflow for one on-demand news video about a hot topic - the recent gold market (giá vàng, SJC, vàng thế giới) or the Triển lãm Quốc phòng quốc tế Việt Nam (Hà Nội) - find the clusters, merge them with cluster groups, check the fact sheet, send it to vimo-ai (preview, create, approve script), fix SEO and thumbnail, then upload to the Tin360 YouTube channel (@tin-360-pr). Use when asked to "tạo tin về vàng", "làm video tin vàng", "gom tin vàng gửi vimo-ai upload youtube", "đăng tin triển lãm quốc phòng lên tin360-pr", or to publish a fresh hot-topic video.
---

# News video: cluster -> gather -> vimo-ai -> YouTube (gold, defence expo)

Goal: ONE video about the latest gold situation, built from the existing gold
clusters. The pipeline already clusters articles that `news-collection` hands off,
so "tạo cluster" here means: pick one **target cluster** and **merge** the other
recent gold clusters into it. There is no endpoint that creates a cluster from
scratch, and none that attaches a single article by hand.

Base URL `http://127.0.0.1:8003` (`STORY_API_PUBLIC_URL`). Header
`X-Story-Api-Token`: take the value from `backend/.env` (`STORY_API_TOKEN`); the shell env
var of the same name can be stale and gives 401. Never echo, log or commit it. Use the
scratchpad for temp files, not the repo (on Windows write to the scratchpad path, not `/tmp`,
and run python with `-X utf8` so Vietnamese prints).

Worked end to end for the gold topic on 2026-11-27: 6 clusters -> 1 cluster (87 facts),
10 chosen facts, ~54 s video, published on the Tin360 channel. And for the Triển lãm Quốc
phòng topic on 2026-12-12: 8 clusters -> 1 group cluster (268 facts), 94 chosen facts,
`extended-news`, 254 s video, published on `@tin-360-pr`. For another topic, swap the
search terms in step 1 and the topic-specific checks in step 3.

Code: `story_video.py` next to this file (stdlib, `python -X utf8`) has one function per
step: `find_clusters`, `find_items`, `list_proposed_groups`, `group_clusters`, `add_to_group`,
`facts`, `preview`, `create`, `wait_status`, `script`, `approve_script`, `set_seo`,
`image_candidates`, `set_thumbnail`, `channel`, `recent_channel_uploads`, `upload`. CLI:
`story_video.py find "triển lãm quốc phòng" 2`, `... item Hải quân hiện đại`, `... channel`.
Keep each command short (<~5 min): a long wait loop was killed once when the machine ran
low on memory; re-poll with another short call.

## 0. Preconditions
- story-api (8003), vimo-ai (`VIMO_AI_URL`, default 8000) and yb-integration
  (default 8002) must be up. Check with `GET /story-intelligence/youtube-channels`:
  it also lists the active channels you can upload to.
- Uploading to YouTube is outward-facing and hard to undo. **Ask the user to confirm
  the title, the channel and "đăng công khai?" before step 6.** Run steps 1-5
  without asking.

## 1. Find the gold clusters
`GET /story-intelligence/curation/clusters?q=vàng&since_days=3&sort=recent&limit=100`
(add `exclude_published=true` so a story that already has a video is not redone).
`q` matches **unaccented** text only: `q=vàng` and `q=giá vàng` return 0, use
`q=vang`, `q=SJC`, `q=gold` and union the ids. `q=vang` also hits "âm vang", "rượu vang".
Keep only clusters about the **gold price/market**. Drop: vàng mã, vàng trong
trang sức cưới, "Vàng" as a person/place name, football "huy chương vàng", gold
robberies and smuggling (a different story). Show the user the shortlist
(id, title, article_count, source_count, last activity) and why each one was dropped.

**More reliable search (use this, `q` can return 0 for words that exist):**
`find_clusters("triển lãm quốc phòng", since_days=2)` scans recent clusters (paged with
`next_after`) and filters the **accented** title/keywords client-side, most sources first.
**Is a given article in?** `find_items("<accented title words>")` searches raw articles
(`/story-intelligence/source-items/search`, accented title regex; unaccented text finds
nothing) and returns each one's cluster; `cluster_id` None = in no cluster yet. Articles
from vnexpress, CAND, VOV, Tuổi Trẻ are crawled (shared DB with news-collection): do not
conclude "not crawled" from an empty cluster search (2026-12-12 mistake).
Look at the facts of a big cluster before choosing it: a 26-article single-source cluster
held video captions, ticket info and APEC items, not a story.

## 2. Pick a target and merge ("tạo cluster")
**Use cluster groups, not `/merge`** (the UI is `/news-story/cluster-groups?status=proposed`):
`list_proposed_groups()` first (the worker may already have one); otherwise
`group_clusters(seed_id, [other_ids])` = propose -> add members -> approve, which returns the
**materialized cluster id** (`group_...`) to use for facts/preview/create. The matcher may add
members of its own (check `members`); a fresh cluster has no fact sheet and makes approve 409
(`group_clusters` requests it and waits). A group already materialized can still grow:
`add_to_group(gid, ids)` re-materializes it in place and silently drops clusters sitting in
another active group. `POST /story-clusters/{id}/merge` below is not cleanly reversible and
auto mode blocked it; keep it as a fallback only.
- Target = the cluster with the most sources among the clusters from the last 1-3 days.
  Prefer one that is still `developing`/`active`, not `closed`.
- Merge only clusters about the **same recent period** (same price move / same
  session). Mixing a month-old record high with today's drop gives a script with no
  through-line. If the clusters are really different angles (domestic SJC vs world
  spot vs policy), keep the main angle and leave the others out.
- For each other cluster: `POST /story-clusters/{source_id}/merge` with
  `{"target_cluster_id": "<target>"}`. The source becomes `merged` and its articles
  move to the target. **Merging is not cleanly reversible** -- say which ids you
  merged in your report.
- Rebuild the fact sheet: `POST /story-clusters/{target}/fact-sheet` (202, async).
  Wait until `GET /story-intelligence/curation/clusters/{target}/facts` shows the
  merged facts (poll every ~10 s, give up after ~3 min and report).

## 3. Check the facts before spending a render
Read `GET .../clusters/{target}/facts`. Gold has traps, see `find-long-story-cluster`
section 4 for the general ones. Specific to gold:
- **Units and sides**: lượng vs chỉ vs ounce, USD/oz vs VND/lượng, giá mua vào vs bán ra.
  Never mix them in one sentence. Recompute the spread (bán - mua) before trusting it.
- **Timestamps**: a gold price is only true at a time. Every price you narrate needs its
  date/hour; drop prices older than the main session.
- **Sources disagree** (SJC vs PNJ vs DOJI vs world spot): state each with attribution
  or skip.
- Forecasts ("dự báo vàng lên 3.000 USD") are the analyst's opinion, write them as
  "theo ... dự báo", never as fact. No investment advice ("nên mua", "nên bán").
- Need >= ~8 distinct confirmed facts with at least 2 sources for the main move;
  fewer than that -> stop and tell the user, do not pad with general knowledge.

Topic **Triển lãm Quốc phòng quốc tế Việt Nam (Hà Nội)**, specific traps:
- Exact dates/venue (10-13/12/2026, sân bay Gia Lâm), names/ranks of officials, numbers of
  countries/exhibitors/equipment: attribute to the organiser or speaker. Figures conflict
  across articles (371 vs 318 exhibitors, 200,000 visitors vs 180,000 registered): leave
  both out or attribute each, do not mix.
- A figure like "tự chủ 95%" is the general's statement (Thiếu tướng Nguyễn Hồng Sơn, Tổng
  cục Công nghiệp quốc phòng), not verified: write "theo ...", and a question in the thumbnail.
- No speculation about military capability or purchases; neutral tone, no opinion on defence
  policy. Several videos on one expo are fine if they are **different angles** (opening,
  new weapons, foreign delegations, deals); same-angle clusters go in one group.
- Drop off-angle members the matcher added (e.g. quân khuyển show) by not selecting their facts.

## 4. Send to vimo-ai
1. `POST /story-intelligence/clusters/{target}/video/preview` with
   `{"template_id": "short-news"}` (the default). Builds the StoryPlan DRAFT only. A
   409 means "not enough content for this template": add sources or choose another
   template, do not force it. **Length**: `short-news` is <= 30 s; `long-news` has
   per-section item caps so it cannot pass ~112 s however many facts you pick (409 "chỉ đủ
   nội dung ... chưa đạt tối thiểu 180s"); for 3+ minutes use **`extended-news`** (no item
   cap): 94 selected facts from an 8-cluster group gave a 184 s script / 254 s video.
   Conflicting numbers among facts are left out of `selected_fact_ids`.
2. Review the plan. The auto-pick mixes old and new days and off-topic facts (oil, Bitcoin),
   so choose the facts yourself: resend with `selected_fact_ids` using the `fact_id`s from
   `.../curation/clusters/{target}/facts` (include/exclude only, sentence text is not
   editable). Keep one time window, drop facts whose numbers conflict (e.g. "+140" vs "+216").
   The plan `headline` still comes from the cluster title and can be stale.
3. `POST .../video/create` submits to vimo-ai and starts polling in the background.
4. Poll `GET .../video` until `status` is `SCRIPT_READY` (every ~15 s).
5. Read the generated script `GET .../video/script` and check it against the facts
   (numbers, units, attribution, no advice). The script wording is vimo-ai's, so a
   wrong one means choose different facts and `create` again, not edit it.
6. `POST .../video/approve-script` -> `GENERATING`. Poll until `VIDEO_READY`.
   `VIDEO_FAILED` -> `POST .../video/retry` once; a missing/corrupt file ->
   `POST .../video/rebuild`. Two failures in a row -> stop and report, no loop.
7. Watch the file: `GET .../video/file` (or the Video page in the UI) and check the
   length, voice-over and that the images match the story.

Images: optional manual pick via `.../video/images/candidates`, `/images/search`,
`PUT /images/selection`, then `POST /video/render-assemble`. Skip unless the
automatic images are clearly wrong (e.g. wedding jewellery for a price drop).

## 5. SEO and thumbnail
`GET .../video/seo`. If the title is weak, `PUT .../video/seo` with a title <= 70 chars
in Vietnamese: lead with the news and the date, e.g. "Giá vàng hôm nay 27/11: SJC giảm ...".
Description lists the sources; tags: giá vàng, vàng SJC, vàng thế giới. No claim in
the title that the facts do not support (no "sập", "đột biến" unless a source says so).
Thumbnail text: `PUT .../video/thumbnail` only if the default is wrong.
**Always look at the thumbnail before upload** (`GET .../video/thumbnail`, download
`thumbnail_url` and view it). vimo-ai's default is `script.thumbnail_text` on the first
article's photo; for the expo it was a portrait with "THIẾU TƯỚNG SƠN CHO BIẾT HƠN 500 SẢN
PHẨM", a quote line with no hook. Replace it: `set_thumbnail(id, "<hook, <= ~30 chars; a
question if the claim is a statement>", <url>)` with `<url>` from `image_candidates(id)[n]["url"]`
(read the `description`, view the photo; a hardware/event shot beats a portrait; the
service adds the presenter and the TIN360 bar). On a published video the PUT also pushes to
YouTube (`youtube.thumbnail_status: SET`). Auto SEO also needs a look: its tags can be cut
words ("Bộ Tư", "Trường Trung") and its first description line may state a claim as fact.
**Check the PUT response** (`effective.title` must be your title) and stop if it errored:
do not chain straight into the upload. On 2026-11-27 the PUT failed unnoticed and the video
went up with the auto title. If that happens after upload, fix it with
`PATCH .../video/seo/youtube` (edits the live video).

## 6. Upload to YouTube (confirm first)
Channel for Tin360: `@tin-360-pr` (`channel()`; the other channels are `@tin360-chinh-sach`
and `@tin360tt`; match by exact `channel_id`, "tin360" matches all three).
**1-hour rule**: the channel keeps >= 1 h between uploads (`AUTO_PUBLISH_MIN_UPLOAD_INTERVAL_SECONDS`
= 3600, to avoid quota/abuse flags). Check `recent_channel_uploads()` for the last
`published` slot; the manual upload route does not enforce it. If it is closer than 1 h, ask
the user: wait, or upload now (their call, they may override). Pending auto slots (ready,
waiting for their time) will be pushed back by 1 h after a manual upload.
Show the user: title, description, channel, thumbnail, video length. After approval:
`POST .../video/upload-youtube` with `{"channel_id": "<id from youtube-channels>", "platform": "youtube"}`
-> `UPLOADING`. Poll `GET .../video` until `PUBLISHED` and report the YouTube URL
(`UPLOAD_FAILED` -> re-send `upload-youtube` once, then report). Do not upload twice
for the same cluster.

## 7. Report
Short summary: target cluster id, which clusters were merged in, number of facts used,
video length, YouTube URL, and anything you dropped or doubted.

## Not in scope
- Writing the Vimob.sbs article for the cluster: use `write-cluster-article`.
- A 30+ minute story: use `find-long-story-cluster` and `long-story-script-quality`.
- A recurring daily gold video: that is an auto-publish schedule
  (`/story-intelligence/auto-publish/schedules`), not this one-off workflow.
