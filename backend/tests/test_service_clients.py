from unittest.mock import Mock

from clients import VimoClient, YouTubeIntegrationClient
from clients.http_service_client import HttpServiceClient


def test_vimo_client_creates_project_with_deterministic_idempotency_key():
    http = Mock(spec=HttpServiceClient)
    http.request_json.return_value = {"video_project_id": "project-1", "status": "RECEIVED"}
    client = VimoClient("https://vimo.test", http=http)
    request = {
        "story_plan": {
            "story_plan_id": "cluster-1",
            "story_plan_version": 1,
            "language": "vi-VN",
            "category": "general",
            "event_type": "story-cluster",
            "headline": "Tin mới",
            "target_duration_seconds": 30,
            "facts": [{"fact_id": "f1", "statement": "Một sự kiện.", "source_ids": ["s1"], "certainty": "confirmed"}],
            "sources": [{"source_id": "s1", "article_url": "https://example.test", "title": "Tin", "image_urls": []}],
            "editorial_profile": {"tone": "neutral", "style": "television_news", "sentence_style": "short", "target_wpm": 140},
        }
    }

    result = client.create_video_project(request, idempotency_key="story-intelligence:cluster-1:v1")

    assert result == {"video_project_id": "project-1", "status": "RECEIVED"}
    http.request_json.assert_called_once_with(
        "POST",
        "/v1/video-projects",
        json={**request, "output_profile": "youtube_shorts_60s", "voice_profile": "vi_news_default"},
        headers={"Idempotency-Key": "story-intelligence:cluster-1:v1"},
    )


def test_youtube_client_returns_only_active_channels_from_active_accounts():
    http = Mock(spec=HttpServiceClient)
    http.request_json.side_effect = [
        [{"account_id": "active", "is_active": True}, {"account_id": "disabled", "is_active": False}],
        [
            {"channel_id": "channel-1", "title": "News", "is_active": True},
            {"channel_id": "channel-2", "title": "Old", "is_active": False},
        ],
    ]
    client = YouTubeIntegrationClient("https://youtube.test", http=http)

    assert client.list_active_channels() == [
        {"channel_id": "channel-1", "title": "News", "account_id": "active"}
    ]


def test_vimo_client_approves_script_with_required_idempotency_key():
    http = Mock(spec=HttpServiceClient)
    http.request_json.return_value = {
        "video_project_id": "project-1",
        "status": "SCRIPT_READY",
        "script_approved": True,
    }
    client = VimoClient("https://vimo.test", http=http)

    result = client.approve_script("project-1", idempotency_key="approve-1")

    assert result["script_approved"] is True
    http.request_json.assert_called_once_with(
        "POST",
        "/v1/video-projects/project-1/approve-script",
        headers={"Idempotency-Key": "approve-1"},
    )


def test_vimo_poll_returns_when_script_is_waiting_for_human_approval():
    client = VimoClient("https://vimo.test")
    client.get_video_project = Mock(
        return_value={"video_project_id": "project-1", "status": "SCRIPT_READY", "script_approved": False}
    )
    on_update = Mock()

    result = client.poll_video_project("project-1", on_update)

    assert result["status"] == "SCRIPT_READY"
    on_update.assert_called_once_with(result)
