"""Reusable clients for outbound service-to-service calls."""

from .google_trends_client import GoogleTrendsClient
from .http_service_client import HttpServiceClient
from .news_collection_client import NewsCollectionClient
from .shortlink_client import ShortlinkClient
from .sports_client import SportsClient
from .thumbnail_client import ThumbnailClient, ThumbnailServiceError
from .vimo_client import VimoClient
from .youtube_integration_client import YouTubeIntegrationClient

__all__ = [
    "GoogleTrendsClient",
    "HttpServiceClient",
    "NewsCollectionClient",
    "ShortlinkClient",
    "SportsClient",
    "ThumbnailClient",
    "ThumbnailServiceError",
    "VimoClient",
    "YouTubeIntegrationClient",
]
