"""YouTube description and tags of a news-nlp-sports video, in the same
shape as the cluster uploads (pipeline/video/youtube_metadata.py).

The sports service writes the part about the match: the topic line, the
summary, a ``⚽ team - team | competition | date`` line and the topic
hashtags. What a cluster upload also carries -- the brand hashtag, the
channel blurb with the subscribe link and the sourcing/AI disclaimer -- is
added here, so every video on a channel ends the same way.
"""

from pipeline.video.youtube_metadata import (
    _DISCLAIMER,
    _MAX_DESCRIPTION_LENGTH,
    _MAX_TAG_LENGTH,
    MAX_TAGS_COST,
    _tag_join_cost,
    channel_blurb,
)

BRAND_HASHTAG = "#tin360"

# _DISCLAIMER's first line names press and legal texts as the source; the
# rest (illustrations, AI voice, no affiliation) holds for these videos too.
DISCLAIMER = "\n".join(
    [
        "📚 Nguồn thông tin: tổng hợp từ báo chí và dữ liệu bóng đá công khai. "
        "Nội dung phục vụ mục đích cập nhật – tổng hợp, không thay thế bài viết gốc.",
        *_DISCLAIMER.split("\n")[1:],
    ]
)


def _is_hashtag_line(paragraph: str) -> bool:
    words = paragraph.split()
    return bool(words) and all(word.startswith("#") and len(word) > 1 for word in words)


def build_description(description: str, channel_id: str | None = None) -> str:
    """``description`` from the sports service + brand hashtag (before
    ``#Shorts``, as the cluster uploads order them) + channel blurb +
    disclaimer. A body that would push it past YouTube's limit is cut at a
    paragraph boundary; the footer is never cut."""
    paragraphs = [p.strip() for p in (description or "").strip().split("\n\n") if p.strip()]
    hashtags = []
    if paragraphs and _is_hashtag_line(paragraphs[-1]):
        hashtags = paragraphs.pop().split()
    if BRAND_HASHTAG.casefold() not in {h.casefold() for h in hashtags}:
        position = next(
            (i for i, h in enumerate(hashtags) if h.casefold() == "#shorts"), len(hashtags)
        )
        hashtags.insert(position, BRAND_HASHTAG)
    footer = [" ".join(hashtags), channel_blurb(channel_id), DISCLAIMER]
    while paragraphs:
        text = "\n\n".join([*paragraphs, *footer])
        if len(text) <= _MAX_DESCRIPTION_LENGTH or len(paragraphs) == 1:
            return text
        paragraphs.pop()
    return "\n\n".join(footer)


def build_tags(tags: list[str] | None) -> list[str]:
    """The sports tags, in their order, without what the cluster uploads
    leave out: ``Shorts`` (a hashtag, not a tag), duplicates, tags over the
    per-tag length limit, and whatever would go past the combined-tags cap."""
    result, seen, cost = [], set(), 0
    for tag in tags or []:
        tag = tag.strip()
        key = tag.casefold()
        if not tag or key == "shorts" or key in seen or len(tag) > _MAX_TAG_LENGTH:
            continue
        if cost + _tag_join_cost(tag) > MAX_TAGS_COST:
            break
        seen.add(key)
        cost += _tag_join_cost(tag)
        result.append(tag)
    return result
