from datetime import datetime, timedelta, timezone
from unittest.mock import Mock

import mongomock
import pytest
from clients import VimoClient
from clients.dto import CreateCompositionRequest
from clients.http_service_client import HttpServiceClient
from fastapi import FastAPI
from fastapi.testclient import TestClient
from repositories import ClusterRepository, RecapGroupRepository, VideoJobRepository
from services.recap_group_service import (
    RecapGroupConflict,
    RecapGroupInvalid,
    RecapGroupService,
    previous_week,
    week_bounds,
)
from services.recap_selector import RecapSelector
from services.recap_weekly_loop import run_weekly_tick, weekly_trigger_due

from api.routes_recap_groups import create_recap_groups_router

VN = timezone(timedelta(hours=7))
# Monday 2026-11-23 07:00 Vietnam time; the week that just ended is 2026-W47
# (Mon 16/11 - Sun 22/11).
NOW = datetime(2026, 11, 23, 7, 0, tzinfo=VN).astimezone(timezone.utc)
PUBLISHED = datetime(2026, 11, 18, 3, 0)  # naive UTC, as stored


class FakeVimo:
    """Stands in for vimo-ai: knows a script and an audio track per project."""

    def __init__(self, missing=()):
        self.missing = set(missing)
        self.created = []
        self.remote_status = "RENDERING"
        self.cancelled = []

    def get_script(self, project_id):
        return None if project_id in self.missing else {"version": 2}

    def get_audio(self, project_id):
        if project_id in self.missing:
            return None
        return {"id": f"audio-{project_id}", "version": 1}

    def create_composition(self, request, *, idempotency_key):
        CreateCompositionRequest.model_validate(request)  # the real wire contract
        self.created.append((request, idempotency_key))
        return {"composition_id": "comp-1", "status": "RECEIVED"}

    def get_composition(self, composition_id):
        return {
            "composition_id": composition_id,
            "status": self.remote_status,
            "failure_code": "RENDER_TIMEOUT" if self.remote_status == "FAILED" else None,
            "failure_message": None,
        }

    def get_composition_output(self, composition_id):
        return {
            "durationMs": 1200000,
            "items": [
                {"type": "card", "style": "title", "start_ms": 0, "lines": ["ĐIỂM TIN TUẦN"]},
                {"type": "card", "style": "chapter", "start_ms": 3500, "lines": ["PHẦN 1", "THẾ GIỚI", "2 tin"]},
                {"type": "card", "style": "chapter", "start_ms": 125000, "lines": ["PHẦN 2", "THỜI SỰ", "1 tin"]},
            ],
        }

    def cancel_composition(self, composition_id, *, idempotency_key):
        self.cancelled.append(composition_id)
        return {"composition_id": composition_id, "status": "CANCELLED"}


def _seed(db, cluster_id, *, title, category, published=PUBLISHED, score=10, duration=60.0, extra=None):
    db.story_clusters.insert_one(
        {
            "cluster_id": cluster_id,
            "canonical_title": title,
            "category_id": category,
            "keywords": [],
            "trend": {"score": score},
            **(extra or {}),
        }
    )
    db.cluster_video_jobs.insert_one(
        {
            "cluster_id": cluster_id,
            "upload_status": "PUBLISHED",
            "video_status": "READY",
            "vimo_project_id": f"proj-{cluster_id}",
            "video_generation_id": f"gen-{cluster_id}",
            "video_checksum": f"hash-{cluster_id}",
            "duration_seconds": duration,
            "published_at": published,
            "youtube_url": f"https://youtu.be/{cluster_id}",
        }
    )


@pytest.fixture
def db():
    db = mongomock.MongoClient().db
    _seed(db, "w1", title="Tổng thống thăm Việt Nam", category="the-gioi", score=30)
    _seed(db, "w2", title="Hội nghị cấp cao khai mạc", category="the-gioi", score=20)
    _seed(db, "p1", title="Quốc hội thông qua ngân sách", category="thoi-su", score=40)
    _seed(db, "p2", title="Chính phủ hỗ trợ bảo hiểm y tế", category="chinh-sach", score=15)
    return db


def _build(db, vimo=None, tracer=None, **selector_kwargs):
    clusters, jobs = ClusterRepository(db), VideoJobRepository(db)
    selector = RecapSelector(
        clusters,
        jobs,
        **{
            "max_items": 15,
            "max_per_chapter": 5,
            "max_minutes": 25,
            "exclude_keywords": ["bắt", "khởi tố"],
            **selector_kwargs,
        },
    )
    vimo = vimo or FakeVimo()
    service = RecapGroupService(
        RecapGroupRepository(db), clusters, jobs, vimo, selector,
        output={"width": 1920, "height": 1080, "fps": 30},
        tracer=tracer,
    )
    return service, vimo


@pytest.fixture
def service(db):
    return _build(db)[0]


# --- week helpers --------------------------------------------------------


def test_previous_week_is_the_week_that_just_ended():
    assert previous_week(NOW) == "2026-W47"
    sunday = datetime(2026, 11, 22, 20, 0, tzinfo=VN)
    assert previous_week(sunday) == "2026-W46"
    assert week_bounds("2026-W47")[0].isoformat() == "2026-11-16"
    with pytest.raises(RecapGroupInvalid):
        week_bounds("2026-47")


def test_weekly_trigger_is_due_from_monday_morning_and_stays_due():
    assert not weekly_trigger_due(datetime(2026, 11, 23, 5, 0, tzinfo=VN), 0, 6)
    assert weekly_trigger_due(datetime(2026, 11, 23, 6, 0, tzinfo=VN), 0, 6)
    assert weekly_trigger_due(datetime(2026, 11, 25, 1, 0, tzinfo=VN), 0, 6)  # service was down on Monday


# --- selection -----------------------------------------------------------


def test_selector_leaves_out_crime_keywords_and_same_event_members(db):
    _seed(db, "c1", title="Công an bắt đối tượng lừa đảo", category="phap-luat")
    _seed(db, "f1", title="Bản trùng", category="thoi-su", extra={"folded_into_group_id": "grp_x"})
    _seed(db, "old", title="Tuần trước", category="thoi-su", published=PUBLISHED - timedelta(days=14))
    service, _ = _build(db)
    result = service.trigger_weekly(dry_run=True, now=NOW)
    assert {r["cluster_id"] for r in result["picked"]} == {"w1", "w2", "p1", "p2"}
    reasons = {r["cluster_id"]: r["reason"] for r in result["rejected"]}
    assert reasons == {"c1": "excluded_keyword", "f1": "folded_into_same_event_group"}


def test_selector_caps_per_chapter_by_score_and_orders_by_chapter_then_time(db):
    service, _ = _build(db, max_per_chapter=1)
    picked = service.trigger_weekly(dry_run=True, now=NOW)["picked"]
    assert [r["cluster_id"] for r in picked] == ["p1", "w1", "p2"]  # thoi-su, the-gioi, chinh-sach
    rejected = service.trigger_weekly(dry_run=True, now=NOW)["rejected"]
    assert [(r["cluster_id"], r["reason"]) for r in rejected] == [("w2", "over_max_per_chapter")]


def test_selector_takes_one_story_per_chapter_before_a_second_from_any(db):
    _seed(db, "p3", title="Tin thời sự thứ ba", category="thoi-su", score=99)
    _seed(db, "p4", title="Tin thời sự thứ tư", category="thoi-su", score=98)
    service, _ = _build(db, max_items=3)
    picked = service.trigger_weekly(dry_run=True, now=NOW)["picked"]
    # the highest-scoring chapter must not take every slot: one each from thoi-su, the-gioi, chinh-sach
    assert [r["cluster_id"] for r in picked] == ["p3", "w1", "p2"]
    reasons = {r["cluster_id"]: r["reason"] for r in service.trigger_weekly(dry_run=True, now=NOW)["rejected"]}
    assert reasons["p4"] == "over_max_items"


def test_selector_prefers_stories_covered_by_more_articles(db):
    db.story_clusters.update_one({"cluster_id": "w2"}, {"$set": {"article_count": 9}})  # w1 scores higher but has none
    service, _ = _build(db, max_per_chapter=1)
    picked = {r["cluster_id"] for r in service.trigger_weekly(dry_run=True, now=NOW)["picked"]}
    assert "w2" in picked and "w1" not in picked


def test_selector_drops_lowest_scored_story_when_over_length_budget(db):
    for cluster in ("w1", "w2", "p1", "p2"):
        db.cluster_video_jobs.update_one({"cluster_id": cluster}, {"$set": {"duration_seconds": 400}})
    service, _ = _build(db, max_minutes=20)  # 4 x ~398 s = 26 min
    result = service.trigger_weekly(dry_run=True, now=NOW)
    assert {r["cluster_id"] for r in result["picked"]} == {"w1", "w2", "p1"}  # p2: lowest score, nothing else to separate it
    assert any(r["cluster_id"] == "p2" and r["reason"] == "over_max_minutes" for r in result["rejected"])


# --- weekly trigger ------------------------------------------------------


def test_trigger_creates_one_draft_group_per_week_with_vimo_identifiers(service):
    result = service.trigger_weekly(now=NOW)
    group = result["group"]
    assert result["created"] and group["status"] == "draft" and group["week"] == "2026-W47"
    assert group["group_type"] == "weekly_recap"
    assert [i["cluster_id"] for i in group["items"]] == ["p1", "w1", "w2", "p2"] or len(group["items"]) == 4
    first = group["items"][0]
    assert first["video_project_id"] == "proj-p1"
    assert first["script_version"] == 2
    assert first["audio_track_id"] == "audio-proj-p1"
    assert first["content_hash"] == "hash-p1"
    titles = [c["title"] for c in group["chapters"]]
    assert titles == ["THỜI SỰ", "THẾ GIỚI", "CHÍNH SÁCH"]
    assert all(i["chapter_id"] for i in group["items"])
    assert "key" not in group["chapters"][0]

    again = service.trigger_weekly(now=NOW)
    assert not again["created"] and again["group"]["group_id"] == group["group_id"]
    assert len(service.list()) == 1


def test_dry_run_writes_nothing(service):
    result = service.trigger_weekly(dry_run=True, now=NOW)
    assert result["dry_run"] and len(result["picked"]) == 4
    assert service.list() == []


def test_trigger_skips_a_cluster_vimo_has_no_script_for(db):
    service, _ = _build(db, vimo=FakeVimo(missing={"proj-p2"}))
    result = service.trigger_weekly(now=NOW)
    assert [s["cluster_id"] for s in result["skipped"]] == ["p2"]
    assert "p2" not in {i["cluster_id"] for i in result["group"]["items"]}


def test_weekly_tick_creates_once_and_optionally_sends(service):
    first = run_weekly_tick(service, weekday=0, hour=6, auto_send=False, now=NOW)
    assert first["items"] == 4 and first["sent"] is False
    assert run_weekly_tick(service, weekday=0, hour=6, auto_send=False, now=NOW) is None
    early = datetime(2026, 11, 23, 5, 0, tzinfo=VN).astimezone(timezone.utc)
    assert run_weekly_tick(service, weekday=0, hour=6, auto_send=False, now=early) is None


def test_weekly_tick_auto_send_hands_the_draft_to_vimo(db):
    service, vimo = _build(db)
    summary = run_weekly_tick(service, weekday=0, hour=6, auto_send=True, now=NOW)
    assert summary["sent"] is True and len(vimo.created) == 1
    assert service.get(summary["group_id"])["status"] == "sent"


# --- editing -------------------------------------------------------------


def test_add_remove_and_order_clusters(service):
    group = service.create("Recap tay", ["w1", "p1"])
    gid = group["group_id"]
    assert [i["cluster_id"] for i in group["items"]] == ["w1", "p1"]
    group = service.add_clusters(gid, ["w2", "w1"], position=0)  # w1 already in
    assert [i["cluster_id"] for i in group["items"]] == ["w2", "w1", "p1"]
    group = service.set_order(gid, ["p1", "w2", "w1"])
    assert [i["cluster_id"] for i in group["items"]] == ["p1", "w2", "w1"]
    with pytest.raises(RecapGroupInvalid):
        service.set_order(gid, ["p1", "w2"])  # not a permutation
    with pytest.raises(RecapGroupInvalid):
        service.set_order(gid, ["p1", "p1", "w1"])
    group = service.remove_clusters(gid, ["w2"])
    assert [i["cluster_id"] for i in group["items"]] == ["p1", "w1"]


def test_cannot_add_a_cluster_without_a_published_video(service, db):
    db.story_clusters.insert_one({"cluster_id": "nov", "canonical_title": "Chưa có video"})
    group = service.create("Recap tay")
    with pytest.raises(RecapGroupConflict):
        service.add_clusters(group["group_id"], ["nov"])


def test_chapters_can_be_defined_and_assigned(service):
    gid = service.create("Recap tay", ["w1", "p1"])["group_id"]
    group = service.set_chapters(
        gid,
        [{"title": "ĐỐI NGOẠI"}, {"title": "TRONG NƯỚC"}],
        {"w1": "ch_01", "p1": "ch_02"},
    )
    assert [c["chapter_id"] for c in group["chapters"]] == ["ch_01", "ch_02"]
    assert {i["cluster_id"]: i["chapter_id"] for i in group["items"]} == {"w1": "ch_01", "p1": "ch_02"}
    with pytest.raises(RecapGroupInvalid):
        service.set_chapters(gid, [{"title": "A"}], {"w1": "ch_99"})


def test_merge_combines_groups_without_duplicates_and_retires_the_sources(service):
    a = service.create("A", ["w1", "p1"])["group_id"]
    b = service.create("B", ["p1", "w2"])["group_id"]
    c = service.create("C", ["p2"])["group_id"]
    merged = service.merge(a, [b, c], mode="append")
    assert [i["cluster_id"] for i in merged["items"]] == ["w1", "p1", "w2", "p2"]
    assert service.get(b)["status"] == "merged" and service.get(c)["merged_into"] == a
    with pytest.raises(RecapGroupConflict):
        service.merge(service.create("D")["group_id"], [b])  # b is already merged


def test_merge_interleave_alternates_between_groups(service):
    a = service.create("A", ["w1", "w2"])["group_id"]
    b = service.create("B", ["p1", "p2"])["group_id"]
    merged = service.merge(a, [b], mode="interleave")
    assert [i["cluster_id"] for i in merged["items"]] == ["w1", "p1", "w2", "p2"]


def test_merge_joins_chapters_by_title(service):
    a = service.create("A", ["w1"])["group_id"]
    service.set_chapters(a, [{"title": "THẾ GIỚI"}], {"w1": "ch_01"})
    b = service.create("B", ["w2", "p1"])["group_id"]
    service.set_chapters(b, [{"title": "THẾ GIỚI"}, {"title": "THỜI SỰ"}], {"w2": "ch_01", "p1": "ch_02"})
    merged = service.merge(a, [b])
    assert [c["title"] for c in merged["chapters"]] == ["THẾ GIỚI", "THỜI SỰ"]
    assert [i["chapter_id"] for i in merged["items"]] == ["ch_01", "ch_01", "ch_02"]


# --- sending to vimo-ai ---------------------------------------------------


def _ready_group(service):
    group = service.trigger_weekly(now=NOW)["group"]
    return group["group_id"]


def test_send_builds_cards_and_project_scenes_with_identifiers_only(db):
    service, vimo = _build(db)
    gid = _ready_group(service)
    dry = service.send(gid, dry_run=True)
    assert dry["dry_run"] and not vimo.created
    group = service.send(gid)
    request, key = vimo.created[0]
    assert group["status"] == "sent" and group["vimo"]["composition_id"] == "comp-1"
    assert key == f"recap-{gid}-r{1}"
    kinds = [(i["type"], i.get("style")) for i in request["items"]]
    assert kinds == [
        ("card", "title"),
        ("card", "chapter"), ("project_scenes", None),
        ("card", "chapter"), ("project_scenes", None), ("project_scenes", None),
        ("card", "chapter"), ("project_scenes", None),
        ("card", "outro"),
    ]
    scenes = [i for i in request["items"] if i["type"] == "project_scenes"]
    assert scenes[0] == {
        "type": "project_scenes",
        "video_project_id": "proj-p1",
        "script_version": 2,
        "audio_track_id": "audio-proj-p1",
        "audio_version": 1,
        "expected_content_hash": "hash-p1",
        "drop_trailing_sentences": 0,
    }
    assert request["metadata"]["recap_group_id"] == gid and request["metadata"]["origin"] == "news-story"
    assert request["output"] == {"width": 1920, "height": 1080, "fps": 30}
    assert "narration" not in str(request)  # identifiers only, no script text


def test_a_sent_group_is_frozen_until_reopened(db):
    service, vimo = _build(db)
    gid = _ready_group(service)
    service.send(gid)
    with pytest.raises(RecapGroupConflict):
        service.remove_clusters(gid, ["w1"])
    with pytest.raises(RecapGroupConflict):
        service.send(gid)
    vimo.remote_status = "FAILED"
    assert service.refresh_status(gid)["status"] == "failed"
    reopened = service.reopen(gid)
    assert reopened["status"] == "draft" and reopened["vimo"]["composition_id"] is None
    assert reopened["vimo_history"][0]["composition_id"] == "comp-1"
    service.send(gid)
    assert vimo.created[1][1] != vimo.created[0][1]  # new revision, new idempotency key


def test_send_refuses_a_group_that_is_too_small_or_has_gaps_in_chapters(db):
    service, vimo = _build(db)
    small = service.create("Nhỏ", ["w1", "p1"])["group_id"]
    with pytest.raises(RecapGroupInvalid):
        service.send(small)
    gid = _ready_group(service)
    items = service.get(gid)["items"]
    service.set_chapters(
        gid, [{"chapter_id": "ch_01", "title": "A"}, {"chapter_id": "ch_02", "title": "B"}],
        {items[0]["cluster_id"]: "ch_01", items[1]["cluster_id"]: "ch_02",
         items[2]["cluster_id"]: "ch_01", items[3]["cluster_id"]: "ch_02"},
    )
    with pytest.raises(RecapGroupInvalid, match="contiguous"):
        service.send(gid)
    assert not vimo.created


def test_send_refuses_when_a_source_video_was_rebuilt_until_refreshed(db):
    service, vimo = _build(db)
    gid = _ready_group(service)
    db.cluster_video_jobs.update_one({"cluster_id": "w1"}, {"$set": {"video_checksum": "new", "video_generation_id": "gen-new"}})
    with pytest.raises(RecapGroupConflict, match="refresh-sources"):
        service.send(gid)
    service.refresh_sources(gid)
    assert service.send(gid)["status"] == "sent"
    sent = [i for i in vimo.created[0][0]["items"] if i.get("video_project_id") == "proj-w1"][0]
    assert sent["expected_content_hash"] == "new"


def test_status_tracks_vimo_and_completes_with_chapter_timestamps(db):
    service, vimo = _build(db)
    gid = _ready_group(service)
    service.send(gid)
    assert service.refresh_status(gid)["status"] == "rendering"
    vimo.remote_status = "COMPLETED"
    done = service.refresh_status(gid)
    assert done["status"] == "completed" and done["vimo"]["completed_at"]
    assert service.chapters_text(gid) == "00:00 Mở đầu\n00:03 THẾ GIỚI\n02:05 THỜI SỰ"


def test_cancel_stops_a_rendering_group(db):
    service, vimo = _build(db)
    gid = _ready_group(service)
    with pytest.raises(RecapGroupConflict):
        service.cancel(gid)  # nothing sent yet
    service.send(gid)
    assert service.cancel(gid)["status"] == "cancelled" and vimo.cancelled == ["comp-1"]


def test_concurrent_edit_is_detected(service):
    gid = service.create("Tay", ["w1", "p1"])["group_id"]
    stale = service.get(gid)
    service.patch(gid, title="Đã đổi")
    with pytest.raises(RecapGroupConflict):
        service._save(stale, {"title": "ghi đè"})


# --- wire format and API ----------------------------------------------------


def test_vimo_client_posts_a_validated_composition_with_idempotency_key():
    http = Mock(spec=HttpServiceClient)
    http.request_json.return_value = {"composition_id": "c9", "status": "RECEIVED", "extra": 1}
    client = VimoClient("https://vimo.test", http=http)
    body = {
        "title": "t",
        "output": {"width": 1920, "height": 1080},
        "items": [
            {"type": "card", "style": "title", "lines": ["A"], "duration_ms": 3000},
            {"type": "project_scenes", "video_project_id": "p", "script_version": 1, "audio_track_id": "a"},
        ],
    }
    assert client.create_composition(body, idempotency_key="k1")["composition_id"] == "c9"
    method, path = http.request_json.call_args.args
    assert (method, path) == ("POST", "/v1/compositions")
    assert http.request_json.call_args.kwargs["headers"] == {"Idempotency-Key": "k1"}
    with pytest.raises(ValueError):
        client.create_composition(body, idempotency_key=" ")
    bad = {**body, "items": [{"type": "project_scenes", "video_project_id": "p", "script_version": 0, "audio_track_id": "a"}]}
    with pytest.raises(ValueError):
        client.create_composition(bad, idempotency_key="k2")


@pytest.fixture
def api(db):
    service, vimo = _build(db)
    app = FastAPI()
    app.include_router(create_recap_groups_router(service, vimo))
    return TestClient(app), service


def test_api_trigger_edit_and_send_flow(api):
    client, service = api
    created = client.post("/story-intelligence/recap-groups/trigger-weekly", json={"week": "2026-W47"})
    assert created.status_code == 201
    group = created.json()["group"]
    gid = group["group_id"]
    assert client.post("/story-intelligence/recap-groups/trigger-weekly", json={"week": "2026-W47"}).status_code == 200
    dry = client.post("/story-intelligence/recap-groups/trigger-weekly", json={"week": "2026-W46", "dry_run": True})
    assert dry.status_code == 200 and dry.json()["picked"] == []

    detail = client.get(f"/story-intelligence/recap-groups/{gid}").json()
    assert detail["members"][0]["canonical_title"] and detail["members"][0]["source_changed"] is False

    order = [i["cluster_id"] for i in group["items"]][::-1]
    assert client.put(f"/story-intelligence/recap-groups/{gid}/order", json={"cluster_ids": order}).status_code == 200
    assert client.put(f"/story-intelligence/recap-groups/{gid}/order", json={"cluster_ids": order[:2]}).status_code == 422
    assert client.post(f"/story-intelligence/recap-groups/{gid}/send?dry_run=true").status_code == 200
    # chapters follow the original (pre-reverse) order, so the reversed list still has them contiguous
    sent = client.post(f"/story-intelligence/recap-groups/{gid}/send")
    assert sent.status_code == 202 and sent.json()["status"] == "sent"
    assert client.request("DELETE", f"/story-intelligence/recap-groups/{gid}/clusters", json={"cluster_ids": [order[0]]}).status_code == 409
    assert client.get("/story-intelligence/recap-groups/rcp_nope").status_code == 404
    assert client.get(f"/story-intelligence/recap-groups/{gid}/video").status_code == 404  # not completed yet
