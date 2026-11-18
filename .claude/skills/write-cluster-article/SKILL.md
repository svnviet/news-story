---
name: write-cluster-article
description: Also rewrites single source articles (queue mode) so /news/<slug> becomes an indexable original page. Write the Vimob.sbs article (/news/<slug>) that matches a cluster's PUBLISHED video and goes beyond it - same story, same facts, more depth - authored by this Claude session and saved through news-collection's cluster-articles API. Use after a cluster's video is published, or when asked to write/edit the article for a cluster.
---

# Write the cluster article that matches the published video

The article is the video's text companion on Vimob.sbs. The video is the hook (the 45 s to 30 min
the viewer already saw); the article is the **same story with more**: every fact the video used, plus
the facts the video had no time for, plus context. You write it yourself in this session - never call an
external LLM service. Publishing goes through news-collection (`C:\opt\news-collection`, `web/cluster_articles.py`).

## 1. Gather (read-only)
Header `X-Story-Api-Token` from `$STORY_API_TOKEN`; never echo or commit it. Base `/story-intelligence`.
- `GET /clusters/{id}/video` - confirm the video is **published** (YouTube URL, title). No published video -> stop, or write a `draft` and say so.
- `GET /clusters/{id}/video/script` - what the video actually narrated (scenes, `fact_refs`).
- `GET /clusters/{id}/video/seo` - the video's title/description/tags (reuse its keywords).
- `GET /curation/clusters/{id}/facts` - the full fact sheet: facts (confirmed / single_source), timeline, conflicts, unknowns.
  For a curated long story also read `GET /curation/stories/{id}` (chapters + scenes).

## 2. Correspondence with the video (must hold)
- **Same story, same angle**: the article title and lede answer the question the video title promises; never contradict a claim the video made. If the video said something the fact sheet does not support, flag it to the user instead of repeating it.
- **Every fact the video used appears in the article**, with the same figures, names, dates and attribution.
- **Mirror the video's order** in the main sections (one `<h2>` per video chapter / group of scenes) so a viewer can find the part they watched. For a long story, use the chapter titles.
- **Embed/link the video**: first screen links to the YouTube video ("Xem video tóm tắt"); add the timestamp per section when chapters exist (`?t=NNNs`).
- Same keywords as the video's SEO tags in the title/meta description/headings.

## 3. Go beyond the video (the reason the article exists)
Target 900-1,800 words for a short video, 2,500-4,000 for a long story. Add, in this order of value:
1. **Facts the video skipped** (unused facts in the fact sheet) - group under "Chi tiết chưa có trong video".
2. **Timeline** - dated events as a list (from fact sheet `timeline`/`event_time`).
3. **Numbers in one place** - key figures as a short list.
4. **Context / background** - why it matters, earlier related events. Keep to what the facts or well-known public record support; mark general knowledge as such, and keep it under ~15% of the text.
5. **Open questions** - the sheet's `unknowns` and conflicting facts, stated as uncertainty ("hiện chưa rõ…", "hai nguồn đưa số liệu khác nhau: …").
6. **FAQ** (3-5) built from what a searcher would ask; answers only from facts.
7. **Nguồn tham khảo** - `source_links` of the outlets in the cluster (name + URL).

## 4. Fact and writing rules
- Use ONLY facts from the fact sheet (+ clearly-marked general knowledge). Never invent a number, quote, date or source; never turn `single_source` into a definitive claim - attribute it ("theo …"). People not convicted: "bị đề nghị truy tố / bị cáo buộc".
- Do not copy outlet text; write in your own words, with attribution. Quotes: short, attributed.
- Same AI-tell cleanup as `long-story-script-quality` section 3; written (not spoken) register, paragraphs <= 4 sentences, one idea each.
- Title <= 60 chars, `description` (meta) <= 155 chars; both specific, no clickbait the body doesn't pay off.
- `body_html` uses only `h2 h3 p ul ol li blockquote strong em a br figure figcaption img` (the server strips the rest). No `<h1>` (the page renders the title).

## 5. Publish / edit - local CLI (default, no token)
This session runs on the same host as news-collection, so write straight to MongoDB through the same service
classes the site uses (same validation, HTML sanitizing, originality gate). No HTTP, no API token; credentials come
from `C:\opt\news-collection\.env` and are never printed. Write the payload JSON to the scratchpad, then:

```
cd C:\opt\news-collection
.venv\Scripts\python.exe tools\article_cli.py put cluster <slug> <payload.json>     # create/update (draft)
.venv\Scripts\python.exe tools\article_cli.py patch cluster <slug> <payload.json>   # partial edit
.venv\Scripts\python.exe tools\article_cli.py publish cluster <slug>                # only after user approval
.venv\Scripts\python.exe tools\article_cli.py get|list cluster [<slug>]
```
- Payload: `{title, description, body_html, keywords, category, image_url, cluster_id, source_links:[{name,url}], status:"draft"}`.
- Slug = readable title slug, no hash/id: `gia-vang-hom-nay-sjc-tang-manh`.
- Show the user the draft first; run `publish` only after they approve. Edits later: `patch` changed fields (`revision`, `updated_at` feed sitemap/`dateModified`).
- Video republished or fact sheet revised -> re-run this skill and `patch` so the article still matches.
- Data changes are live immediately (the site reads Mongo); no restart needed for content. The HTTP API (`/api/...`, Bearer token) stays disabled unless `CLUSTER_ARTICLE_API_TOKEN` is set - not needed.

## 6. Checklist before publishing
- [ ] Video is published and linked; sections follow its order
- [ ] Each video fact present; no contradiction with the video
- [ ] >= 3 elements from section 3 the video lacks (timeline, skipped facts, FAQ...)
- [ ] Every claim traceable to a fact id; single_source attributed; unknowns stated
- [ ] Title/description lengths, slug readable, `cluster_id` set, sources listed

## 7. Mode B - rewrite a source article (`/news/<slug>` landing -> original page)
Each slug in a published video's description points at `/news/<slug>`, which today is a noindex copy of a
source article. A published rewrite replaces it with an original, indexable page (no noindex, self canonical,
in the sitemap). Same rules as above (sections 4, 6); work the queue, video-first.

1. `tools\article_cli.py queue --limit 5` -> `[{slug, title, source_id, source_url, youtube_url, source_text}]`
   (only articles behind a PUBLISHED video, not yet rewritten). Redirect output to a scratchpad file; read it as UTF-8.
2. Also pull the cluster fact sheet (section 1) so the rewrite adds context the single source lacks.
3. Write a NEW article, not a paraphrase: restructure, lead with what the viewer of the video cares about,
   add timeline / other outlets' angle / unknowns (section 3). Credit "Theo <nguồn>" and put the original in `source_links`.
4. `tools\article_cli.py put source <slug> <payload.json>` with `{title, description, body_html, keywords, category, cluster_id, source_links, fact_texts}`
   (draft). `fact_texts` = the exact fact sentences you relied on (numbers must appear there or in the source).
5. Read `originality` in the output: need `words >= 250`, `overlap <= 0.20` (5-word shingles shared with the source),
   `unverified_numbers == []`. `publish` prints `REFUSED: originality gate failed` until it passes - rewrite, do not pad.
6. Show the draft to the user; only after approval run `publish source <slug>`. Never auto-publish.
