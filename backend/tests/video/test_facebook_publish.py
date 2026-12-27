import threading
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException

from api.routes_auto_publish import ScheduleRequest
from clients.facebook_reel_client import FacebookReelClient
from clients.youtube_integration_client import YouTubeIntegrationClient
from pipeline.auto_publish.worker import AutoPublishWorker
from services.facebook_publish_service import FacebookPublishService
from services.video_errors import PublicationAlreadyExists, VideoNotReady

VERTICAL = {"duration_seconds": 45, "width": 1080, "height": 1920, "fps": 30,
            "video_codec": "avc1", "has_audio": True}
JOB = {"video_status": "READY", "status": "PUBLISHED", "video_generation_id": "video_1",
       "vimo_project_id": "p1", "video_checksum": "c", "video_file_size": 10,
       "duration_seconds": 45,
       "script_snapshot": {"video_title": "Tiêu đề", "scenes": [{"headline": "Ý chính"}]}}


def service(video=VERTICAL, job=JOB):
    pipeline = MagicMock()
    pipeline.video_jobs.get.return_value = job
    pipeline.clusters.get.return_value = {"entities": {}}
    pipeline.build_youtube_cta_link.return_value = "https://t/x"
    publications, client = MagicMock(), MagicMock()
    publications.reserve.side_effect = lambda *a, **k: {"publication_id": "pub", "destination_id": k["destination_id"]}
    result = FacebookPublishService(pipeline, publications, client, probe=lambda url: (video, 10))
    result._start = lambda target: target()
    result.poll_interval_seconds = 0
    return result, publications, client


def test_reel_is_posted_and_recorded_without_touching_youtube_state():
    svc, publications, client = service()
    client.create_job.return_value = 7
    client.get_job.return_value = {
        "status": "PUBLISHED",
        "published_video": {"external_post_id": "9", "public_url": "https://fb/reel/9"},
    }
    svc.upload("c1")
    sent = client.create_job.call_args.kwargs
    assert (sent["channel_id"], sent["video_key"]) == ("fb-tin360", "video_1")
    assert "Chi tiết: https://t/x" in sent["description"] and "#Tin360" in sent["description"]
    assert "#Shorts" not in sent["description"] and "youtube" not in sent["description"]
    publications.mark_published.assert_called_once_with(
        "pub", external_post_id="9", public_url="https://fb/reel/9"
    )
    assert not svc.jobs.mark_uploading.called and not svc.jobs.mark_published.called


def test_video_failing_qa_is_never_sent():
    svc, publications, client = service(video={**VERTICAL, "width": 1920, "height": 1080})
    with pytest.raises(VideoNotReady, match="not 9:16"):
        svc.upload("c1")
    assert not publications.reserve.called and not client.create_job.called


def test_second_request_is_rejected():
    svc, publications, client = service()
    publications.reserve.side_effect = None
    publications.reserve.return_value = None
    with pytest.raises(PublicationAlreadyExists):
        svc.upload("c1")
    assert not client.create_job.called


def test_unreachable_status_leaves_the_row_uploading():
    svc, publications, client = service()
    svc.poll_timeout_seconds = 0.05
    client.get_job.side_effect = OSError("down")
    svc.poll("pub", 7)
    assert not publications.mark_failed.called and not publications.mark_published.called


def test_client_stops_on_failed_validation():
    http = MagicMock()
    http.request_json.side_effect = [
        {"status": "DRAFT"},
        {"validation_result": {"passed": False, "errors": ["duplicate title"]}},
    ]
    with pytest.raises(RuntimeError, match="duplicate title"):
        FacebookReelClient("http://yb", http=http).submit(7)
    assert not http.request_optional_json.called


def test_facebook_channels_are_not_offered_for_youtube():
    http = MagicMock()
    http.request_json.side_effect = [
        [{"account_id": "a", "is_active": True}],
        [{"channel_id": "@y", "platform": "youtube", "is_active": True},
         {"channel_id": "fb-tin360", "platform": "facebook", "is_active": True}],
    ]
    channels = YouTubeIntegrationClient("http://yb", http=http).list_active_channels()
    assert [c["channel_id"] for c in channels] == ["@y"]


def slot_worker(svc, publications):
    worker = AutoPublishWorker.__new__(AutoPublishWorker)
    worker.facebook, worker.publications, worker.slots = svc, publications, MagicMock()
    return worker


def test_scheduled_slot_posts_and_completes():
    svc, publications, client = service()
    publications.reserve.side_effect = None
    publications.reserve.return_value = {"publication_id": "pub", "destination_id": "fb-tin360"}
    client.create_job.return_value = 7
    client.get_job.return_value = {"status": "PUBLISHED", "published_video": {"public_url": "u"}}
    worker = slot_worker(svc, publications)
    counters = {"uploads_started": 0, "published": 0}
    slot = {"_id": 1, "cluster_id": "c1", "platform": "facebook", "channel_id": "fb-tin360",
            "schedule_id": "s", "schedule_item_id": "i"}
    worker._upload_facebook(slot, counters, threading.Lock())
    assert publications.reserve.call_args.kwargs["schedule_id"] == "s"
    worker.slots.update.assert_called_with(1, {"upload_job_id": 7})
    worker._check_upload(
        {**slot, "upload_job_id": 7, "publication_id": "pub"}, counters, threading.Lock()
    )
    worker.slots.update.assert_called_with(1, {"status": "published", "public_url": "u"})
    assert counters == {"uploads_started": 1, "published": 1}
    assert not svc.jobs.mark_uploading.called


def test_slot_with_a_landscape_video_fails_without_posting():
    svc, publications, client = service(video={**VERTICAL, "width": 1920, "height": 1080})
    worker = slot_worker(svc, publications)
    with pytest.raises(VideoNotReady):
        worker._upload_facebook({"_id": 1, "cluster_id": "c1"}, {}, threading.Lock())
    assert worker.slots.update.call_args.args[1]["status"] == "failed"
    assert not client.create_job.called


def test_facebook_schedule_only_takes_reel_templates():
    for template in ("short-news", "short-news-45s"):
        ScheduleRequest(platform="facebook", channel_id="fb-tin360",
                        items=[{"time": "08:00", "template_id": template}]).validate_items()
    for bad in ("legal-long", "qna-news"):
        with pytest.raises(HTTPException):
            ScheduleRequest(platform="facebook", channel_id="fb-tin360",
                            items=[{"time": "08:00", "template_id": bad}]).validate_items()
    with pytest.raises(HTTPException):
        ScheduleRequest(platform="tiktok").validate_items()
