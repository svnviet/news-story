from datetime import datetime, timezone
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class EntitySet(BaseModel):
    people: list[str] = Field(default_factory=list)
    person_honorifics: dict[str, str] = Field(default_factory=dict)
    organizations: list[str] = Field(default_factory=list)
    locations: list[str] = Field(default_factory=list)
    numbers: list[str] = Field(default_factory=list)
    dates: list[str] = Field(default_factory=list)
    documents: list[str] = Field(default_factory=list)


class NormalizedText(BaseModel):
    original: str
    normalized: str
    ascii: str = ""
    tokens: list[str] = Field(default_factory=list)
    important_tokens: list[str] = Field(default_factory=list)
    entities: EntitySet = Field(default_factory=EntitySet)


class SourceItem(BaseModel):
    model_config = ConfigDict(populate_by_name=True, arbitrary_types_allowed=True)

    id: Any = Field(alias="_id")
    source_item_key: str | None = None
    source_id: str
    canonical_url: str
    title_raw: str
    summary_raw: str = ""
    content_text: str = ""
    category_id: str | None = None
    published_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    title_enriched: NormalizedText | None = None
    summary_enriched: NormalizedText | None = None
