import hashlib

from domain.source_item import SourceItem


def build_fingerprint(item: SourceItem) -> str:
    title = item.title_enriched
    entities = title.entities if title else None
    parts = [
        title.normalized if title else item.title_raw.lower(),
        item.category_id or "",
        item.published_at.strftime("%Y%m%d%H"),
    ]
    if title:
        parts.extend(sorted(title.important_tokens))
    if entities:
        parts.extend(
            sorted(entities.people + entities.organizations + entities.locations)
        )
    return hashlib.sha256("|".join(parts).encode()).hexdigest()
