import pytest
from api import auth
from fastapi import HTTPException

FILE_PATH = "/story-intelligence/clusters/c1/video/file"


class _Request:
    def __init__(self, method="GET", path="/story-intelligence/clusters", headers=None):
        self.method = method
        self.headers = headers or {}

        class _Url:
            pass

        self.url = _Url()
        self.url.path = path


def test_no_token_configured_means_no_check(monkeypatch):
    monkeypatch.setattr(auth.config, "STORY_API_TOKEN", "")
    auth.verify_token(_Request(), "")


def test_wrong_or_missing_token_is_rejected_when_configured(monkeypatch):
    monkeypatch.setattr(auth.config, "STORY_API_TOKEN", "s3cret")
    for sent in ("", "nope"):
        with pytest.raises(HTTPException) as exc:
            auth.verify_token(_Request(), sent)
        assert exc.value.status_code == 401
    auth.verify_token(_Request(), "s3cret")


UI = {"x-story-ui-proxy": "1"}


def test_ui_proxy_requests_skip_the_token_when_trusted(monkeypatch):
    monkeypatch.setattr(auth.config, "STORY_API_TOKEN", "s3cret")
    monkeypatch.setattr(auth.config, "STORY_API_TRUST_UI_PROXY", True)
    auth.verify_token(_Request("GET", headers=UI), "")
    for request in (
        _Request("POST", headers=UI),
        _Request("DELETE", headers=UI),
        _Request("GET", "/story-intelligence/export/clusters", headers=UI),
    ):
        with pytest.raises(HTTPException):
            auth.verify_token(request, "")
    auth.verify_token(_Request("POST", headers=UI), "s3cret")


def test_read_token_reads_but_never_writes(monkeypatch):
    monkeypatch.setattr(auth.config, "STORY_API_TOKEN", "s3cret")
    monkeypatch.setattr(auth.config, "STORY_API_READ_TOKEN", "r3ad")
    auth.verify_token(_Request("GET", "/story-intelligence/export/clusters"), "r3ad")
    for method in ("POST", "PUT", "PATCH", "DELETE"):
        with pytest.raises(HTTPException):
            auth.verify_token(_Request(method), "r3ad")


@pytest.mark.parametrize(
    "trusted, headers",
    [
        (False, UI),  # flag off
        (True, {}),  # no header (direct local caller)
        (True, {"x-story-ui-proxy": "yes"}),  # wrong value
    ],
)
def test_ui_proxy_bypass_needs_flag_and_header(monkeypatch, trusted, headers):
    monkeypatch.setattr(auth.config, "STORY_API_TOKEN", "s3cret")
    monkeypatch.setattr(auth.config, "STORY_API_TRUST_UI_PROXY", trusted)
    with pytest.raises(HTTPException) as exc:
        auth.verify_token(_Request("POST", headers=headers), "")
    assert exc.value.status_code == 401


def test_only_get_video_file_is_reachable_without_the_token(monkeypatch):
    monkeypatch.setattr(auth.config, "STORY_API_TOKEN", "s3cret")
    auth.verify_token(_Request("GET", FILE_PATH), "")
    auth.verify_token(
        _Request("GET", "/story-intelligence/clusters/c1/videos/v1/file"), ""
    )
    for request in (
        _Request("POST", "/story-intelligence/clusters/c1/videos/v1/file"),
        _Request("GET", "/story-intelligence/clusters/c1/videos/v1"),
        _Request("POST", FILE_PATH),
        _Request("GET", FILE_PATH + "/x"),
        _Request("GET", "/story-intelligence/clusters/c1/video/seo"),
    ):
        with pytest.raises(HTTPException):
            auth.verify_token(request, "")
