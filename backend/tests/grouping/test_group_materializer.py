from datetime import datetime, timezone

import pytest

from pipeline.grouping.group_materializer import GroupMaterializer


class FakeClusterRepository:
    def __init__(self, clusters):
        self._clusters = {c["cluster_id"]: c for c in clusters}
        self.updates = []

    def get(self, cluster_id):
        return self._clusters.get(cluster_id)

    def create(self, document):
        self._clusters[document["cluster_id"]] = document
        return document

    def update(self, cluster_id, changes):
        self.updates.append((cluster_id, changes))
        self._clusters[cluster_id].update(changes)
        return self._clusters[cluster_id]


class FakeFactSheetRepository:
    def __init__(self, sheets_by_cluster):
        self._sheets = sheets_by_cluster
        self.created = []

    def get_latest(self, cluster_id):
        return self._sheets.get(cluster_id)

    def create(self, document):
        self.created.append(document)
        return document


def _cluster(cluster_id, **overrides):
    base = {
        "cluster_id": cluster_id,
        "canonical_title": f"Title {cluster_id}",
        "category_id": "thoi-su",
        "source_ids": ["vnexpress"],
        "article_count": 3,
        "independent_source_count": 2,
        "representative_item_id": f"item_{cluster_id}",
        "entities": {"people": ["A"], "organizations": [], "locations": []},
        "keywords": ["k1"],
        "candidate_tokens": ["k1"],
        "first_published_at": datetime(2026, 9, 1, tzinfo=timezone.utc),
        "last_activity_at": datetime(2026, 9, 1, tzinfo=timezone.utc),
        "trend": {"score": 10, "level": "normal"},
        "trend_eligible": True,
    }
    base.update(overrides)
    return base


def _fact_sheet(cluster_id, confirmed=None, single=None, timeline=None, updated_at=None):
    return {
        "cluster_id": cluster_id,
        "event": {"title": f"Event {cluster_id}", "category_id": "thoi-su"},
        "confirmed_facts": confirmed or [],
        "single_source_facts": single or [],
        "conflicting_facts": [],
        "unknowns": [],
        "timeline": timeline or [],
        "source_summary": [
            {"source_id": "vnexpress", "source_item_id": "x", "contribution": "Nội dung bài viết"}
        ],
        "updated_at": updated_at or datetime(2026, 9, 1, tzinfo=timezone.utc),
    }


def test_materialize_merges_clusters_and_folds_members():
    cluster_a = _cluster("a", last_activity_at=datetime(2026, 9, 1, tzinfo=timezone.utc))
    cluster_b = _cluster("b", last_activity_at=datetime(2026, 9, 5, tzinfo=timezone.utc))
    clusters = FakeClusterRepository([cluster_a, cluster_b])
    sheets = FakeFactSheetRepository(
        {
            "a": _fact_sheet("a", confirmed=[{"fact_id": "fact_001", "sentence": "Sự kiện A xảy ra hôm nay."}]),
            "b": _fact_sheet("b", confirmed=[{"fact_id": "fact_001", "sentence": "Diễn biến B tiếp theo sau đó."}]),
        }
    )
    materializer = GroupMaterializer(clusters, sheets)
    group = {"group_id": "grp_1", "member_cluster_ids": ["a", "b"], "canonical_title": "Merged title"}

    result = materializer.materialize(group)

    assert result["is_group"] is True
    assert result["member_cluster_ids"] == ["a", "b"]
    assert result["article_count"] == 6
    assert result["canonical_title"] == "Merged title"
    assert result["last_activity_at"] == datetime(2026, 9, 5, tzinfo=timezone.utc)

    folded_ids = {cid: changes["folded_into_group_id"] for cid, changes in clusters.updates}
    assert folded_ids == {"a": result["cluster_id"], "b": result["cluster_id"]}


def test_materialize_renumbers_fact_ids_across_merged_sheets():
    clusters = FakeClusterRepository([_cluster("a"), _cluster("b")])
    sheets = FakeFactSheetRepository(
        {
            "a": _fact_sheet("a", confirmed=[{"fact_id": "fact_001", "sentence": "Sự kiện A xảy ra hôm nay."}]),
            "b": _fact_sheet("b", confirmed=[{"fact_id": "fact_001", "sentence": "Diễn biến B tiếp theo sau đó."}]),
        }
    )
    materializer = GroupMaterializer(clusters, sheets)
    group = {"group_id": "grp_1", "member_cluster_ids": ["a", "b"]}

    materializer.materialize(group)

    merged_sheet = sheets.created[0]
    assert [f["fact_id"] for f in merged_sheet["confirmed_facts"]] == ["fact_001", "fact_002"]


def test_materialize_dedupes_near_identical_facts_across_members():
    clusters = FakeClusterRepository([_cluster("a"), _cluster("b")])
    sheets = FakeFactSheetRepository(
        {
            "a": _fact_sheet(
                "a", confirmed=[{"fact_id": "fact_001", "sentence": "Bộ GD&ĐT công bố dự thảo mới hôm nay."}]
            ),
            "b": _fact_sheet(
                "b", confirmed=[{"fact_id": "fact_001", "sentence": "Bộ GD&ĐT công bố dự thảo mới hôm nay."}]
            ),
        }
    )
    materializer = GroupMaterializer(clusters, sheets)
    group = {"group_id": "grp_1", "member_cluster_ids": ["a", "b"]}

    materializer.materialize(group)

    merged_sheet = sheets.created[0]
    assert len(merged_sheet["confirmed_facts"]) == 1


def test_materialize_merges_and_sorts_timeline_nulling_stale_fact_ids():
    clusters = FakeClusterRepository([_cluster("a"), _cluster("b")])
    sheets = FakeFactSheetRepository(
        {
            "a": _fact_sheet(
                "a", timeline=[{"event_time": "2026-09-05", "description": "Mốc sau.", "fact_id": "fact_002"}]
            ),
            "b": _fact_sheet(
                "b", timeline=[{"event_time": "2026-09-01", "description": "Mốc trước.", "fact_id": "fact_001"}]
            ),
        }
    )
    materializer = GroupMaterializer(clusters, sheets)
    group = {"group_id": "grp_1", "member_cluster_ids": ["a", "b"]}

    materializer.materialize(group)

    merged_sheet = sheets.created[0]
    assert [e["description"] for e in merged_sheet["timeline"]] == ["Mốc trước.", "Mốc sau."]
    assert all(e["fact_id"] is None for e in merged_sheet["timeline"])


def test_materialize_raises_when_member_cluster_missing():
    clusters = FakeClusterRepository([_cluster("a")])
    sheets = FakeFactSheetRepository({"a": _fact_sheet("a")})
    materializer = GroupMaterializer(clusters, sheets)
    group = {"group_id": "grp_1", "member_cluster_ids": ["a", "missing"]}

    with pytest.raises(ValueError):
        materializer.materialize(group)


def test_materialize_raises_when_fact_sheet_missing():
    clusters = FakeClusterRepository([_cluster("a"), _cluster("b")])
    sheets = FakeFactSheetRepository({"a": _fact_sheet("a")})
    materializer = GroupMaterializer(clusters, sheets)
    group = {"group_id": "grp_1", "member_cluster_ids": ["a", "b"]}

    with pytest.raises(ValueError):
        materializer.materialize(group)
