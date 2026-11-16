"""Small synchronous HTTP transport shared by outbound service clients.

Domain-specific clients should own endpoint paths and response schemas. This
class owns only cross-cutting transport behavior: URL construction, timeout,
default headers, HTTP error handling, and JSON response handling.
"""

from collections.abc import Mapping
from typing import Any

import requests


def _trace_headers() -> dict[str, str]:
    """traceparent + x-obskit-* of the active OBS context, so the service on
    the other side can continue the same trace and workflow run. Empty when
    svn-obskit is absent or no context is active (every call outside a job,
    workflow step or request)."""
    try:
        from svn_obskit import current_context
        from svn_obskit.core.correlation import inject_headers

        return inject_headers(current_context())
    except Exception:
        return {}


class HttpServiceClient:
    def __init__(
        self,
        base_url: str,
        *,
        timeout_seconds: float = 30,
        headers: Mapping[str, str] | None = None,
        session: requests.Session | None = None,
    ):
        if not base_url or not base_url.strip():
            raise ValueError("base_url is required")
        if timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be positive")
        self.base_url = base_url.rstrip("/")
        self.timeout_seconds = timeout_seconds
        self.headers = dict(headers or {})
        self.session = session or requests.Session()

    def request(self, method: str, path: str, **kwargs) -> requests.Response:
        request_headers = {
            **_trace_headers(),
            **self.headers,
            **kwargs.pop("headers", {}),
        }
        response = self.session.request(
            method,
            self._url(path),
            headers=request_headers or None,
            timeout=kwargs.pop("timeout", self.timeout_seconds),
            **kwargs,
        )
        response.raise_for_status()
        return response

    def request_json(self, method: str, path: str, **kwargs) -> Any:
        return self.request(method, path, **kwargs).json()

    def request_optional_json(self, method: str, path: str, **kwargs) -> Any | None:
        response = self.request(method, path, **kwargs)
        if (
            not response.content
            or "application/json"
            not in response.headers.get("Content-Type", "").casefold()
        ):
            return None
        return response.json()

    def _url(self, path: str) -> str:
        return f"{self.base_url}/{path.lstrip('/')}"
