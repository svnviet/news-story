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
