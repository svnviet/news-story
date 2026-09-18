from unittest.mock import Mock

from clients import VimoClient, YouTubeIntegrationClient
from clients.http_service_client import HttpServiceClient


def test_get_tts_settings_caches_across_calls():
    http = Mock(spec=HttpServiceClient)
    http.request_json.return_value = {
        "provider": "google",
        "voice": "vi-VN-Wavenet-A",
        "speaking_rate": 1.0,
    }
    client = VimoClient("https://vimo.test", http=http)

    first = client.get_tts_settings()
    second = client.get_tts_settings()

    assert (
        first
        == second
        == {"provider": "google", "voice": "vi-VN-Wavenet-A", "speaking_rate": 1.0}
    )
    http.request_json.assert_called_once_with("GET", "/v1/media/tts-settings")


def test_get_tts_settings_refetches_after_cache_expires():
    http = Mock(spec=HttpServiceClient)
    http.request_json.return_value = {"speaking_rate": 1.0}
    client = VimoClient("https://vimo.test", http=http)

    client.get_tts_settings()
    client._tts_settings_cached_at -= VimoClient.TTS_SETTINGS_CACHE_SECONDS + 1
    client.get_tts_settings()

    assert http.request_json.call_count == 2


def test_estimate_narration_seconds_passes_word_count_uncached():
    http = Mock(spec=HttpServiceClient)
    http.request_optional_json.return_value = {
        "speaking_rate": 1.0,
        "estimated_seconds": 100,
    }
    client = VimoClient("https://vimo.test", http=http)

    result = client.estimate_narration_seconds(250)

    assert result == {"speaking_rate": 1.0, "estimated_seconds": 100}
    http.request_optional_json.assert_called_once_with(
        "GET", "/v1/media/tts-settings", params={"words": 250}
    )


def test_vimo_client_creates_project_with_deterministic_idempotency_key():
    http = Mock(spec=HttpServiceClient)
    http.request_json.return_value = {
        "video_project_id": "project-1",
        "status": "RECEIVED",
    }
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
            "facts": [
                {
                    "fact_id": "f1",
                    "statement": "Một sự kiện.",
                    "source_ids": ["s1"],
                    "certainty": "confirmed",
                }
            ],
            "sources": [
                {
                    "source_id": "s1",
                    "article_url": "https://example.test",
                    "title": "Tin",
                    "image_urls": [],
                }
            ],
            "editorial_profile": {
                "tone": "neutral",
                "style": "television_news",
                "sentence_style": "short",
                "target_wpm": 140,
            },
        }
    }

    result = client.create_video_project(
        request, idempotency_key="story-intelligence:cluster-1:v1"
    )

    assert result == {"video_project_id": "project-1", "status": "RECEIVED"}
    http.request_json.assert_called_once_with(
        "POST",
        "/v1/video-projects",
        json={
            **request,
            "output_profile": "youtube_shorts_60s",
            "voice_profile": "vi_news_default",
        },
        headers={"Idempotency-Key": "story-intelligence:cluster-1:v1"},
    )


def test_get_video_project_accepts_fields_vimo_ai_added_without_a_version_bump():
    """Regression for 2026-09-18: vimo-ai started including output_profile/
    resolution_auto_detect/source_duration_seconds on GET
    /video-projects/:id without warning -- StrictDto's extra="forbid" made
    every poll of an in-flight generation raise ValidationError instead of
    the usual "still rendering" no-op, silently stalling every active
    auto-publish slot (caught via a manual end-to-end test against the real
    project, not a report)."""
    http = Mock(spec=HttpServiceClient)
    http.request_json.return_value = {
        "video_project_id": "project-1",
        "story_plan_id": "story-1",
        "story_plan_version": 1,
        "status": "RENDERING",
        "current_stage": "VIDEO_RENDERING",
        "failure_code": None,
        "failure_message": None,
        "script_approved": True,
        "created_at": "2026-09-18T00:00:00Z",
        "updated_at": "2026-09-18T00:05:00Z",
        "completed_at": None,
        "stage_runs": [],
        "output_profile": "youtube_landscape_long@1920x1080x30",
        "resolution_auto_detect": True,
        "source_duration_seconds": None,
    }
    client = VimoClient("https://vimo.test", http=http)

    project = client.get_video_project("project-1")

    assert project["status"] == "RENDERING"
    assert project["output_profile"] == "youtube_landscape_long@1920x1080x30"


def test_youtube_client_returns_only_active_channels_from_active_accounts():
    http = Mock(spec=HttpServiceClient)
    http.request_json.side_effect = [
        [
            {"account_id": "active", "is_active": True},
            {"account_id": "disabled", "is_active": False},
        ],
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


def test_vimo_client_render_assemble_uses_the_mockable_scene_image_dto():
    http = Mock(spec=HttpServiceClient)
    http.request_json.return_value = {
        "video_project_id": "project-1",
        "status": "MEDIA_PROCESSING",
        "script_approved": True,
    }
    client = VimoClient("https://vimo.test", http=http)

    result = client.render_assemble(
        "project-1",
        {
            "script_version": 3,
            "scene_images": [
                {"scene_id": "scene_01", "image_url": "https://images.test/a.jpg"}
            ],
        },
        idempotency_key="render-1",
    )

    assert result["status"] == "MEDIA_PROCESSING"
    http.request_json.assert_called_once_with(
        "POST",
        "/v1/video-projects/project-1/render-assemble",
        json={
            "script_version": 3,
            "scene_images": [
                {"scene_id": "scene_01", "image_url": "https://images.test/a.jpg"}
            ],
        },
        headers={"Idempotency-Key": "render-1"},
    )


def test_vimo_poll_returns_when_script_is_waiting_for_human_approval():
    client = VimoClient("https://vimo.test")
    client.get_video_project = Mock(
        return_value={
            "video_project_id": "project-1",
            "status": "SCRIPT_READY",
            "script_approved": False,
        }
    )
    on_update = Mock()

    result = client.poll_video_project("project-1", on_update)

    assert result["status"] == "SCRIPT_READY"
    on_update.assert_called_once_with(result)
