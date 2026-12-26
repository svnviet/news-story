"""Captions that travel with each image of a StoryPlan.

An image URL alone forces the video service to look at the picture (a vision
model) to know what it shows. The article already says it: every
`cluster_images` row carries the publisher's own caption ("Các bị can (từ trái
sang): Giả Thanh Vũ, ... - Ảnh: Công an cung cấp"). This module cleans that
caption into (caption, credit) so the service can match an image to a scene
from text alone and print the caption under the picture.

No model, no network: pure string handling."""

import re

MIN_CAPTION_CHARS = 8
MAX_CAPTION_CHARS = 200
MAX_CREDIT_CHARS = 80

# "... - Ảnh: QUANG THÁI", "(Ảnh: Công an cung cấp)", "Nguồn: TTXVN", "Ảnh minh họa".
_CREDIT = re.compile(
    r"""(?:^|[\s\-–—(\[])
        (?:ảnh|anh|photo|nguồn|nguon|clip|video)\s*(?:minh\s*họa\s*)?[:：]\s*
        (?P<who>[^)\]]+?)\s*[)\]]?\s*$""",
    re.IGNORECASE | re.VERBOSE,
)
_GENERIC = re.compile(
    r"^(ảnh|hình ảnh|hình|ảnh minh họa|minh họa|ảnh: .*|nguồn: .*)$", re.IGNORECASE
)
_SPACES = re.compile(r"\s+")


def split_caption(raw: str | None) -> tuple[str, str | None]:
    """(caption, credit). Credit is split off the end of the caption; either
    part may be empty ('' caption means the text carried no description)."""
    text = _SPACES.sub(" ", (raw or "").strip())
    credit = None
    match = _CREDIT.search(text)
    if match:
        credit = match.group("who").strip(" .,-–—")[:MAX_CREDIT_CHARS] or None
        text = text[: match.start()].strip(" .,-–—([")
    if len(text) < MIN_CAPTION_CHARS or _GENERIC.match(text):
        text = ""
    if len(text) > MAX_CAPTION_CHARS:
        text = text[: MAX_CAPTION_CHARS - 1].rsplit(" ", 1)[0].rstrip(" ,;:-") + "…"
    return text, credit


def build_image_entries(rows: list[dict]) -> list[dict]:
    """One source's `cluster_images` rows (already in position order) ->
    [{"url", "caption"?, "credit"?}]. Same URL twice is dropped, and so is a
    repeated caption on a different URL (the same photo re-hosted); the order
    of the first occurrences is kept, because `thumbnail_image_id` addresses
    an image as `<source_id>:<index>`."""
    entries, seen_urls, seen_captions = [], set(), set()
    for row in rows:
        url = row.get("image_url")
        if not url or url in seen_urls:
            continue
        caption, credit = split_caption(row.get("description"))
        key = caption.casefold()
        if caption and key in seen_captions:
            continue
        seen_urls.add(url)
        if caption:
            seen_captions.add(key)
        entry = {"url": url}
        if caption:
            entry["caption"] = caption
        if credit:
            entry["credit"] = credit
        entries.append(entry)
    return entries
