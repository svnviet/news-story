"""Reusable clients for outbound service-to-service calls."""

from .http_service_client import HttpServiceClient
from .news_collection_client import NewsCollectionClient
from .vimo_client import VimoClient
from .youtube_integration_client import YouTubeIntegrationClient

__all__ = ["HttpServiceClient", "NewsCollectionClient", "VimoClient", "YouTubeIntegrationClient"]
