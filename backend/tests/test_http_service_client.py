from unittest.mock import Mock

import pytest
import requests
from clients import HttpServiceClient


def _response(*, content=b"{}", content_type="application/json", payload=None):
    response = Mock(spec=requests.Response)
    response.content = content
    response.headers = {"Content-Type": content_type}
    response.json.return_value = {} if payload is None else payload
    return response


def test_request_builds_url_merges_headers_and_applies_default_timeout():
    session = Mock(spec=requests.Session)
    response = _response(payload={"ok": True})
    session.request.return_value = response
    client = HttpServiceClient(
        "https://service.test/api/",
        timeout_seconds=12,
        headers={"Authorization": "Bearer token", "X-Shared": "default"},
        session=session,
    )

    result = client.request_json(
        "POST", "/v1/jobs", json={"name": "job"}, headers={"X-Shared": "request"}
    )

    assert result == {"ok": True}
    session.request.assert_called_once_with(
        "POST",
        "https://service.test/api/v1/jobs",
        headers={"Authorization": "Bearer token", "X-Shared": "request"},
        timeout=12,
        json={"name": "job"},
    )
    response.raise_for_status.assert_called_once_with()


def test_request_allows_per_call_timeout_override():
    session = Mock(spec=requests.Session)
    session.request.return_value = _response()
    client = HttpServiceClient(
        "https://service.test", timeout_seconds=30, session=session
    )

    client.request("GET", "/health", timeout=2)

    assert session.request.call_args.kwargs["timeout"] == 2


@pytest.mark.parametrize(
    ("content", "content_type"),
    [(b"", "application/json"), (b"accepted", "text/html; charset=utf-8")],
)
def test_optional_json_returns_none_for_empty_or_non_json_response(
    content, content_type
):
    session = Mock(spec=requests.Session)
    session.request.return_value = _response(content=content, content_type=content_type)
    client = HttpServiceClient("https://service.test", session=session)

    assert client.request_optional_json("POST", "/ops/run") is None


def test_requires_valid_configuration():
    with pytest.raises(ValueError, match="base_url"):
        HttpServiceClient("")
    with pytest.raises(ValueError, match="timeout_seconds"):
        HttpServiceClient("https://service.test", timeout_seconds=0)
