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
            return snapshot["text_content"]
        parts = []
        for block in snapshot.get("extracted_blocks", []):
            if block.get("type") != "text":
                continue
            text = re.sub(r"<[^>]+>", " ", str(block.get("content", "")))
            text = re.sub(r"\s+", " ", text).strip()
            if text:
                parts.append(text)
        return "\n".join(parts)
