from unittest.mock import Mock

import requests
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


def _fact(**overrides):
    return {
        "fact_id": "f1",
        "fact_type": "main_event",
        "statement": "Một sự kiện.",
        "certainty": "confirmed",
        **overrides,
    }


def _minimal_story_plan(**overrides):
    plan = {
        "story_plan_id": "cluster-1",
        "story_plan_version": 1,
        "language": "vi-VN",
        "category": "general",
        "headline": "Tin mới",
        "target_duration_seconds": 600,
        "facts": [_fact()],
        "image_sources": [{"source_id": "s1", "image_urls": ["https://example.test/a.jpg"]}],
    }
    plan.update(overrides)
    return plan


def test_vimo_client_creates_project_with_deterministic_idempotency_key():
    http = Mock(spec=HttpServiceClient)
    http.request_json.return_value = {
        "video_project_id": "project-1",
        "status": "RECEIVED",
    }
    client = VimoClient("https://vimo.test", http=http)
    request = {"story_plan": _minimal_story_plan(target_duration_seconds=30)}

    result = client.create_video_project(
        request, idempotency_key="story-intelligence:cluster-1:v1"
    )

    assert result == {"video_project_id": "project-1", "status": "RECEIVED"}
    http.request_json.assert_called_once_with(
        "POST",
        "/v1/video-projects",
        json=request,
        headers={"Idempotency-Key": "story-intelligence:cluster-1:v1"},
    )


def test_estimate_story_plan_posts_to_the_estimate_endpoint():
    http = Mock(spec=HttpServiceClient)
    http.request_json.return_value = {
        "feasible": True,
        "expected_word_count": 1500,
        "achievable_word_count": 1800,
        "achievable_duration_seconds": 720,
        "shortfall_seconds": None,
    }
    client = VimoClient("https://vimo.test", http=http)

    result = client.estimate_story_plan(_minimal_story_plan())

    assert result["feasible"] is True
    assert result["achievable_duration_seconds"] == 720
    http.request_json.assert_called_once_with(
        "POST", "/v1/story-plans/estimate", json=_minimal_story_plan()
    )


def test_estimate_story_plan_surfaces_a_feasible_false_shortfall():
    http = Mock(spec=HttpServiceClient)
    http.request_json.return_value = {
        "feasible": False,
        "expected_word_count": 2250,
        "achievable_word_count": 900,
        "achievable_duration_seconds": 360,
        "shortfall_seconds": 540,
    }
    client = VimoClient("https://vimo.test", http=http)

    result = client.estimate_story_plan(_minimal_story_plan())

    assert result["feasible"] is False
    assert result["shortfall_seconds"] == 540


def test_story_plan_accepts_every_fact_type_and_an_empty_image_pool():
    http = Mock(spec=HttpServiceClient)
    http.request_json.return_value = {"video_project_id": "project-1", "status": "RECEIVED"}
    client = VimoClient("https://vimo.test", http=http)
    fact_types = [
        "main_event", "key_detail", "explanation", "timeline",
        "question", "conflict", "unknown",
    ]
    plan = _minimal_story_plan(
        facts=[_fact(fact_id=f"f{i}", fact_type=t) for i, t in enumerate(fact_types)],
        image_sources=[],
    )

    client.create_video_project(
        {"story_plan": plan}, idempotency_key="story-intelligence:cluster-1:v1"
    )

    sent = http.request_json.call_args.kwargs["json"]["story_plan"]
    assert [f["fact_type"] for f in sent["facts"]] == fact_types


def test_story_plan_rejects_fields_vimo_ai_no_longer_takes():
    """Removed from the contract: vimo-ai's strict schema 400s on them, so the
    DTO must refuse to build a request that still carries one."""
    legacy_overrides = [
        {"hook": {"instruction": "Nêu ngay diễn biến chính"}},
        {"event_type": "story-cluster"},
        {"editorial_profile": {"article_type": "breaking_news"}},
        {"narrative_template": {"template_id": "t", "sections": []}},
        {"facts": [_fact(source_ids=["s1"])]},
        {"facts": [_fact(fact_type="qa_answer")]},
        {"image_sources": [{"source_id": "s1", "image_urls": [], "title": "x"}]},
    ]
    for override in legacy_overrides:
        http = Mock(spec=HttpServiceClient)
        client = VimoClient("https://vimo.test", http=http)
        try:
            client.create_video_project(
                {"story_plan": _minimal_story_plan(**override)},
                idempotency_key="story-intelligence:cluster-1:v1",
            )
        except Exception:
            pass
        else:
            raise AssertionError(f"Expected {override} to be rejected")
        http.request_json.assert_not_called()


def test_story_plan_upgrades_a_stored_draft_in_the_old_shape():
    http = Mock(spec=HttpServiceClient)
    http.request_json.return_value = {"video_project_id": "project-1", "status": "RECEIVED"}
    client = VimoClient("https://vimo.test", http=http)
    old = {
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
            {"source_id": "s1", "article_url": "https://x", "title": "Tin", "image_urls": []}
        ],
        "editorial_profile": {"article_type": "standard_report"},
    }

    client.create_video_project({"story_plan": old}, idempotency_key="k")

    sent = http.request_json.call_args.kwargs["json"]["story_plan"]
    assert sent["facts"] == [
        {
            "fact_id": "f1",
            "fact_type": "key_detail",
            "statement": "Một sự kiện.",
            "certainty": "confirmed",
        }
    ]
    assert sent["image_sources"] == [{"source_id": "s1", "image_urls": []}]
    assert "event_type" not in sent and "editorial_profile" not in sent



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


def test_poll_publication_job_renudges_the_upload_worker_while_job_is_ready():
    """Regression for 2026-10-21: worker.py::_check_upload already re-nudges
    the upload worker every tick while a job sits at READY (a job can lose
    yb-integration's strict-FIFO claim to an older due job and otherwise
    never get another turn), but this blocking poller -- used by
    VideoPublishService._poll_upload for manual/retry uploads outside the
    auto-publish schedule -- had no equivalent safety net and would just
    time out. It must call nudge_upload_worker (POST /ops/jobs/{id}/run)
    every iteration the job is still READY."""
    http = Mock(spec=HttpServiceClient)
    http.request_json.side_effect = [
        {"status": "READY"},
        {"status": "PUBLISHED"},
    ]
    client = YouTubeIntegrationClient(
        "https://youtube.test", http=http, poll_interval_seconds=0
    )

    updates = []
    result = client.poll_publication_job("job-1", updates.append)

    assert result == {"status": "PUBLISHED"}
    assert [u["status"] for u in updates] == ["READY", "PUBLISHED"]
    run_calls = [
        call
        for call in http.request_optional_json.call_args_list
        if call.args == ("POST", "/ops/jobs/job-1/run")
    ]
    assert len(run_calls) == 1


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


def test_vimo_client_edits_script_sending_only_the_given_fields():
    http = Mock(spec=HttpServiceClient)
    http.request_json.return_value = {
        "video_project_id": "project-1",
        "script_version": 2,
        "animation_blocks_to_review": ["b1"],
    }
    client = VimoClient("https://vimo.test", http=http)
    block = {
        "block_id": "b1",
        "scene_id": "scene_01",
        "template": "text.kinetic",
        "fact_ids": ["fact_001"],
        "data": {"text": "Xin chào"},
        "cue_phrases": None,
        "reason": "",
    }
    request = {
        "script_version": 1,
        "scenes": [{"scene_id": "scene_01", "narration": "Lời đọc mới."}],
        "animation_blocks": [block],
    }

    result = client.edit_script("project-1", request, idempotency_key="edit-1")

    assert result["script_version"] == 2
    assert result["animation_blocks_to_review"] == ["b1"]
    # No null title/headline (would read as an edit); cue_phrases null is kept.
    http.request_json.assert_called_once_with(
        "PATCH",
        "/v1/video-projects/project-1/script",
        json=request,
        headers={"Idempotency-Key": "edit-1"},
    )


def test_vimo_client_edit_script_can_remove_every_animation():
    http = Mock(spec=HttpServiceClient)
    http.request_json.return_value = {
        "video_project_id": "project-1",
        "script_version": 3,
    }
    client = VimoClient("https://vimo.test", http=http)

    client.edit_script(
        "project-1", {"script_version": 2, "animation_blocks": []}, idempotency_key="k"
    )

    assert http.request_json.call_args.kwargs["json"] == {
        "script_version": 2,
        "animation_blocks": [],
    }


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


def test_youtube_client_publish_includes_thumbnail_url_when_given():
    http = Mock(spec=HttpServiceClient)
    http.request_optional_json.side_effect = [None, None, None, None]
    http.request_json.side_effect = [
        {"id": "job-1"},
        {"validation_result": {"passed": True}},
    ]
    client = YouTubeIntegrationClient("https://youtube.test", http=http)

    job_id = client.publish(
        "cluster-1",
        "vimo-project-1",
        "Tiêu đề",
        "https://story-api.test/video/file",
        "checksum-1",
        1024,
        15.0,
        channel_id="channel-1",
        thumbnail_url="https://im.vimob.sbs/api/v1/images/thumb-1",
    )

    assert job_id == "job-1"
    first_call = http.request_optional_json.call_args_list[0]
    assert first_call.args == ("POST", "/video-projects")
    assert (
        first_call.kwargs["json"]["thumbnail_url"]
        == "https://im.vimob.sbs/api/v1/images/thumb-1"
    )


def test_youtube_client_publish_omits_thumbnail_url_when_not_given():
    http = Mock(spec=HttpServiceClient)
    http.request_optional_json.side_effect = [None, None, None, None]
    http.request_json.side_effect = [
        {"id": "job-1"},
        {"validation_result": {"passed": True}},
    ]
    client = YouTubeIntegrationClient("https://youtube.test", http=http)

    client.publish(
        "cluster-1",
        "vimo-project-1",
        "Tiêu đề",
        "https://story-api.test/video/file",
        "checksum-1",
        1024,
        15.0,
        channel_id="channel-1",
    )

    first_call = http.request_optional_json.call_args_list[0]
    assert "thumbnail_url" not in first_call.kwargs["json"]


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


def test_get_script_accepts_thumbnail_fields_vimo_ai_added_without_a_version_bump():
    """Regression for 2026-09-20: vimo-ai started returning thumbnail_text/
    thumbnail_image_id on GET /video-projects/:id/script -- StrictDto's
    extra="forbid" made _check_generation raise ValidationError on every
    tick, leaving auto-publish slots stuck at "generating"."""
    http = Mock(spec=HttpServiceClient)
    http.request_optional_json.return_value = {
        "story_plan_id": "story-1",
        "version": 1,
        "language": "vi-VN",
        "estimated_duration_seconds": 42.0,
        "scenes": [
            {
                "scene_id": "scene_01",
                "order": 1,
                "narration": "Xin chào.",
                "headline": "Mưa kỷ lục",
                "subtitle": "Mưa kỷ lục 399mm trong 8 giờ",
                "fact_ids": ["fact_001"],
                "target_duration_seconds": 10,
                "visual_intent": {
                    "type": "documentary_image",
                    "subject": "Mưa lớn",
                    "keywords": ["mưa"],
                },
            }
        ],
        "thumbnail_text": "Mưa kỷ lục 399mm",
        "thumbnail_image_id": "6aae851cfc62ad16a56b72b7:0",
        "script_version": 2,
    }
    client = VimoClient("https://vimo.test", http=http)

    script = client.get_script("project-1")

    assert script["script_version"] == 2

    assert script["thumbnail_text"] == "Mưa kỷ lục 399mm"
    assert script["thumbnail_image_id"] == "6aae851cfc62ad16a56b72b7:0"
    assert script["thumbnail_image_url"] is None


def test_get_script_accepts_animation_plan_vimo_ai_added_without_a_version_bump():
    """Regression for 2026-11-10: vimo-ai started returning animation_plan
    (null) on GET :id/script -- StrictDto's extra="forbid" made get_script
    raise on every tick, so MEDIA_READY projects were never approved and no
    auto-publish video was generated/uploaded that day."""
    http = Mock(spec=HttpServiceClient)
    http.request_optional_json.return_value = {
        "story_plan_id": "story-1",
        "version": 1,
        "language": "vi-VN",
        "estimated_duration_seconds": 42.0,
        "scenes": [
            {
                "scene_id": "scene_01",
                "order": 1,
                "narration": "Xin chào.",
                "headline": "Mưa kỷ lục",
                "subtitle": "Mưa kỷ lục 399mm trong 8 giờ",
                "fact_ids": ["fact_001"],
                "target_duration_seconds": 10,
                "visual_intent": {
                    "type": "documentary_image",
                    "subject": "Mưa lớn",
                    "keywords": ["mưa"],
                },
            }
        ],
        "animation_plan": None,
    }
    client = VimoClient("https://vimo.test", http=http)

    script = client.get_script("project-1")

    assert script["animation_plan"] is None


def test_get_script_accepts_thumbnail_image_url():
    """vimo-ai commit 1770e69: GET :id/script also returns the picked
    image's URL. Without the field on StructuredScript, StrictDto would
    reject it and stall every generation poll again."""
    http = Mock(spec=HttpServiceClient)
    http.request_optional_json.return_value = {
        "story_plan_id": "story-1",
        "version": 1,
        "language": "vi-VN",
        "estimated_duration_seconds": 42.0,
        "scenes": [
            {
                "scene_id": "scene_01",
                "order": 1,
                "narration": "Xin chào.",
                "headline": "Mưa kỷ lục",
                "subtitle": "Mưa kỷ lục 399mm trong 8 giờ",
                "fact_ids": ["fact_001"],
                "target_duration_seconds": 10,
                "visual_intent": {
                    "type": "documentary_image",
                    "subject": "Mưa lớn",
                    "keywords": ["mưa"],
                },
            }
        ],
        "thumbnail_text": "Mưa kỷ lục 399mm",
        "thumbnail_image_id": "src-1:0",
        "thumbnail_image_url": "https://cdn.example/rain.jpg",
    }
    client = VimoClient("https://vimo.test", http=http)

    script = client.get_script("project-1")

    assert script["thumbnail_image_url"] == "https://cdn.example/rain.jpg"


def test_get_script_accepts_section_id_and_grounding_mode_on_a_narrative_template_generation():
    """Regression for 2026-10-19: submitting a StoryPlan with
    narrative_template set, vimo-ai's GET :id/script came back with every
    scene carrying section_id (echoing narrative_template.sections[].
    section_id) and grounding_mode ("general_knowledge" on a scene written
    under an explainer section, "fact_grounded" otherwise) --
    StrictDto's extra="forbid" made this crash with 24 validation errors
    on a real generation, marking a perfectly succeeded vimo-ai pipeline
    VIDEO_FAILED on this side alone."""
    http = Mock(spec=HttpServiceClient)
    http.request_optional_json.return_value = {
        "story_plan_id": "story-1",
        "version": 1,
        "language": "vi-VN",
        "estimated_duration_seconds": 42.0,
        "scenes": [
            {
                "scene_id": "scene_01",
                "order": 1,
                "narration": "Xin chào.",
                "headline": "Mưa kỷ lục",
                "subtitle": "Mưa kỷ lục 399mm trong 8 giờ",
                "fact_ids": ["fact_001"],
                "target_duration_seconds": 10,
                "visual_intent": {
                    "type": "documentary_image",
                    "subject": "Mưa lớn",
                    "keywords": ["mưa"],
                },
                "section_id": "q_timeline",
                "grounding_mode": "general_knowledge",
            }
        ],
    }
    client = VimoClient("https://vimo.test", http=http)

    script = client.get_script("project-1")

    assert script["scenes"][0]["section_id"] == "q_timeline"
    assert script["scenes"][0]["grounding_mode"] == "general_knowledge"


def test_youtube_client_publish_returns_job_id_when_a_failed_nudge_check_shows_the_job_is_fine():
    """Regression: a timeout/network error on just the trailing "poke the
    upload worker" nudge (POST /ops/jobs/{id}/run) used to propagate out of
    publish() entirely, making the caller treat the whole publish as failed
    and retry from scratch -- which created a second, genuinely new
    video-project + job for the same video (the 409-retry-with-a-fresh-id
    path exists for a stale *failed* attempt, not one that's actually still
    alive). Observed in production: at least 4 duplicate real YouTube
    uploads of the same video between 2026-09-20 and 2026-10-03. Now
    re-checks the job's real status instead of just assuming success --
    PROCESSING here confirms the job is actually fine."""
    http = Mock(spec=HttpServiceClient)
    http.request_optional_json.side_effect = [
        None,  # POST /video-projects
        None,  # POST /video-projects/{id}/lock
        None,  # POST /publication-jobs/{id}/approve
        requests.exceptions.Timeout("yb-integration took too long"),  # POST /ops/jobs/{id}/run
    ]
    http.request_json.side_effect = [
        {"id": "job-1"},
        {"validation_result": {"passed": True}},
        {"id": "job-1", "status": "PROCESSING"},  # GET /publication-jobs/{id} re-check
    ]
    client = YouTubeIntegrationClient("https://youtube.test", http=http)

    job_id = client.publish(
        "cluster-1",
        "vimo-project-1",
        "Tiêu đề",
        "https://story-api.test/video/file",
        "checksum-1",
        1024,
        15.0,
        channel_id="channel-1",
    )

    assert job_id == "job-1"


def test_youtube_client_publish_still_raises_if_an_earlier_step_fails():
    """Only the trailing nudge is best-effort -- a failure anywhere before
    the job is actually approved (e.g. validation rejecting the upload)
    must still raise, so the caller correctly reverts the slot and marks
    the publication failed instead of pretending it succeeded."""
    http = Mock(spec=HttpServiceClient)
    http.request_optional_json.side_effect = [None, None]
    http.request_json.side_effect = [
        {"id": "job-1"},
        {"validation_result": {"passed": False, "errors": ["headline too long"]}},
    ]
    client = YouTubeIntegrationClient("https://youtube.test", http=http)

    try:
        client.publish(
            "cluster-1",
            "vimo-project-1",
            "Tiêu đề",
            "https://story-api.test/video/file",
            "checksum-1",
            1024,
            15.0,
            channel_id="channel-1",
        )
        assert False, "expected RuntimeError"
    except RuntimeError as exc:
        assert "headline too long" in str(exc)


def test_youtube_client_publish_raises_when_a_failed_nudge_check_confirms_the_job_really_died():
    """The flip side of the "assume success" fix above: if the nudge call
    fails AND the re-check shows the job genuinely failed/was cancelled on
    yb-integration's side (not just this one HTTP call timing out), that
    must still raise so the caller reverts the slot for a legitimate
    retry -- swallowing every nudge failure unconditionally would just
    trade "duplicate upload" for "silently abandoned upload"."""
    http = Mock(spec=HttpServiceClient)
    http.request_optional_json.side_effect = [
        None,  # POST /video-projects
        None,  # POST /video-projects/{id}/lock
        None,  # POST /publication-jobs/{id}/approve
        requests.exceptions.ConnectionError("yb-integration unreachable"),  # POST /ops/jobs/{id}/run
    ]
    http.request_json.side_effect = [
        {"id": "job-1"},
        {"validation_result": {"passed": True}},
        {"id": "job-1", "status": "UPLOAD_FAILED"},  # GET /publication-jobs/{id} re-check
    ]
    client = YouTubeIntegrationClient("https://youtube.test", http=http)

    try:
        client.publish(
            "cluster-1",
            "vimo-project-1",
            "Tiêu đề",
            "https://story-api.test/video/file",
            "checksum-1",
            1024,
            15.0,
            channel_id="channel-1",
        )
        assert False, "expected RuntimeError"
    except RuntimeError as exc:
        assert "job-1" in str(exc)
        assert "UPLOAD_FAILED" in str(exc)


def test_youtube_client_publish_assumes_success_when_the_status_recheck_is_also_unreachable():
    """When even the re-check can't be reached, there's no way to tell
    "nudge failed but job is fine" from "job genuinely died" -- erring
    toward "assume success" is the only one of the two guesses that can't
    create a duplicate real upload (the original bug); a wrongly-abandoned
    job still gets picked up by the regular upload poller's own re-nudging
    safety net."""
    http = Mock(spec=HttpServiceClient)
    http.request_optional_json.side_effect = [
        None,  # POST /video-projects
        None,  # POST /video-projects/{id}/lock
        None,  # POST /publication-jobs/{id}/approve
        requests.exceptions.Timeout("yb-integration took too long"),  # POST /ops/jobs/{id}/run
    ]
    http.request_json.side_effect = [
        {"id": "job-1"},
        {"validation_result": {"passed": True}},
        requests.exceptions.ConnectionError("yb-integration unreachable"),  # GET /publication-jobs/{id}
    ]
    client = YouTubeIntegrationClient("https://youtube.test", http=http)

    job_id = client.publish(
        "cluster-1",
        "vimo-project-1",
        "Tiêu đề",
        "https://story-api.test/video/file",
        "checksum-1",
        1024,
        15.0,
        channel_id="channel-1",
    )

    assert job_id == "job-1"


def test_youtube_update_metadata_sends_only_given_fields():
    from clients.youtube_integration_client import YouTubeIntegrationClient

    class FakeHttp:
        def request_optional_json(self, method, path, **kwargs):
            self.call = (method, path, kwargs)

    http = FakeHttp()
    client = YouTubeIntegrationClient("http://yb", http=http)
    client.update_metadata("job-1", tags=["a"], requested_by="seo-tool")
    assert http.call == (
        "PATCH",
        "/publication-jobs/job-1/metadata",
        {"json": {"tags": ["a"], "requested_by": "seo-tool"}},
    )


def test_thumbnail_client_posts_multipart_and_builds_image_url():
    from clients.thumbnail_client import ThumbnailClient

    class FakeHttp:
        base_url = "https://im.vimob.sbs"

        def request_json(self, method, path, **kwargs):
            self.call = (method, path, kwargs)
            return {"image_id": "image_1", "lines": ["A"]}

    http = FakeHttp()
    result = ThumbnailClient("x", http=http).create(
        b"img", "Lãi suất", style="banner", badge_text=""
    )
    method, path, kwargs = http.call
    assert (method, path) == ("POST", "/api/v1/thumbnails")
    assert kwargs["data"] == {"text": "Lãi suất", "style": "banner", "badge_text": ""}
    assert kwargs["files"]["image"][1] == b"img"
    assert result["image_url"] == "https://im.vimob.sbs/api/v1/images/image_1"


def test_youtube_set_thumbnail_omits_url_when_not_given():
    from clients.youtube_integration_client import YouTubeIntegrationClient

    class FakeHttp:
        def request_optional_json(self, method, path, **kwargs):
            self.call = (method, path, kwargs)

    http = FakeHttp()
    client = YouTubeIntegrationClient("http://yb", http=http)
    client.set_thumbnail("868")
    assert http.call == (
        "POST", "/publication-jobs/868/thumbnail", {"json": {"requested_by": "story-intelligence"}}
    )
    client.set_thumbnail("868", "https://x/i")
    assert http.call[2]["json"]["thumbnail_url"] == "https://x/i"


def _publish_job_metadata(**kwargs):
    http = Mock(spec=HttpServiceClient)
    http.request_optional_json.side_effect = [None, None, None, None]
    http.request_json.side_effect = [
        {"id": "job-1"},
        {"validation_result": {"passed": True}},
    ]
    client = YouTubeIntegrationClient("https://youtube.test", http=http)
    client.publish(
        "cluster-1", "p1", "Tiêu đề", "https://s/file", "sum", 1024, 15.0,
        channel_id="channel-1", **kwargs,
    )
    return http.request_json.call_args_list[0].kwargs["json"]["metadata"]


def test_youtube_client_publish_sends_language_and_made_for_kids():
    metadata = _publish_job_metadata(language="vi", made_for_kids=False, category_id="17")
    assert metadata["default_language"] == "vi"
    assert metadata["made_for_kids"] is False
    assert metadata["category_id"] == "17"


def test_youtube_client_publish_omits_language_and_made_for_kids_when_unknown():
    metadata = _publish_job_metadata()
    assert "default_language" not in metadata and "made_for_kids" not in metadata
    assert metadata["category_id"] == "22"
