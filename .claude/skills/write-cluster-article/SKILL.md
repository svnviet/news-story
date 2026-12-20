---
name: write-cluster-article
description: Tin360 workflow for the original Vimob.sbs article (/news/<slug>) of a news cluster whose video is already published - work the rewrite queue, write in Vietnamese newsroom style, pass the originality gate, add images, save a draft and publish only after approval. Use when asked to write, rewrite or edit the article for a cluster or a source article, "viết bài cho cluster", "viết lại bài nguồn", to work the rewrite queue, or to publish or fix a draft on Vimob. The skill itself lives in the news-collection repo.
---

# Moved: the canonical skill lives in news-collection

Writing and publishing Vimob.sbs articles is done from the **news-collection** repo, which owns the storage, the originality
gate, `tools/article_cli.py` and the pages. The single source of truth (do not copy it back here - a second copy drifts):

- `C:\opt\news-collection\.claude\skills\write-cluster-article\SKILL.md` - the workflow
- `C:\opt\news-collection\.claude\skills\vietnamese-news-writer\SKILL.md` - the prose style it relies on
- `C:\opt\news-collection\.claude\skills\tin360-news-pipeline\SKILL.md` - what to work on next and the end-to-end order
  (pick -> write -> QA -> draft -> publish -> verify noindex gone -> link in)
- `C:\opt\news-collection\.claude\skills\cluster-article-qa\SKILL.md` - the independent QA review (run by a fresh subagent,
  once per article; the workflow's section 4b says when)

Read the first two files now and follow them; the QA skill is for the reviewer subagent. Run every command from `C:\opt\news-collection` (its `.venv`, its `.env`).

What stays in news-story: the data the workflow reads (clusters, fact sheets, published videos in the shared MongoDB, story-api
`/story-intelligence/clusters/<id>/video/...`) and the link builder `backend/clients/news_collection_client.py`.
