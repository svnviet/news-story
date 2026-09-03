import re


class SnapshotService:
    def __init__(self, db):
        self.snapshots = db.source_snapshots

    def get(self, item: dict):
        """Read sync output without triggering network or snapshot writes."""
        return self.snapshots.find_one({"source_item_id": item.get("source_item_key")})

    @staticmethod
    def clean_text(snapshot: dict | None) -> str:
        if not snapshot:
            return ""
        if snapshot.get("text_content"):
            text = snapshot["text_content"]
        else:
            parts = []
            for block in snapshot.get("extracted_blocks", []):
                if block.get("type") != "text":
                    continue
                block_text = re.sub(r"<[^>]+>", " ", str(block.get("content", "")))
                block_text = re.sub(r"\s+", " ", block_text).strip()
                if block_text:
                    parts.append(block_text)
            text = "\n".join(parts)
        return SnapshotService._strip_image_captions(text, snapshot)

    @staticmethod
    def _strip_image_captions(text: str, snapshot: dict) -> str:
        """Photo captions ("Chủ tịch Quốc hội... (Ảnh: Media Quốc hội)") land
        inline in text_content the same way a real body sentence does --
        news-collection's DOM-order extraction has no way to tell a
        <figcaption> apart from a paragraph once it's flattened to text.
        extracted_blocks (type "image") already carries each caption
        separately -- see pipeline/images/collector.py, which uses it as
        `description` so captions still feed image selection -- so strip
        those exact strings out here rather than losing them or leaving
        them to pollute fact extraction as invented "facts"."""
        captions = {
            re.sub(r"\s+", " ", block["caption"]).strip()
            for block in snapshot.get("extracted_blocks", [])
            if block.get("type") == "image" and block.get("caption")
        }
        # Normalize whitespace per line first (not across the whole text --
        # that would collapse paragraph breaks) so a caption matches
        # regardless of exactly how many spaces/tabs surround it inline.
        lines = [re.sub(r"[ \t]+", " ", line).strip() for line in text.split("\n")]
        text = "\n".join(lines)
        for caption in captions:
            if caption:
                text = text.replace(caption, "")
        lines = [line.strip() for line in text.split("\n") if line.strip()]
        return "\n".join(lines)
