from datetime import datetime, timezone
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class ScriptProject(BaseModel):
    model_config = ConfigDict(populate_by_name=True, arbitrary_types_allowed=True)
    id: Any | None = Field(default=None, alias="_id")
    project_id: str
    cluster_id: str
    fact_sheet_id: Any
    fact_sheet_revision: int
    format: str = "youtube_short"
    template_id: str = "short-news-v1"
    language: str = "vi"
    status: str = "draft"
    content: dict[str, Any] = Field(default_factory=dict)
    citations: list[dict[str, Any]] = Field(default_factory=list)
    validation: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
