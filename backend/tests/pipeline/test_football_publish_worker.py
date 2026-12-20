"""pipeline/football_publish/worker.py: sync + upload of news-nlp-sports videos."""

from datetime import datetime, timezone

import mongomock
import pytest
from pipeline.football_publish import FootballPublishWorker, PublishNowRefused

NOW = datetime(2026, 12, 11, 12, 0, tzinfo=timezone.utc)


def _video(vid, publish_at):
    return {
        "schedule": {"publish_at": publish_at, "state": "DUE", "publish_status": "UNPUBLISHED"},
        "video_project_id": vid,
        "item_id": f"item-{vid}",
        "cluster_id": f"cluster-{vid}",
        "completed_at": "2026-12-11T00:00:00Z",
        "obs": {"run_id": f"run-{vid}", "trace_id": "t", "correlation_id": "c"},
    }


class FakeSports:
    def __init__(self, videos, next_upload_at=None):
        self.videos = videos
        self.next_upload_at = next_upload_at
        self.due = None
        self.recorded = []
        self.fail_record = False
        self.publish_status = "UNPUBLISHED"

    def list_videos(self, *, due=None, limit=50, offset=0, **_):
        self.due = due
        return {
            "total": len(self.videos),
            "next_upload_at": self.next_upload_at,
            "items": self.videos[offset : offset + limit],
        }

    def record_publication(self, vid, youtube_video_id, published_at=None):
        if self.fail_record:
            raise RuntimeError("sports down")
        self.recorded.append((vid, youtube_video_id, published_at))

    def get_video(self, vid):
        return {
            "video_project_id": vid,
            "item_id": f"item-{vid}",
            "cluster_id": f"cluster-{vid}",
            "schedule": {"publish_status": self.publish_status},
            "file": {"sha256": "abc", "size_bytes": 1000, "duration_seconds": 45.0},
            "publish": {
                "title": f"title {vid}",
                "description": "desc",
                "tags": ["bóng đá"],
                "category_id": "17",
                "language": "vi",
                "made_for_kids": False,
                "thumbnail_url": None,
            },
        }


class FakeYouTube:
    TERMINAL_STATUSES = {"PUBLISHED"}
    FAILED_STATUSES = {"UPLOAD_FAILED"}

    def __init__(self):
        self.published = []
        self.status = "UPLOADING"
        self.fail_publish = False

    def publish(self, cluster_id, video_id, title, file_url, checksum, size, duration, **kw):
        if self.fail_publish:
            raise RuntimeError("yb down")
        self.published.append((video_id, title, file_url, checksum, size, kw))
        return f"job-{video_id}"

    def nudge_status_check(self, job_id):
        pass

    def nudge_upload_worker(self, job_id):
        pass

    def get_publication_job(self, job_id):
        return {
            "id": job_id,
            "status": self.status,
            "published_video": {"youtube_video_id": "yt1", "youtube_url": "https://youtu.be/yt1"},
        }


def _schedule(db, **kw):
    db.auto_publish_schedules.insert_one(
        {
            "schedule_id": "schedule_fb",
            "source": "football",
            "enabled": True,
            "channel_id": "ch1",
            "platform": "youtube",
            "created_at": NOW,
            **kw,
        }
    )


def _worker(videos, next_upload_at=None, schedule=True, **kw):
    db = mongomock.MongoClient().db
    if schedule:
        _schedule(db)
    sports, yt = FakeSports(videos, next_upload_at), FakeYouTube()
    worker = FootballPublishWorker(sports, yt, db, public_url="http://story/", **kw)
    return worker, sports, yt, db


def test_uploads_earliest_publish_at_first_one_per_tick_and_passes_sports_metadata():
    worker, sports, yt, db = _worker(
        [_video("new", "2026-12-11T10:00:00Z"), _video("old", "2026-12-11T08:00:00Z")]
    )
    counters = worker.run(now=NOW)
    assert counters["uploads_started"] == 1
    video_id, title, file_url, checksum, size, kw = yt.published[0]
    assert video_id == "old" and title == "title old"
    assert file_url == "http://story/story-intelligence/football/videos/old/file"
    assert (checksum, size) == ("abc", 1000)
    assert kw["category_id"] == "17" and kw["channel_id"] == "ch1" and kw["tags"] == ["bóng đá"]
    assert kw["language"] == "vi" and kw["made_for_kids"] is False
    assert "#tin360" in kw["description"] and "@" not in kw["tags"]  # footer added by metadata.py
    row = db.football_video_publications.find_one({"video_generation_id": "old"})
    assert row["status"] == "uploading" and row["obs"]["run_id"] == "run-old"
    # same fields as cluster_publications
    assert row["platform"] == "youtube" and row["destination_id"] == "ch1"
    assert row["schedule_id"] == "schedule_fb"
    assert row["upload_job_id"] == "job-old" and row["attempts"] == 1
    assert row["publication_id"].startswith("publication_")


def test_only_due_videos_are_asked_for():
    worker, sports, *_ = _worker([])
    worker.run(now=NOW)
    assert sports.due is True


def test_published_upload_is_reported_to_sports_and_only_once():
    worker, sports, yt, db = _worker([_video("a", "2026-12-11T08:00:00Z")])
    worker.run(now=NOW)
    yt.status = "PUBLISHED"
    worker.run(now=NOW)
    worker.run(now=NOW)
    assert len(sports.recorded) == 1
    assert sports.recorded[0][:2] == ("a", "yt1") and sports.recorded[0][2]
    row = db.football_video_publications.find_one({"video_generation_id": "a"})
    assert row["sports_notified_at"] is not None


def test_failed_report_to_sports_is_retried_next_tick():
    worker, sports, yt, _ = _worker([_video("a", "2026-12-11T08:00:00Z")])
    worker.run(now=NOW)
    yt.status = "PUBLISHED"
    sports.fail_record = True
    assert worker.run(now=NOW)["errors"] == 1
    sports.fail_record = False
    worker.run(now=NOW)
    assert [r[0] for r in sports.recorded] == ["a"]


def test_next_scan_is_timed_to_next_upload_at():
    worker, *_ = _worker([], next_upload_at="2026-12-11T13:00:00Z")
    worker.run(now=NOW)  # NOW is 12:00 UTC, nothing due, nothing in flight
    wait = lambda **kw: worker.seconds_until_next_scan(
        now=NOW, busy_seconds=300, idle_max_seconds=kw.get("idle", 7200)
    )
    assert wait() == 3601
    assert wait(idle=900) == 900  # a rescheduled video is not missed for long


def test_next_scan_without_pending_videos_waits_the_idle_maximum():
    worker, *_ = _worker([])
    worker.run(now=NOW)
    assert worker.seconds_until_next_scan(now=NOW, busy_seconds=300, idle_max_seconds=900) == 900


def test_next_scan_is_soon_while_an_upload_is_in_flight():
    worker, *_ = _worker([_video("a", "2026-12-11T08:00:00Z")], next_upload_at="2026-12-12T00:00:00Z")
    worker.run(now=NOW)
    assert worker.seconds_until_next_scan(now=NOW, busy_seconds=300, idle_max_seconds=900) == 300


def test_tracked_video_is_never_uploaded_twice():
    worker, _, yt, _ = _worker([_video("a", "2026-12-11T08:00:00Z")])
    worker.run(now=NOW)
    worker.run(now=NOW)
    assert len(yt.published) == 1


def test_upload_is_closed_as_published_with_youtube_url():
    worker, _, yt, db = _worker([_video("a", "2026-12-11T08:00:00Z")])
    worker.run(now=NOW)
    yt.status = "PUBLISHED"
    counters = worker.run(now=NOW)
    assert counters["published"] == 1
    row = db.football_video_publications.find_one({"video_generation_id": "a"})
    assert row["status"] == "published" and row["public_url"] == "https://youtu.be/yt1"


def test_failed_start_is_recorded_and_not_retried():
    worker, _, yt, db = _worker([_video("a", "2026-12-11T08:00:00Z")])
    yt.fail_publish = True
    assert worker.run(now=NOW)["errors"] == 1
    yt.fail_publish = False
    worker.run(now=NOW)
    assert yt.published == []
    row = db.football_video_publications.find_one({"video_generation_id": "a"})
    assert row["status"] == "failed" and "yb down" in row["last_error"]


def test_failed_upload_job_marks_row_failed():
    worker, _, yt, db = _worker([_video("a", "2026-12-11T08:00:00Z")])
    worker.run(now=NOW)
    yt.status = "UPLOAD_FAILED"
    assert worker.run(now=NOW)["failed"] == 1
    assert db.football_video_publications.find_one({"video_generation_id": "a"})["status"] == "failed"


def test_nothing_is_uploaded_without_an_enabled_football_schedule():
    worker, sports, yt, _ = _worker([_video("a", "2026-12-11T08:00:00Z")], schedule=False)
    counters = worker.run(now=NOW)
    assert counters["uploads_started"] == 0 and yt.published == []
    assert sports.due is None  # the sports service is not even scanned
    assert worker.seconds_until_next_scan(now=NOW, busy_seconds=300, idle_max_seconds=900) == 900


def test_disabled_or_news_schedule_does_not_count():
    for fields in ({"enabled": False}, {"source": "news"}, {"channel_id": ""}):
        worker, db = None, mongomock.MongoClient().db
        _schedule(db, **fields)
        yt = FakeYouTube()
        worker = FootballPublishWorker(
            FakeSports([_video("a", "2026-12-11T08:00:00Z")]), yt, db, public_url="http://story/"
        )
        worker.run(now=NOW)
        assert yt.published == [], fields


def test_in_flight_upload_is_still_closed_after_the_schedule_is_switched_off():
    worker, _, yt, db = _worker([_video("a", "2026-12-11T08:00:00Z")])
    worker.run(now=NOW)
    db.auto_publish_schedules.update_one({}, {"$set": {"enabled": False}})
    yt.status = "PUBLISHED"
    assert worker.run(now=NOW)["published"] == 1


def test_publish_now_uploads_a_video_that_is_not_due_yet_and_tracks_it():
    worker, sports, yt, db = _worker([], next_upload_at="2026-12-13T11:00:00Z")
    result = worker.publish_now("early")
    assert result == {"status": "uploading", "last_error": None}
    assert yt.published[0][0] == "early" and "#tin360" in yt.published[0][5]["description"]
    yt.status = "PUBLISHED"
    worker.run(now=NOW)  # the normal loop closes it and tells sports
    assert sports.recorded[0][:2] == ("early", "yt1")


def test_publish_now_refuses_twice_a_published_video_and_a_missing_schedule():
    worker, sports, yt, _ = _worker([])
    worker.publish_now("v")
    with pytest.raises(PublishNowRefused):
        worker.publish_now("v")
    sports.publish_status = "PUBLISHED"
    with pytest.raises(PublishNowRefused):
        worker.publish_now("other")
    nobody, *_ = _worker([], schedule=False)
    with pytest.raises(PublishNowRefused):
        nobody.publish_now("v")


def test_a_video_is_not_uploaded_before_its_publish_at_minute_and_wakes_exactly_then():
    worker, sports, yt, db = _worker([_video("soon", "2026-12-11T12:01:00Z")])
    assert worker.run(now=NOW.replace(second=59))["uploads_started"] == 0
    assert worker.next_upload_at == datetime(2026, 12, 11, 12, 1, tzinfo=timezone.utc)
    assert worker.run(now=NOW.replace(minute=1, second=0))["uploads_started"] == 1


def test_an_expired_video_still_goes_out_and_the_next_scan_follows_the_channel_gap():
    worker, sports, yt, db = _worker(
        [_video("a", "2026-12-01T08:00:00Z"), _video("b", "2026-12-02T08:00:00Z")]
    )
    assert worker.run(now=NOW)["uploads_started"] == 1
    assert worker.run(now=NOW.replace(minute=10))["uploads_started"] == 0  # inside the gap
    assert worker.next_upload_at is not None and worker.next_upload_at > NOW.replace(minute=10)
