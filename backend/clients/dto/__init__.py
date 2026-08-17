"""DTO contracts used by outbound service clients."""

from .vimo import (
    CreateVideoProjectRequest,
    CreateVideoProjectResponse,
    VideoProjectOutput,
    VideoProjectStatus,
)

__all__ = [
    "CreateVideoProjectRequest",
    "CreateVideoProjectResponse",
    "VideoProjectOutput",
    "VideoProjectStatus",
]
