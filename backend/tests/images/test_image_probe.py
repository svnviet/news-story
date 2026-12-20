from datetime import datetime, timedelta, timezone

import mongomock
import pytest
import requests

from pipeline.images import ClusterImageCollector, ImageProbe
from pipeline.images.image_probe import BROKEN, OK, UNKNOWN, ProbeResult
from repositories import ClusterImageRepository

JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 2000
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 2000


class Resp:
    def __init__(self, code=200, body=b"", ctype="image/jpeg", url="https://cdn.example/a.jpg"):
        self.status_code, self.url = code, url
        self._body = body
        self.headers = {"Content-Type": ctype}

    def iter_content(self, n):
        for i in range(0, len(self._body), n):
            yield self._body[i : i + n]

    def close(self):
        pass


class Session:
    def __init__(self, *outcomes):
        self.outcomes, self.calls = list(outcomes), 0

    def get(self, url, **kw):
        self.calls += 1
        outcome = self.outcomes.pop(0) if len(self.outcomes) > 1 else self.outcomes[0]
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


def probe(*outcomes, **kw):
    return ImageProbe(Session(*outcomes), retry_delay=0, host_check=lambda h: True, **kw)


def test_good_image_is_ok():
    r = probe(Resp(206, JPEG)).check("https://cdn.example/a.jpg")
    assert (r.status, r.content_type) == (OK, "image/jpeg")


def test_not_found_and_forbidden_are_broken():
    assert probe(Resp(404)).check("https://x.example/a.jpg").reason == "http_404"
    assert probe(Resp(403)).check("https://x.example/a.jpg").status == BROKEN


def test_html_error_page_served_as_200_is_broken():
    r = probe(Resp(200, b"<html>" + b"x" * 2000, ctype="text/html")).check("https://x.example/a.jpg")
    assert (r.status, r.reason) == (BROKEN, "not_an_image")


def test_tracking_pixel_is_broken():
    r = probe(Resp(200, PNG[:100])).check("https://x.example/p.png")
    assert (r.status, r.reason) == (BROKEN, "too_small")


def test_timeout_and_5xx_are_unknown_after_retry():
    s = Session(requests.Timeout())
    r = ImageProbe(s, retry_delay=0, host_check=lambda h: True).check("https://x.example/a.jpg")
    assert r.status == UNKNOWN and s.calls == 2
    assert probe(Resp(503)).check("https://x.example/a.jpg").status == UNKNOWN


def test_transient_failure_then_success_is_ok():
    assert probe(Resp(503), Resp(200, PNG)).check("https://x.example/a.png").status == OK


def test_private_host_and_bad_scheme_are_refused():
    p = ImageProbe(Session(Resp(200, JPEG)), retry_delay=0)
    assert p.check("http://127.0.0.1/a.jpg").reason == "blocked_host"
    assert p.check("file:///etc/passwd").reason == "invalid_url"
    assert p.session.calls == 0


@pytest.fixture
def db():
    return mongomock.MongoClient().db


class FakeProbe:
    def __init__(self, verdicts):
        self.verdicts, self.asked = verdicts, []

    def check_many(self, urls):
        urls = list(urls)
        self.asked += urls
        return {u: self.verdicts.get(u, ProbeResult(OK, "", "image/jpeg", 5000)) for u in urls}


def collector(db, fake):
    return ClusterImageCollector(db, ClusterImageRepository(db), probe=fake)


def seed(db, srcs):
    db.source_snapshots.insert_one(
        {
            "source_item_id": "k1",
            "extracted_blocks": [{"type": "image", "src": s, "caption": f"cap {s}"} for s in srcs],
        }
    )
    return [{"_id": "i1", "source_item_key": "k1", "source_id": "s"}]


def test_collector_attaches_only_viewable_images(db):
    members = seed(db, ["https://a/1.jpg", "https://a/2.jpg", "https://a/3.jpg"])
    fake = FakeProbe({"https://a/2.jpg": ProbeResult(BROKEN, "http_404"), "https://a/3.jpg": ProbeResult(UNKNOWN, "Timeout")})
    hashes = collector(db, fake).collect_for_cluster("c1", members)
    rows = list(db.cluster_images.find({"cluster_id": "c1"}))
    assert [r["image_url"] for r in rows] == ["https://a/1.jpg"]
    assert rows[0]["fetch_status"] == OK and len(hashes) == 1


def test_image_that_went_bad_is_detached_but_unknown_keeps_it(db):
    members = seed(db, ["https://a/1.jpg", "https://a/2.jpg"])
    c = collector(db, FakeProbe({}))
    c.collect_for_cluster("c1", members)
    old = datetime.now(timezone.utc) - timedelta(days=30)
    db.cluster_images.update_many({}, {"$set": {"checked_at": old}})
    c.probe = FakeProbe({"https://a/1.jpg": ProbeResult(BROKEN, "http_404"), "https://a/2.jpg": ProbeResult(UNKNOWN, "Timeout")})
    c.collect_for_cluster("c1", members)
    assert [r["image_url"] for r in db.cluster_images.find({"cluster_id": "c1"})] == ["https://a/2.jpg"]


def test_recently_verified_image_is_not_downloaded_again(db):
    members = seed(db, ["https://a/1.jpg"])
    fake = FakeProbe({})
    c = collector(db, fake)
    c.collect_for_cluster("c1", members)
    c.collect_for_cluster("c1", members)
    assert fake.asked == ["https://a/1.jpg"]
