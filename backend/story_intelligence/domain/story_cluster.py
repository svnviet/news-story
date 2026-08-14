from datetime import datetime, timezone
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from .source_item import EntitySet


class Trend(BaseModel):
    score: float = 0
    level: str = "normal"
    components: dict[str, float] = Field(default_factory=dict)
    score_version: str = "trend-v1"
    computed_at: datetime | None = None
    previous_score: float = 0
    score_change: float = 0


class StoryCluster(BaseModel):
    model_config = ConfigDict(populate_by_name=True, arbitrary_types_allowed=True)

    id: Any | None = Field(default=None, alias="_id")
    cluster_id: str
    canonical_title: str
    category_id: str | None = None
    status: str = "developing"
    source_count: int = 0
    article_count: int = 0
    representative_item_id: Any
    entities: EntitySet = Field(default_factory=EntitySet)
    keywords: list[str] = Field(default_factory=list)
    candidate_tokens: list[str] = Field(default_factory=list)
    first_published_at: datetime
    last_activity_at: datetime
    trend: Trend = Field(default_factory=Trend)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
