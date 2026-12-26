from clients import HttpServiceClient, SportsClient


class FakeSession:
    def __init__(self):
        self.calls = []

    def request(self, method, url, headers=None, timeout=None, **kwargs):
        self.calls.append((method, url, headers, kwargs))

        class Response:
            content = b"{}"

            def raise_for_status(self):
                pass

            def json(self):
                return {"items": []}

        return Response()


def make(api_key="k"):
    session = FakeSession()
    http = HttpServiceClient(
        "https://football.example",
        headers={"X-API-Key": api_key} if api_key else None,
        session=session,
    )
    return SportsClient("https://football.example", api_key, http=http), session


def test_list_stories_sends_key_and_drops_unset_filters():
    client, session = make()
    client.list_stories(validity="valid", limit=10)
    method, url, headers, kwargs = session.calls[0]
    assert (method, url) == ("GET", "https://football.example/stories")
    assert headers["X-API-Key"] == "k"
    assert kwargs["params"] == {"validity": "valid", "limit": 10, "offset": 0}


def test_story_routes():
    client, session = make()
    client.get_story("c1")
    client.get_factsheet("c1")
    client.current_release()
    assert [c[1] for c in session.calls] == [
        "https://football.example/stories/c1",
        "https://football.example/stories/c1/factsheet",
        "https://football.example/releases/current",
    ]


def test_no_key_means_no_header():
    session = FakeSession()
    SportsClient("https://football.example", "", http=None)  # builds, no header
    client, session = make(api_key="")
    client.health()
    assert "X-API-Key" not in (session.calls[0][2] or {})


def test_list_videos_sends_due_only_when_asked():
    client, session = make()
    client.list_videos(due=True, limit=10)
    client.list_videos(limit=10)
    assert session.calls[0][3]["params"]["due"] == "true"
    assert "due" not in session.calls[1][3]["params"]


def test_record_publication_puts_the_youtube_id():
    client, session = make()
    client.record_publication("v1", "yt1", "2026-12-12T00:00:00+00:00")
    client.record_publication("v2", "yt2")
    method, url, _, kwargs = session.calls[0]
    assert (method, url) == ("PUT", "https://football.example/videos/v1/publication")
    assert kwargs["json"] == {
        "youtube_video_id": "yt1",
        "published_at": "2026-12-12T00:00:00+00:00",
    }
    assert session.calls[1][3]["json"] == {"youtube_video_id": "yt2"}
