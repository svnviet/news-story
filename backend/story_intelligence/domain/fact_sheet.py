from datetime import datetime, timezone
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class Fact(BaseModel):
    fact_id: str
    subject: str = ""
    predicate: str = ""
    value: str = ""
    normalized_value: str = ""
    sentence: str
    citation_source_item_ids: list[Any] = Field(default_factory=list)
    independent_source_count: int = 1
    confidence: float = 0.6
    status: str = "single_source"


class FactSheet(BaseModel):
    model_config = ConfigDict(populate_by_name=True, arbitrary_types_allowed=True)
    id: Any | None = Field(default=None, alias="_id")
    cluster_id: str
    revision: int
    status: str = "draft"
    event: dict[str, Any]
    confirmed_facts: list[Fact] = Field(default_factory=list)
    single_source_facts: list[Fact] = Field(default_factory=list)
    conflicting_facts: list[dict[str, Any]] = Field(default_factory=list)
    unknowns: list[dict[str, str]] = Field(default_factory=list)
    timeline: list[dict[str, Any]] = Field(default_factory=list)
    source_summary: list[dict[str, Any]] = Field(default_factory=list)
    content_hash: str = ""
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
