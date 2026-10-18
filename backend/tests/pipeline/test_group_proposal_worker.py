"""Tests for pipeline/grouping/worker.py: the full propose -> resolve ->
reconcile cycle driven by repeated run() ticks, against a real
StoryApiServices pipeline (mongomock) -- only ScriptPlanner.build() is
stubbed (its own qa_blocks/content_sufficiency logic is covered by
tests/scripting/test_script_planner.py; this file is about the worker's own
orchestration decisions)."""

from datetime import datetime, timezone

import mongomock

from pipeline.grouping.worker import GroupProposalWorker
from repositories import ensure_indexes
from services.story_api_services import StoryApiServices

_NOW = datetime(2026, 1, 1, tzinfo=timezone.utc)


def _cluster(cluster_id, **overrides):
    doc = {
        "cluster_id": cluster_id,
        "canonical_title": f"Title {cluster_id}",
        "category_id": "thoi-su",
        "status": "developing",
        "article_count": 4,
        "independent_source_count": 2,
        "representative_item_id": f"item_{cluster_id}",
        "source_ids": ["vnexpress"],
        "entities": {
            "people": ["Nguyễn Tiến Thảo"],
            "organizations": ["Bộ Giáo dục và Đào tạo"],
            "locations": [],
        },
        "keywords": ["k1"],
        "candidate_tokens": ["tuyen", "sinh", "dai", "hoc", "2027"],
        "first_published_at": _NOW,
        "last_activity_at": _NOW,
        "trend": {"score": 10, "level": "normal"},
        "trend_eligible": True,
        "clustering": {"review_required": False},
    }
    doc.update(overrides)
    return doc


def _fact_sheet(cluster_id, **overrides):
    doc = {
        "cluster_id": cluster_id,
        "revision": 1,
        "status": "draft",
        "event": {"title": f"Event {cluster_id}", "category_id": "thoi-su"},
        "confirmed_facts": [
            {"fact_id": "fact_001", "sentence": f"Sự kiện tại {cluster_id} xảy ra hôm nay."}
        ],
        "single_source_facts": [],
        "conflicting_facts": [],
        "unknowns": [],
        "timeline": [],
        "source_summary": [],
        "updated_at": _NOW,
    }
    doc.update(overrides)
    return doc


def _build_pipeline(db):
    ensure_indexes(db)
    return StoryApiServices(db)


def _worker(pipeline, *, sufficient=True):
    worker = GroupProposalWorker(
        pipeline.cluster_grouping, pipeline.clusters, pipeline.script_planner, pipeline.video_jobs
    )
    status = "READY_FOR_WRITER" if sufficient else "INSUFFICIENT"
    pipeline.script_planner.build = lambda fact_sheet, template_id: {"status": status}
    return worker


def test_run_proposes_and_approves_a_group_of_matching_clusters():
    db = mongomock.MongoClient().db
    pipeline = _build_pipeline(db)
    db.story_clusters.insert_many([_cluster("a"), _cluster("b")])
    db.fact_sheets.insert_many([_fact_sheet("a"), _fact_sheet("b")])
    worker = _worker(pipeline, sufficient=True)

    counters = worker.run()

    assert counters["proposed"] == 1
    assert counters["approved"] == 1
    group = db.cluster_groups.find_one({"status": "materialized"})
    assert sorted(group["member_cluster_ids"]) == ["a", "b"]
    group_cluster_id = group["materialized_cluster_id"]
    synthetic = db.story_clusters.find_one({"cluster_id": group_cluster_id})
    assert synthetic["is_group"] is True
    assert db.story_clusters.find_one({"cluster_id": "a"})["folded_into_group_id"] == group_cluster_id
    assert db.story_clusters.find_one({"cluster_id": "b"})["folded_into_group_id"] == group_cluster_id


def test_run_rejects_a_proposal_that_fails_content_sufficiency_without_folding_members():
    db = mongomock.MongoClient().db
    pipeline = _build_pipeline(db)
    db.story_clusters.insert_many([_cluster("a"), _cluster("b")])
    db.fact_sheets.insert_many([_fact_sheet("a"), _fact_sheet("b")])
    worker = _worker(pipeline, sufficient=False)

    counters = worker.run()

    assert counters["proposed"] == 1
    assert counters["rejected"] == 1
    group = db.cluster_groups.find_one({})
    assert group["status"] == "rejected"
    assert "folded_into_group_id" not in db.story_clusters.find_one({"cluster_id": "a"})
    assert "folded_into_group_id" not in db.story_clusters.find_one({"cluster_id": "b"})


def test_run_rejects_a_lone_seed_with_no_real_match():
    db = mongomock.MongoClient().db
    pipeline = _build_pipeline(db)
    db.story_clusters.insert_one(
        _cluster("lonely", entities={"people": [], "organizations": [], "locations": []}, candidate_tokens=["unique", "tokens", "here"])
    )
    db.fact_sheets.insert_one(_fact_sheet("lonely"))
    worker = _worker(pipeline, sufficient=True)

    counters = worker.run()

    assert counters["proposed"] == 0
    assert db.cluster_groups.count_documents({}) == 1
    assert db.cluster_groups.find_one({})["status"] == "rejected"


def test_run_grows_an_existing_materialized_group_with_a_newly_matching_cluster():
    db = mongomock.MongoClient().db
    pipeline = _build_pipeline(db)
    db.story_clusters.insert_many([_cluster("a"), _cluster("b")])
    db.fact_sheets.insert_many([_fact_sheet("a"), _fact_sheet("b")])
    worker = _worker(pipeline, sufficient=True)
    worker.run()  # proposes + approves the initial a/b group
    group = db.cluster_groups.find_one({"status": "materialized"})
    group_cluster_id = group["materialized_cluster_id"]

    # A fresh cluster appears later with the same strong overlap -- the
    # kind of thing a multi-day developing story keeps producing.
    db.story_clusters.insert_one(_cluster("c"))
    db.fact_sheets.insert_one(_fact_sheet("c"))

    counters = worker.run()

    assert counters["grown"] == 1
    grown_group = db.cluster_groups.find_one({"group_id": group["group_id"]})
    assert sorted(grown_group["member_cluster_ids"]) == ["a", "b", "c"]
    assert db.story_clusters.find_one({"cluster_id": "c"})["folded_into_group_id"] == group_cluster_id
    merged_sheet = db.fact_sheets.find_one({"cluster_id": group_cluster_id}, sort=[("revision", -1)])
    assert merged_sheet["revision"] == 2


def test_run_shrinks_a_materialized_group_by_dropping_a_member_that_no_longer_fits():
    db = mongomock.MongoClient().db
    pipeline = _build_pipeline(db)
    db.story_clusters.insert_many([_cluster("a"), _cluster("b")])
    db.fact_sheets.insert_many([_fact_sheet("a"), _fact_sheet("b")])
    worker = _worker(pipeline, sufficient=True)
    worker.run()
    group = db.cluster_groups.find_one({"status": "materialized"})
    group_cluster_id = group["materialized_cluster_id"]

    # Manually force "b" to no longer overlap "a" at all -- simulates a
    # false-positive match drifting apart (cluster_matcher.py's own
    # docstring: expected and intentional at propose time).
    db.story_clusters.update_one(
        {"cluster_id": "b"},
        {
            "$set": {
                "entities": {"people": [], "organizations": [], "locations": []},
                "candidate_tokens": ["hoan", "toan", "khac", "biet"],
            }
        },
    )

    counters = worker.run()

    # "b" no longer fitting "a" also means "a" no longer fits "b" (the
    # score is symmetric) -- both get flagged, dropping the group to zero
    # survivors, so it dissolves outright rather than surviving with one.
    assert counters["shrunk"] == 1
    assert counters["dissolved"] == 1
    reloaded = db.cluster_groups.find_one({"group_id": group["group_id"]})
    assert reloaded["status"] == "rejected"
    assert "folded_into_group_id" not in db.story_clusters.find_one({"cluster_id": "a"})
    assert "folded_into_group_id" not in db.story_clusters.find_one({"cluster_id": "b"})
    assert db.story_clusters.find_one({"cluster_id": group_cluster_id})["status"] == "closed"


def test_run_dissolves_a_shrunk_group_that_no_longer_passes_content_sufficiency():
    db = mongomock.MongoClient().db
    pipeline = _build_pipeline(db)
    db.story_clusters.insert_many([_cluster("a"), _cluster("b"), _cluster("c")])
    db.fact_sheets.insert_many([_fact_sheet("a"), _fact_sheet("b"), _fact_sheet("c")])
    worker = _worker(pipeline, sufficient=True)
    worker.run()  # a single propose() call picks up both matches -- one 3-member group
    group = db.cluster_groups.find_one({"status": "materialized"})
    group_cluster_id = group["materialized_cluster_id"]
    assert sorted(group["member_cluster_ids"]) == ["a", "b", "c"]

    # "c" drifts away from the other two -- shrink drops it, leaving a/b
    # (still >= 2 on its own), but the stub now says even a/b alone no
    # longer clears qna-news's content-sufficiency bar.
    db.story_clusters.update_one(
        {"cluster_id": "c"},
        {
            "$set": {
                "entities": {"people": [], "organizations": [], "locations": []},
                "candidate_tokens": ["hoan", "toan", "khac", "biet"],
            }
        },
    )
    pipeline.script_planner.build = lambda fact_sheet, template_id: {"status": "INSUFFICIENT"}

    counters = worker.run()

    assert counters["shrunk"] == 1
    assert counters["dissolved"] == 1
    reloaded = db.cluster_groups.find_one({"group_id": group["group_id"]})
    assert reloaded["status"] == "rejected"
    for cluster_id in ("a", "b", "c"):
        assert "folded_into_group_id" not in db.story_clusters.find_one({"cluster_id": cluster_id})
    assert db.story_clusters.find_one({"cluster_id": group_cluster_id})["status"] == "closed"


def test_run_never_touches_a_materialized_group_once_its_video_job_exists():
    db = mongomock.MongoClient().db
    pipeline = _build_pipeline(db)
    db.story_clusters.insert_many([_cluster("a"), _cluster("b")])
    db.fact_sheets.insert_many([_fact_sheet("a"), _fact_sheet("b")])
    worker = _worker(pipeline, sufficient=True)
    worker.run()
    group = db.cluster_groups.find_one({"status": "materialized"})
    group_cluster_id = group["materialized_cluster_id"]
    db.cluster_video_jobs.insert_one({"cluster_id": group_cluster_id, "status": "GENERATING"})
    # A fresh, strongly-matching cluster appears, and "b" is also mangled
    # into a non-fit -- both would normally trigger grow+shrink.
    db.story_clusters.insert_one(_cluster("c"))
    db.fact_sheets.insert_one(_fact_sheet("c"))
    db.story_clusters.update_one(
        {"cluster_id": "b"},
        {
            "$set": {
                "entities": {"people": [], "organizations": [], "locations": []},
                "candidate_tokens": ["hoan", "toan", "khac", "biet"],
            }
        },
    )

    counters = worker.run()

    assert counters["grown"] == 0
    assert counters["shrunk"] == 0
    reloaded = db.cluster_groups.find_one({"group_id": group["group_id"]})
    assert sorted(reloaded["member_cluster_ids"]) == ["a", "b"]


# --- Follow-up flagging (job 4) and topic-series proposing (job 5) ---
# Each test below wires only the ONE new matcher under test
# (followup_matcher= or topic_grouping=), leaving the other at its
# default None -- pipeline.cluster_grouping (same-event) is always active
# regardless, same as every test above, so fixtures are deliberately
# shaped (closed candidates excluded from same-event's pool; disjoint
# entities so blended same-event scoring stays low) to avoid an unrelated
# same-event match muddying the assertions.


def test_run_flags_a_resurfacing_cluster_against_an_older_closed_cluster():
    db = mongomock.MongoClient().db
    pipeline = _build_pipeline(db)
    # Same entities/candidate_tokens on both -- "old" already closed
    # (72h-inactivity auto-close), "new" is a later article about the same
    # real event. Same-event matching never sees "old" at all (its own
    # find_candidates excludes closed clusters), so this only exercises
    # FollowupMatcher.
    db.story_clusters.insert_many([_cluster("old", status="closed"), _cluster("new")])
    worker = GroupProposalWorker(
        pipeline.cluster_grouping,
        pipeline.clusters,
        pipeline.script_planner,
        pipeline.video_jobs,
        followup_matcher=pipeline.followup_matcher,
    )

    counters = worker.run()

    assert counters["flagged_followups"] == 1
    reloaded = db.story_clusters.find_one({"cluster_id": "new"})
    assert reloaded["followup_checked_at"] is not None
    assert [f["cluster_id"] for f in reloaded["possible_followup_of"]] == ["old"]
    assert reloaded["possible_followup_of"][0]["score"] > 0


def test_run_only_checks_a_cluster_once():
    db = mongomock.MongoClient().db
    pipeline = _build_pipeline(db)
    db.story_clusters.insert_one(_cluster("solo"))
    worker = GroupProposalWorker(
        pipeline.cluster_grouping,
        pipeline.clusters,
        pipeline.script_planner,
        pipeline.video_jobs,
        followup_matcher=pipeline.followup_matcher,
    )

    worker.run()
    first_checked_at = db.story_clusters.find_one({"cluster_id": "solo"})["followup_checked_at"]

    counters = worker.run()

    assert counters["flagged_followups"] == 0
    assert db.story_clusters.find_one({"cluster_id": "solo"})["followup_checked_at"] == first_checked_at


def test_run_proposes_a_topic_series_group_and_leaves_it_proposed():
    db = mongomock.MongoClient().db
    pipeline = _build_pipeline(db)
    # Disjoint entities (no ENTITY_OVERLAP) but overlapping theme keywords
    # at a Jaccard (2/6 = 0.33) that clears TOPIC_MATCH_THRESHOLD (0.20)
    # while staying under GROUP_MATCH_THRESHOLD's blended score if it were
    # ever (incorrectly) scored by the same-event matcher. "other" is also
    # closed, which same-event matching never considers anyway -- belt and
    # suspenders against an unrelated same-event match in this test.
    seed = _cluster(
        "seed",
        entities={"people": [], "organizations": [], "locations": []},
        candidate_tokens=["tai", "nan", "lao", "dong"],
    )
    other = _cluster(
        "other",
        status="closed",
        entities={"people": [], "organizations": [], "locations": []},
        candidate_tokens=["tai", "nan", "cong", "truong"],
    )
    db.story_clusters.insert_many([seed, other])
    worker = GroupProposalWorker(
        pipeline.cluster_grouping,
        pipeline.clusters,
        pipeline.script_planner,
        pipeline.video_jobs,
        topic_grouping=pipeline.topic_grouping,
    )
    # A generous qna-news stub -- if a topic_series proposal were ever
    # (incorrectly) handed to the same-event resolve step, this would
    # auto-approve it. Staying "proposed" below proves the resolve step
    # structurally never runs for this group_type, not that the stub
    # happens to reject it.
    pipeline.script_planner.build = lambda fact_sheet, template_id: {"status": "READY_FOR_WRITER"}

    counters = worker.run()

    assert counters["topic_proposed"] == 1
    group = db.cluster_groups.find_one({"group_type": "topic_series"})
    assert group is not None
    assert group["status"] == "proposed"
    assert sorted(group["member_cluster_ids"]) == ["other", "seed"]


def test_run_never_resolves_or_reconciles_a_topic_series_group():
    db = mongomock.MongoClient().db
    pipeline = _build_pipeline(db)
    proposed = {
        "group_id": "grp_topic_proposed",
        "status": "proposed",
        "group_type": "topic_series",
        "seed_cluster_id": "x",
        "member_cluster_ids": ["x", "y"],
        "canonical_title": "Topic proposed",
        "category_id": "thoi-su",
        "match_details": [],
        "materialized_cluster_id": None,
        "created_at": _NOW,
        "updated_at": _NOW,
    }
    materialized = {
        "group_id": "grp_topic_materialized",
        "status": "materialized",
        "group_type": "topic_series",
        "seed_cluster_id": "x2",
        "member_cluster_ids": ["x2", "y2"],
        "canonical_title": "Topic materialized",
        "category_id": "thoi-su",
        "match_details": [],
        "materialized_cluster_id": "group_synth_topic",
        "created_at": _NOW,
        "updated_at": _NOW,
    }
    db.cluster_groups.insert_many([proposed, materialized])
    worker = GroupProposalWorker(
        pipeline.cluster_grouping, pipeline.clusters, pipeline.script_planner, pipeline.video_jobs
    )
    # Same reasoning as above: a generous stub that would auto-approve a
    # same-event proposal, so staying untouched proves the group_type
    # filter in _resolve_proposed_groups/_reconcile_materialized_groups is
    # what protects these, not luck.
    pipeline.script_planner.build = lambda fact_sheet, template_id: {"status": "READY_FOR_WRITER"}

    counters = worker.run()

    assert counters["approved"] == 0
    assert counters["rejected"] == 0
    assert counters["grown"] == 0
    assert counters["shrunk"] == 0
    reloaded_proposed = db.cluster_groups.find_one({"group_id": "grp_topic_proposed"})
    reloaded_materialized = db.cluster_groups.find_one({"group_id": "grp_topic_materialized"})
    assert reloaded_proposed["status"] == "proposed"
    assert reloaded_materialized["status"] == "materialized"
    assert reloaded_materialized["member_cluster_ids"] == ["x2", "y2"]
