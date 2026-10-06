import pytest

from services.cluster_grouping_service import (
    ClusterGroupAlreadyExists,
    ClusterGroupingService,
)
from settings.exceptions import ClusterGroupNotFound, ClusterNotFound


class FakeClusterRepository:
    def __init__(self, clusters):
        self._clusters = {c["cluster_id"]: c for c in clusters}

    def get(self, cluster_id):
        return self._clusters.get(cluster_id)


class FakeGroupRepository:
    def __init__(self):
        self._groups = {}

    def get(self, group_id):
        return self._groups.get(group_id)

    def create(self, document):
        self._groups[document["group_id"]] = document
        return document

    def update(self, group_id, changes):
        self._groups[group_id].update(changes)
        return self._groups[group_id]

    def list(self, status=None, limit=50):
        return [g for g in self._groups.values() if status is None or g["status"] == status]

    def find_active_for_cluster(self, cluster_id):
        return next(
            (
                g
                for g in self._groups.values()
                if cluster_id in g["member_cluster_ids"]
                and g["status"] in ("proposed", "approved", "materialized")
            ),
            None,
        )


class FakeMatcher:
    def __init__(self, matches):
        self._matches = matches

    def find_candidates(self, seed_cluster):
        return self._matches


class FakeMaterializer:
    def __init__(self, result=None):
        self.result = result or {"cluster_id": "group_synthetic"}
        self.calls = []

    def materialize(self, group):
        self.calls.append(group)
        return self.result


def _service(clusters=None, matches=None, materializer=None):
    clusters = clusters or FakeClusterRepository(
        [
            {"cluster_id": "seed", "canonical_title": "Seed title", "category_id": "thoi-su"},
            {"cluster_id": "match1", "canonical_title": "Match title", "category_id": "thoi-su"},
        ]
    )
    groups = FakeGroupRepository()
    matcher = FakeMatcher(
        matches
        if matches is not None
        else [{"cluster_id": "match1", "score": 0.5, "reason_codes": []}]
    )
    materializer = materializer or FakeMaterializer()
    return ClusterGroupingService(clusters, groups, matcher, materializer), groups, materializer


def test_propose_creates_a_group_with_seed_and_matches():
    service, groups, _ = _service()

    group = service.propose("seed")

    assert group["status"] == "proposed"
    assert group["member_cluster_ids"] == ["seed", "match1"]
    assert groups.get(group["group_id"]) == group


def test_propose_raises_when_seed_cluster_missing():
    service, _, _ = _service(clusters=FakeClusterRepository([]))

    with pytest.raises(ClusterNotFound):
        service.propose("seed")


def test_propose_raises_when_seed_already_in_an_active_group():
    service, _, _ = _service()
    service.propose("seed")

    with pytest.raises(ClusterGroupAlreadyExists):
        service.propose("seed")


def test_propose_drops_matches_already_claimed_by_another_group():
    service, groups, _ = _service()
    groups.create({"group_id": "grp_other", "status": "proposed", "member_cluster_ids": ["match1"]})

    group = service.propose("seed")

    assert group["member_cluster_ids"] == ["seed"]


def test_approve_materializes_and_marks_group_materialized():
    service, _, materializer = _service()
    group = service.propose("seed")

    approved = service.approve(group["group_id"])

    assert approved["status"] == "materialized"
    assert approved["materialized_cluster_id"] == "group_synthetic"
    assert materializer.calls == [group]


def test_approve_is_idempotent_once_materialized():
    service, _, materializer = _service()
    group = service.propose("seed")
    service.approve(group["group_id"])

    service.approve(group["group_id"])

    assert len(materializer.calls) == 1


def test_approve_rejects_a_group_with_fewer_than_two_members():
    service, _, _ = _service(matches=[])
    group = service.propose("seed")

    with pytest.raises(ValueError):
        service.approve(group["group_id"])


def test_approve_raises_for_unknown_group():
    service, _, _ = _service()

    with pytest.raises(ClusterGroupNotFound):
        service.approve("nope")


def test_reject_marks_group_rejected():
    service, _, _ = _service()
    group = service.propose("seed")

    rejected = service.reject(group["group_id"])

    assert rejected["status"] == "rejected"


def test_get_detail_resolves_member_cluster_summaries():
    service, _, _ = _service()
    group = service.propose("seed")

    detail = service.get_detail(group["group_id"])

    assert [m["cluster_id"] for m in detail["members"]] == ["seed", "match1"]
    assert detail["members"][0]["canonical_title"] == "Seed title"
    assert detail["members"][1]["canonical_title"] == "Match title"


def test_get_detail_marks_a_deleted_member_as_missing_without_raising():
    clusters = FakeClusterRepository([{"cluster_id": "seed", "canonical_title": "Seed title", "category_id": "thoi-su"}])
    service, _, _ = _service(clusters=clusters, matches=[])
    group = service.propose("seed")
    # Simulate the other member having been removed from story_clusters
    # after the group was proposed.
    group["member_cluster_ids"].append("gone")

    detail = service.get_detail(group["group_id"])

    assert detail["members"][-1] == {
        "cluster_id": "gone",
        "canonical_title": None,
        "category_id": None,
        "article_count": None,
        "status": None,
        "missing": True,
    }


def test_list_with_members_enriches_every_group():
    service, _, _ = _service()
    service.propose("seed")

    groups = service.list_with_members()

    assert len(groups) == 1
    assert [m["cluster_id"] for m in groups[0]["members"]] == ["seed", "match1"]
