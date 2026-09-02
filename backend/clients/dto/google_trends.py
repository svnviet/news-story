from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class GoogleTrendNewsItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str
    url: str
    source: str | None = None
    snippet: str = ""
    picture_url: str | None = None


class GoogleTrendItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    keyword: str = Field(min_length=1)
    geo: str = Field(min_length=2, max_length=2)
    approx_traffic: str | None = None
    approx_traffic_value: int = Field(default=0, ge=0)
    started_at: datetime
    picture_url: str | None = None
    picture_source: str | None = None
    news_items: list[GoogleTrendNewsItem] = Field(default_factory=list)
