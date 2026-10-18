import pytest

from services.cluster_grouping_service import (
    ClusterGroupAlreadyExists,
    ClusterGroupingService,
)
from settings.exceptions import ClusterGroupNotFound, ClusterNotFound


class FakeClusterRepository:
    def __init__(self, clusters):
        self._clusters = {c["cluster_id"]: c for c in clusters}
        self.updates = []

    def get(self, cluster_id):
        return self._clusters.get(cluster_id)

    def update(self, cluster_id, changes):
        self.updates.append((cluster_id, changes))
        self._clusters[cluster_id].update(changes)
        return self._clusters[cluster_id]

    def unset(self, cluster_id, fields):
        for field in fields:
            self._clusters[cluster_id].pop(field, None)
        return self._clusters[cluster_id]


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

    @staticmethod
    def _matches_group_type(group, group_type):
        # Mirrors ClusterGroupRepository._group_type_query: "same_event"
        # also matches a group doc with no group_type at all (pre-existing
        # before this field existed).
        if group_type is None:
            return True
        if group_type == "same_event":
            return group.get("group_type") in (None, "same_event")
        return group.get("group_type") == group_type

    def list(self, status=None, group_type=None, limit=50):
        return [
            g
            for g in self._groups.values()
            if (status is None or g["status"] == status)
            and self._matches_group_type(g, group_type)
        ]

    def find_active_for_cluster(self, cluster_id, group_type=None):
        return next(
            (
                g
                for g in self._groups.values()
                if cluster_id in g["member_cluster_ids"]
                and g["status"] in ("proposed", "approved", "materialized")
                and self._matches_group_type(g, group_type)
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
        self.rematerialize_calls = []

    def materialize(self, group):
        self.calls.append(group)
        return self.result

    def rematerialize(self, group, group_cluster_id, previous_member_ids):
        self.rematerialize_calls.append((group, group_cluster_id, previous_member_ids))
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


def test_add_members_grows_a_proposed_group_without_rematerializing():
    service, _, materializer = _service()
    group = service.propose("seed")

    grown = service.add_members(group["group_id"], ["match2"])

    assert grown["member_cluster_ids"] == ["seed", "match1", "match2"]
    assert grown["status"] == "proposed"
    assert materializer.rematerialize_calls == []


def test_add_members_drops_candidates_already_a_member_or_claimed_elsewhere():
    service, groups, _ = _service()
    group = service.propose("seed")
    groups.create(
        {"group_id": "grp_other", "status": "proposed", "member_cluster_ids": ["match2"]}
    )

    unchanged = service.add_members(group["group_id"], ["match1", "match2"])

    assert unchanged["member_cluster_ids"] == ["seed", "match1"]


def test_add_members_rematerializes_an_already_materialized_group_in_place():
    service, _, materializer = _service()
    group = service.propose("seed")
    service.approve(group["group_id"])

    grown = service.add_members(group["group_id"], ["match2"])

    assert grown["member_cluster_ids"] == ["seed", "match1", "match2"]
    assert len(materializer.rematerialize_calls) == 1
    _, group_cluster_id, previous_member_ids = materializer.rematerialize_calls[0]
    assert group_cluster_id == "group_synthetic"
    assert previous_member_ids == ["seed", "match1"]


def test_remove_members_unfolds_and_rematerializes_when_group_stays_valid():
    clusters = FakeClusterRepository(
        [
            {"cluster_id": "seed", "canonical_title": "Seed", "category_id": "thoi-su"},
            {"cluster_id": "match1", "canonical_title": "Match1", "category_id": "thoi-su"},
            {"cluster_id": "match2", "canonical_title": "Match2", "category_id": "thoi-su", "folded_into_group_id": "grp_1"},
        ]
    )
    service, groups, materializer = _service(
        clusters=clusters,
        matches=[
            {"cluster_id": "match1", "score": 0.5, "reason_codes": []},
            {"cluster_id": "match2", "score": 0.4, "reason_codes": []},
        ],
    )
    group = service.propose("seed")
    service.approve(group["group_id"])

    shrunk = service.remove_members(group["group_id"], ["match2"])

    assert shrunk["member_cluster_ids"] == ["seed", "match1"]
    assert shrunk["status"] == "materialized"
    assert "folded_into_group_id" not in clusters.get("match2")
    assert len(materializer.rematerialize_calls) == 1


def test_remove_members_dissolves_the_group_when_fewer_than_two_members_remain():
    clusters = FakeClusterRepository(
        [
            {"cluster_id": "seed", "canonical_title": "Seed", "category_id": "thoi-su", "folded_into_group_id": "grp_1"},
            {"cluster_id": "match1", "canonical_title": "Match1", "category_id": "thoi-su", "folded_into_group_id": "grp_1"},
            {"cluster_id": "group_synthetic", "status": "developing"},
        ]
    )
    service, groups, materializer = _service(clusters=clusters)
    group = service.propose("seed")
    service.approve(group["group_id"])

    dissolved = service.remove_members(group["group_id"], ["match1"])

    assert dissolved["status"] == "rejected"
    assert "folded_into_group_id" not in clusters.get("seed")
    assert "folded_into_group_id" not in clusters.get("match1")
    assert clusters.get("group_synthetic")["status"] == "closed"
    # Dropping below 2 dissolves outright -- never rematerializes a
    # single-member group.
    assert materializer.rematerialize_calls == []


def test_remove_members_is_a_noop_when_none_of_the_given_ids_are_members():
    service, _, materializer = _service()
    group = service.propose("seed")

    unchanged = service.remove_members(group["group_id"], ["nope"])

    assert unchanged["member_cluster_ids"] == ["seed", "match1"]
    assert unchanged["status"] == "proposed"
    assert materializer.rematerialize_calls == []


def test_propose_defaults_to_same_event_group_type():
    service, _, _ = _service()

    group = service.propose("seed")

    assert group["group_type"] == "same_event"


def test_propose_stamps_a_custom_group_type():
    clusters = FakeClusterRepository(
        [
            {"cluster_id": "seed", "canonical_title": "Seed title", "category_id": "thoi-su"},
            {"cluster_id": "match1", "canonical_title": "Match title", "category_id": "thoi-su"},
        ]
    )
    groups = FakeGroupRepository()
    matcher = FakeMatcher([{"cluster_id": "match1", "score": 0.2, "reason_codes": ["KEYWORD_OVERLAP"]}])
    service = ClusterGroupingService(clusters, groups, matcher, FakeMaterializer(), group_type="topic_series")

    group = service.propose("seed")

    assert group["group_type"] == "topic_series"


def test_two_group_types_do_not_block_each_others_membership():
    # Same clusters/groups repositories, two service instances differing
    # only in group_type -- a cluster already a "same_event" member must
    # still be proposable into a "topic_series" group, and vice versa.
    clusters = FakeClusterRepository(
        [
            {"cluster_id": "seed", "canonical_title": "Seed title", "category_id": "thoi-su"},
            {"cluster_id": "match1", "canonical_title": "Match title", "category_id": "thoi-su"},
        ]
    )
    groups = FakeGroupRepository()
    matcher = FakeMatcher([{"cluster_id": "match1", "score": 0.5, "reason_codes": []}])
    materializer = FakeMaterializer()
    same_event = ClusterGroupingService(clusters, groups, matcher, materializer, group_type="same_event")
    topic_series = ClusterGroupingService(clusters, groups, matcher, materializer, group_type="topic_series")

    same_event_group = same_event.propose("seed")
    topic_group = topic_series.propose("seed")

    assert same_event_group["group_type"] == "same_event"
    assert topic_group["group_type"] == "topic_series"
    with pytest.raises(ClusterGroupAlreadyExists):
        same_event.propose("seed")
    with pytest.raises(ClusterGroupAlreadyExists):
        topic_series.propose("seed")
