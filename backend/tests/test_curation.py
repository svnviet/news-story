from datetime import datetime, timedelta, timezone

import mongomock
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from repositories import (
    ClusterPublicationRepository,
    ClusterRepository,
    CuratedStoryRepository,
    FactSheetRepository,
)
from services.curation_service import (
    CuratedStoryNotFound,
    CurationError,
    CurationService,
)

from api.routes_curation import create_curation_router

NOW = datetime.now(timezone.utc)


def _fact(fact_id, text, key=None):
    return {"fact_id": fact_id, "fact_key": key or f"fact:{fact_id}", "sentence": text, "priority": {"level": "primary"}}


@pytest.fixture
def db():
    db = mongomock.MongoClient().db
    db.story_clusters.insert_many(
        [
            {"cluster_id": "c1", "canonical_title": "Bão số 9 đổ bộ", "status": "active", "article_count": 5, "last_activity_at": NOW, "keywords": ["bão"]},
            {"cluster_id": "c2", "canonical_title": "Lịch sử bão lớn", "status": "closed", "article_count": 2, "last_activity_at": NOW - timedelta(days=3)},
            {"cluster_id": "old", "canonical_title": "Bão cũ", "status": "closed", "article_count": 9, "last_activity_at": NOW - timedelta(days=90)},
            {"cluster_id": "gone", "canonical_title": "Bão gộp", "status": "merged", "article_count": 9, "last_activity_at": NOW},
        ]
    )
    db.fact_sheets.insert_many(
        [
            {"cluster_id": "c1", "revision": 1, "confirmed_facts": [_fact("fact_001", "cũ")]},
            {
                "cluster_id": "c1",
                "revision": 2,
                "confirmed_facts": [_fact("fact_001", "Bão đổ bộ lúc 5 giờ sáng " * 4), _fact("fact_002", "Gió giật cấp 12")],
                "single_source_facts": [_fact("fact_003", "Một nguồn nói mất điện diện rộng")],
                "timeline": [{"date": "1/11", "description": "Hình thành", "fact_id": "fact_002"}],
            },
            {"cluster_id": "c2", "revision": 1, "confirmed_facts": [_fact("fact_001", "Năm 2017 bão Damrey")]},
        ]
    )
    db.cluster_publications.insert_one({"cluster_id": "c2", "status": "published"})
    return db


@pytest.fixture
def service(db):
    return CurationService(
        ClusterRepository(db), FactSheetRepository(db), ClusterPublicationRepository(db), CuratedStoryRepository(db)
    )


def test_catalog_lists_recent_live_clusters_with_fact_counts(service):
    result = service.catalog(q="bão", since_days=30)
    rows = {r["cluster_id"]: r for r in result["items"]}
    assert set(rows) == {"c1", "c2"}  # "old" is outside the window, "gone" is merged
    assert rows["c1"]["fact_count"] == 3  # latest revision, confirmed + single-source
    assert rows["c1"]["fact_seconds"] > 0
    assert rows["c2"]["published"] is True


def test_catalog_post_filters(service):
    assert [r["cluster_id"] for r in service.catalog(min_facts=2)["items"]] == ["c1"]
    assert [r["cluster_id"] for r in service.catalog(exclude_published=True)["items"]] == ["c1"]
    assert service.catalog(sort="articles")["items"][0]["cluster_id"] == "c1"


def test_catalog_pages_through_every_cluster_with_a_cursor(service):
    seen, token = [], None
    for _ in range(5):  # guard against a cursor that never ends
        page = service.catalog(since_days=365, limit=1, after=token)
        seen += [r["cluster_id"] for r in page["items"]]
        token = page["next_after"]
        if not token:
            break
    assert seen == ["c1", "c2", "old"]  # newest first; "gone" is merged
    with pytest.raises(CurationError, match="next_after"):
        service.catalog(after="garbage")


def test_catalog_counts_come_from_the_latest_sheet_only(service):
    rows = {r["cluster_id"]: r for r in service.catalog(since_days=30)["items"]}
    assert rows["c1"]["fact_count"] == 3  # revision 2, not revision 1's single fact
    assert rows["c2"]["fact_count"] == 1
    assert rows["c1"]["fact_seconds"] > rows["c2"]["fact_seconds"]


def test_cluster_facts_returns_latest_sheet(service):
    facts = service.cluster_facts("c1")
    assert facts["fact_sheet_revision"] == 2
    assert [f["fact_id"] for f in facts["facts"]] == ["fact_001", "fact_002", "fact_003"]
    assert facts["facts"][2]["status"] == "single_source"
    assert facts["timeline"][0]["fact_id"] == "fact_002"
    with pytest.raises(CuratedStoryNotFound):
        service.cluster_facts("nope")


def _story(service):
    return service.create(
        title="Mùa bão 2026",
        central_question="Vì sao bão năm nay mạnh bất thường?",
        target_seconds=600,
        chapters=[
            {"title": "Diễn biến", "cluster_ids": ["c1"]},
            {"title": "Lịch sử", "cluster_ids": ["c2"], "target_seconds": 100},
        ],
    )


def test_chapters_get_ids_and_unknown_clusters_are_rejected(service):
    story = _story(service)
    assert [c["chapter_id"] for c in story["chapters"]] == ["ch_01", "ch_02"]
    assert story["revision"] == 2
    with pytest.raises(CurationError, match="unknown cluster_ids: zzz"):
        service.set_chapters(story["curated_id"], [{"title": "x", "cluster_ids": ["zzz"]}])


def test_scenes_snapshot_cited_facts_and_enforce_grounding(service):
    story = _story(service)
    cid = story["curated_id"]
    saved = service.set_scenes(
        cid,
        [
            {"chapter_id": "ch_01", "narration": "Bão đổ bộ sáng nay", "fact_refs": [{"cluster_id": "c1", "fact_id": "fact_001"}]},
            {"chapter_id": "ch_02", "narration": "Bối cảnh khí hậu chung", "grounding_mode": "general_knowledge"},
        ],
    )
    first = saved["scenes"][0]
    assert first["scene_id"] == "scene_01"
    assert first["fact_refs"][0]["fact_key"] == "fact:fact_001"
    assert first["fact_refs"][0]["text"].startswith("Bão đổ bộ")

    with pytest.raises(CurationError, match="must cite at least one fact"):
        service.set_scenes(cid, [{"chapter_id": "ch_01", "narration": "x"}])
    with pytest.raises(CurationError, match="not in chapter"):
        service.set_scenes(cid, [{"chapter_id": "ch_01", "narration": "x", "fact_refs": [{"cluster_id": "c2", "fact_id": "fact_001"}]}])
    with pytest.raises(CurationError, match="fact fact_999 not found"):
        service.set_scenes(cid, [{"chapter_id": "ch_01", "narration": "x", "fact_refs": [{"cluster_id": "c1", "fact_id": "fact_999"}]}])


def test_removing_a_chapter_that_has_scenes_is_refused(service):
    story = _story(service)
    service.set_scenes(story["curated_id"], [{"chapter_id": "ch_02", "narration": "x", "grounding_mode": "general_knowledge"}])
    with pytest.raises(CurationError, match="removed chapters"):
        service.set_chapters(story["curated_id"], [{"title": "Diễn biến", "cluster_ids": ["c1"]}])


def test_estimate_reports_gaps_duplicates_and_background_share(service):
    story = _story(service)
    cid = story["curated_id"]
    ref = [{"cluster_id": "c1", "fact_id": "fact_002"}]
    service.set_scenes(
        cid,
        [
            {"chapter_id": "ch_01", "narration": "một hai ba bốn", "fact_refs": ref},
            {"chapter_id": "ch_01", "narration": "năm sáu", "fact_refs": ref},
            {"chapter_id": "ch_02", "narration": "nền " * 20, "grounding_mode": "general_knowledge"},
        ],
    )
    est = service.estimate(cid)
    ch1, ch2 = est["chapters"]
    assert ch1["target_seconds"] == 300.0 and ch2["target_seconds"] == 100
    assert ch1["available_facts"] == 3 and ch1["used_facts"] == 1 and ch1["unused_facts"] == 2
    assert est["gap_seconds"] == round(600 - est["narration_seconds"], 1)
    assert list(est["duplicate_fact_refs"]) == ["c1:fact:fact_002"]
    assert est["general_knowledge_ratio"] > 0.15
    assert any("general_knowledge" in w for w in est["warnings"])
    assert any(w.startswith("ch_01: facts cover") for w in est["warnings"])


def test_estimate_flags_facts_dropped_by_a_newer_fact_sheet(service, db):
    story = _story(service)
    cid = story["curated_id"]
    service.set_scenes(cid, [{"chapter_id": "ch_02", "narration": "x", "fact_refs": [{"cluster_id": "c2", "fact_id": "fact_001"}]}])
    db.fact_sheets.insert_one({"cluster_id": "c2", "revision": 2, "confirmed_facts": [_fact("fact_001", "khác", key="fact:new")]})
    assert service.estimate(cid)["stale_fact_refs"] == ["c2:fact:fact_001"]


def test_routes_map_errors_to_http_status(service):
    app = FastAPI()
    app.include_router(create_curation_router(service))
    client = TestClient(app)
    prefix = "/story-intelligence/curation"

    assert client.get(f"{prefix}/clusters", params={"q": "bão"}).json()["count"] == 2
    created = client.post(f"{prefix}/stories", json={"title": "t", "central_question": "q?", "chapters": [{"title": "a", "cluster_ids": ["c1"]}]})
    assert created.status_code == 200
    cid = created.json()["curated_id"]
    bad = client.put(f"{prefix}/stories/{cid}/scenes", json={"scenes": [{"chapter_id": "nope", "narration": "x"}]})
    assert bad.status_code == 400
    assert client.get(f"{prefix}/stories/missing").status_code == 404
    assert client.get(f"{prefix}/stories/{cid}/estimate").json()["target_seconds"] == 1800
    assert client.patch(f"{prefix}/stories/{cid}", json={"status": "ready"}).json()["status"] == "ready"
    assert client.delete(f"{prefix}/stories/{cid}").status_code == 200
