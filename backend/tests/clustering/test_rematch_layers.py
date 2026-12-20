"""Keyword-indexed candidates, cross-category near-duplicates, the cohesion
exception, rare anchors, no review flag at creation, and the rematch layer."""

from datetime import datetime, timedelta, timezone

import mongomock

from pipeline.clustering.cluster_service import ClusterService
from pipeline.clustering.rematch import ClusterRematchService
from pipeline.clustering.similarity_calculator import SimilarityCalculator, numeric_anchors
from repositories import (
    ClusterRepository,
    MembershipRepository,
    SourceItemRepository,
    ensure_indexes,
)

from .test_similarity import item

NOW = datetime.now(timezone.utc)


def make_db():
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    return db


def service(db):
    return ClusterService(
        SourceItemRepository(db), ClusterRepository(db), MembershipRepository(db)
    )


def add_item(db, ident, title, category="thoi-su", published=None):
    db.source_items.insert_one(
        {
            "_id": ident,
            "source_item_key": ident,
            "source_id": f"src-{ident}",
            "canonical_url": f"https://example.test/{ident}",
            "title_raw": title,
            "summary_raw": "",
            "category_id": category,
            "published_at": published or NOW,
        }
    )
    return ident


def test_numeric_anchors_skip_dates_years_and_small_numbers():
    tokens = ["50", "2026", "27/11", "1.500", "tỷ", "vụ", "123456"]
    assert numeric_anchors(tokens) == {"1.500", "123456"}


def test_shared_number_lowers_title_bar_but_needs_event_anchor():
    calc = SimilarityCalculator(semantic=None)
    a = item("1", "Bắt giam Nguyễn Văn Nam lừa đảo chiếm đoạt 150.000 USD")
    b = item("2", "Nguyễn Văn Nam bị khởi tố vụ chiếm đoạt 150.000 USD của khách")
    result = calc.calculate(a, b)
    assert "SHARED_RARE_ANCHOR" in result.reason_codes


def test_embedding_evidence_counts_when_provider_configured():
    class Fake:
        def similarity(self, left, right):
            return 0.95

    calc = SimilarityCalculator(semantic=Fake())
    a = item("1", "Ngân hàng Nhà nước điều chỉnh lãi suất điều hành")
    b = item("2", "NHNN thay đổi lãi suất điều hành mới nhất tuần này")
    assert "HIGH_EMBEDDING_SIMILARITY" in calc.calculate(a, b).reason_codes


def test_no_review_flag_when_match_falls_short():
    db = make_db()
    svc = service(db)
    add_item(db, "a", "Giá vàng SJC giảm mạnh phiên sáng nay")
    add_item(db, "b", "Thời tiết miền Bắc rét đậm kéo dài")
    for ident in ("a", "b"):
        svc.process_source_item(ident)
    assert db.cluster_memberships.count_documents({"assignment_status": "review_required"}) == 0
    assert db.story_clusters.count_documents({"clustering.review_required": True}) == 0


def test_index_finds_older_cluster_beyond_recency_limit(monkeypatch):
    import pipeline.clustering.candidate_finder as cf

    db = make_db()
    svc = service(db)
    add_item(db, "old", "Khởi tố vụ án lừa đảo chiếm đoạt 150.000 USD", "phap-luat", NOW - timedelta(days=20))
    svc.process_source_item("old")
    # recency path sees nothing: window 14d default, so shrink it to prove the index path
    monkeypatch.setattr(cf, "CANDIDATE_WINDOW_HOURS_DEFAULT", 1)
    monkeypatch.setattr(cf, "CANDIDATE_WINDOW_HOURS_EXTENDED", 1)
    new = svc.enrich(
        add_and_get(db, "new", "Vụ án lừa đảo chiếm đoạt 150.000 USD: khởi tố thêm bị can", "phap-luat", NOW)
    )
    found = svc.candidates.find(new)
    assert [c["cluster_id"] for c in found]


def add_and_get(db, ident, title, category, published):
    add_item(db, ident, title, category, published)
    return db.source_items.find_one({"_id": ident})


def test_index_window_is_a_week_for_other_categories(monkeypatch):
    import pipeline.clustering.candidate_finder as cf

    db = make_db()
    svc = service(db)
    add_item(db, "old", "Khởi tố vụ án lừa đảo chiếm đoạt 150.000 USD", "thoi-su", NOW - timedelta(days=20))
    svc.process_source_item("old")
    monkeypatch.setattr(cf, "CANDIDATE_WINDOW_HOURS_DEFAULT", 1)
    monkeypatch.setattr(cf, "CANDIDATE_WINDOW_HOURS_EXTENDED", 1)
    new = svc.enrich(add_and_get(db, "new", "Vụ án lừa đảo chiếm đoạt 150.000 USD: khởi tố thêm bị can", "thoi-su", NOW))
    assert svc.candidates.find(new) == []


def test_cross_category_identical_title_merges_but_loose_match_does_not():
    db = make_db()
    svc = service(db)
    title = "5 lời khuyên vệ sinh bồn nước đúng cách tại nhà"
    add_item(db, "a", title, "tam-su")
    first = svc.process_source_item("a")
    add_item(db, "b", title, "suc-khoe")
    second = svc.process_source_item("b")
    assert second["cluster_id"] == first["cluster_id"]

    add_item(db, "c", "5 lời khuyên vệ sinh bồn nước", "giao-duc")
    third = svc.process_source_item("c")
    # not near-identical enough across categories -> must not be pulled in by the index
    assert third["cluster_id"] != first["cluster_id"]


def test_near_duplicate_joins_multi_member_cluster_without_second_eligible_member():
    db = make_db()
    svc = service(db)
    add_item(db, "a", "Bão số 5 đổ bộ Quảng Ninh gây mưa lớn nhiều nơi")
    add_item(db, "b", "Quảng Ninh: bão số 5 gây mưa lớn, nhiều khu vực ngập")
    r1 = svc.process_source_item("a")
    svc.process_source_item("b")
    add_item(db, "c", "Bão số 5 đổ bộ Quảng Ninh gây mưa lớn nhiều nơi")
    r3 = svc.process_source_item("c")
    assert r3["cluster_id"] == r1["cluster_id"]


def test_rematch_dry_run_writes_nothing_and_apply_merges_and_clears_flags():
    db = make_db()
    svc = service(db)
    title = "Bão số 5 đổ bộ Quảng Ninh gây mưa lớn nhiều nơi"
    add_item(db, "a", title, "thoi-su", NOW - timedelta(hours=3))
    add_item(db, "b", title, "thoi-su", NOW - timedelta(hours=2))
    ca = svc.create_cluster(svc.enrich(db.source_items.find_one({"_id": "a"})))
    cb = svc.create_cluster(
        svc.enrich(db.source_items.find_one({"_id": "b"})), assignment_status="review_required"
    )
    svc.recalculate_cluster_metadata(ca["cluster_id"])
    svc.recalculate_cluster_metadata(cb["cluster_id"])

    rematch = ClusterRematchService(db)
    plan = rematch.run(from_days=1, limit=10)
    assert plan["mode"] == "dry-run" and plan["merge"] == 1
    assert db.cluster_memberships.count_documents({"assignment_status": "review_required"}) == 1
    assert db.story_clusters.count_documents({"status": "merged"}) == 0

    done = rematch.run(from_days=1, limit=10, apply=True)
    assert done["merge"] == 1
    assert db.story_clusters.count_documents({"status": "merged"}) == 1
    assert db.cluster_memberships.count_documents({"assignment_status": "review_required"}) == 0
    assert db.cluster_rematch_runs.count_documents({}) == 1


def test_rematch_without_match_still_clears_the_flag():
    db = make_db()
    svc = service(db)
    add_item(db, "a", "Thời tiết miền Bắc rét đậm kéo dài")
    c = svc.create_cluster(svc.enrich(db.source_items.find_one({"_id": "a"})), assignment_status="review_required")
    svc.recalculate_cluster_metadata(c["cluster_id"])
    result = ClusterRematchService(db).run(from_days=1, limit=10, apply=True)
    assert result["no_match"] == 1
    assert db.cluster_memberships.count_documents({"assignment_status": "review_required"}) == 0
    assert db.story_clusters.count_documents({"status": "merged"}) == 0


# ---- queue ---------------------------------------------------------------

from types import SimpleNamespace

from pipeline.clustering.rematch_queue import (
    MemoryGate,
    RematchWorker,
    enqueue_slices,
)


def gate(available_mb, total_mb=16000):
    return MemoryGate(
        min_free_mb=2000,
        min_free_percent=10,
        probe=lambda: SimpleNamespace(
            available=available_mb * 1024 * 1024, total=total_mb * 1024 * 1024
        ),
    )


def seed_pair(db):
    svc = service(db)
    title = "Bão số 5 đổ bộ Quảng Ninh gây mưa lớn nhiều nơi"
    add_item(db, "a", title, "thoi-su", NOW - timedelta(hours=3))
    add_item(db, "b", title, "thoi-su", NOW - timedelta(hours=2))
    ca = svc.create_cluster(svc.enrich(db.source_items.find_one({"_id": "a"})))
    cb = svc.create_cluster(
        svc.enrich(db.source_items.find_one({"_id": "b"})),
        assignment_status="review_required",
    )
    svc.recalculate_cluster_metadata(ca["cluster_id"])
    svc.recalculate_cluster_metadata(cb["cluster_id"])


def test_memory_gate_needs_absolute_and_percent_floor():
    assert gate(4000).ok()
    assert not gate(1500).ok()
    assert not gate(2500, total_mb=64000).ok()  # 3.9% free


def test_enqueue_makes_one_job_per_slice_newest_first():
    db = make_db()
    assert enqueue_slices(db, from_days=3, slice_days=1, now=NOW) == 3
    jobs = list(db.cluster_rematch_jobs.find({}))
    assert len(jobs) == 3 and all(j["apply"] is False for j in jobs)
    newest_first = sorted(jobs, key=lambda j: j["priority"], reverse=True)
    ends = [j["slice_end"] for j in newest_first]
    assert ends == sorted(ends, reverse=True)


def test_low_memory_claims_nothing():
    db = make_db()
    seed_pair(db)
    enqueue_slices(db, from_days=1, slice_days=1)
    result = RematchWorker(db, gate=gate(500)).run()
    assert result["paused"] and result["completed"] == 0
    job = db.cluster_rematch_jobs.find_one({})
    assert job["status"] == "pending" and job["attempts"] == 0


def test_dry_run_job_stores_plan_and_changes_no_cluster():
    db = make_db()
    seed_pair(db)
    enqueue_slices(db, from_days=1, slice_days=1)
    result = RematchWorker(db, gate=gate(8000), batch_size=1).run()
    assert result["completed"] == 1 and result["batches"] >= 1
    assert db.cluster_rematch_plans.count_documents({}) == 1
    assert db.story_clusters.count_documents({"status": "merged"}) == 0
    assert db.cluster_memberships.count_documents({"assignment_status": "review_required"}) == 1


def test_apply_job_is_ignored_without_allow_apply():
    db = make_db()
    seed_pair(db)
    enqueue_slices(db, from_days=1, slice_days=1, apply=True)
    assert RematchWorker(db, gate=gate(8000)).run()["completed"] == 0
    assert db.story_clusters.count_documents({"status": "merged"}) == 0
    done = RematchWorker(db, gate=gate(8000), allow_apply=True).run()
    assert done["completed"] == 1
    assert db.story_clusters.count_documents({"status": "merged"}) == 1


def test_memory_drop_mid_job_pauses_and_resumes_from_cursor():
    db = make_db()
    seed_pair(db)
    enqueue_slices(db, from_days=1, slice_days=1)
    states = iter([True, True, False])  # claim ok, batch 1 ok, batch 2 refused
    flaky = SimpleNamespace(ok=lambda: next(states, True))
    result = RematchWorker(db, gate=flaky, batch_size=1).run()
    assert result["paused"]
    job = db.cluster_rematch_jobs.find_one({})
    assert job["status"] == "pending" and job["cursor"] is not None and job["attempts"] == 0
    resumed = RematchWorker(db, gate=gate(8000), batch_size=1).run()
    assert resumed["completed"] == 1
