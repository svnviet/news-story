import pytest
from api import auth
from fastapi import HTTPException

FILE_PATH = "/story-intelligence/clusters/c1/video/file"


class _Request:
    def __init__(self, method="GET", path="/story-intelligence/clusters"):
        self.method = method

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


def test_only_get_video_file_is_reachable_without_the_token(monkeypatch):
    monkeypatch.setattr(auth.config, "STORY_API_TOKEN", "s3cret")
    auth.verify_token(_Request("GET", FILE_PATH), "")
    for request in (
        _Request("POST", FILE_PATH),
        _Request("GET", FILE_PATH + "/x"),
        _Request("GET", "/story-intelligence/clusters/c1/video/seo"),
    ):
        with pytest.raises(HTTPException):
            auth.verify_token(request, "")
