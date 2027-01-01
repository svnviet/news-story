"""Two clusters of one story, born apart, are merged by the merge pass; it can be undone."""

from datetime import datetime, timezone

import mongomock
from bson import ObjectId

from pipeline.clustering.cluster_service import ClusterService
from pipeline.clustering.merge_pass import ClusterMergeService
from repositories import ClusterRepository, MembershipRepository, SourceItemRepository

FIRST = "Cơ quan điều tra cho biết đường dây mua bán hoá đơn bị phát hiện sau nhiều tuần theo dõi tại địa bàn tỉnh"
SECOND = "Doanh nghiệp đã xuất hơn hai nghìn tờ hoá đơn khống cho nhiều đơn vị ở các địa phương lân cận trong năm"
THIRD = "Người dân đội mưa xếp hàng từ sáng sớm để chờ nhận quà trong phiên chợ cuối năm của phường trung tâm"
FOURTH = "Ban tổ chức dự kiến phiên chợ kéo dài ba ngày với hơn một trăm gian hàng của các hộ kinh doanh địa phương"
SINCE = datetime(2026, 12, 1, tzinfo=timezone.utc)


def story(db, service, title, body, source, day=20):
    """One article in a cluster of its own, as if born before the other one existed."""
    _id = ObjectId()
    db.source_items.insert_one({
        "_id": _id, "title_raw": title, "summary_raw": "", "content_text": body, "source_id": source,
        "category_id": "phap-luat", "published_at": datetime(2026, 12, day, 9, tzinfo=timezone.utc),
        "canonical_url": f"https://example.vn/{_id}", "source_item_key": str(_id)})
    cluster_id = service.create_cluster(service.enrich(db.source_items.find_one({"_id": _id})))["cluster_id"]
    service.recalculate_cluster_metadata(cluster_id)
    return cluster_id


def build():
    db = mongomock.MongoClient(tz_aware=True).db
    service = ClusterService(SourceItemRepository(db), ClusterRepository(db), MembershipRepository(db))
    return db, service, ClusterMergeService(db, service)


def plan_of(merger):
    clusters = merger.load(SINCE)
    return clusters, merger.plan(clusters)


def test_copied_sentences_merge_two_clusters_and_undo_puts_them_back():
    db, service, merger = build()
    one = story(db, service, "Phá đường dây hoá đơn khống", f"{FIRST}. {SECOND}.", "a")
    two = story(db, service, "Chủ xưởng gỗ vướng vòng lao lý", f"{SECOND}. {FIRST}.", "b")
    story(db, service, "Phiên chợ cuối năm", f"{THIRD}. {FOURTH}.", "c")
    clusters, plans = plan_of(merger)
    assert [{p["target"], *p["sources"]} for p in plans] == [{one, two}]

    run_id = merger.apply(plans, clusters)
    target, source = plans[0]["target"], plans[0]["sources"][0]
    assert len(service.memberships.list_for_cluster(target)) == 2
    assert service.clusters.get(source)["merged_into"] == target

    assert merger.undo(run_id) == 1
    assert len(service.memberships.list_for_cluster(source)) == 1
    assert len(service.memberships.list_for_cluster(target)) == 1
    assert "merged_into" not in service.clusters.get(source)
    assert service.clusters.get(source)["status"] == "developing"
    assert merger.undo(run_id) == 0


def test_a_published_cluster_receives_and_two_published_stay_apart():
    db, service, merger = build()
    one = story(db, service, "Phá đường dây hoá đơn khống", f"{FIRST}. {SECOND}.", "a")
    two = story(db, service, "Chủ xưởng gỗ vướng vòng lao lý", f"{SECOND}. {FIRST}.", "b")
    db.cluster_publications.insert_one({"cluster_id": two, "status": "published"})
    _, plans = plan_of(merger)
    assert plans[0]["target"] == two and plans[0]["sources"] == [one]
    db.cluster_video_jobs.insert_one({"cluster_id": one})
    assert plan_of(merger)[1] == []


def test_articles_far_apart_in_time_do_not_link_two_clusters():
    db, service, merger = build()
    story(db, service, "Phá đường dây hoá đơn khống", f"{FIRST}. {SECOND}.", "a", day=2)
    story(db, service, "Chủ xưởng gỗ vướng vòng lao lý", f"{SECOND}. {FIRST}.", "b", day=20)
    assert plan_of(merger)[1] == []


def test_a_chain_does_not_pull_unlinked_clusters_together():
    db, service, merger = build()
    a = story(db, service, "Tin thứ nhất", f"{FIRST}. {SECOND}.", "a")
    b = story(db, service, "Tin thứ hai", f"{FIRST}. {SECOND}. {THIRD}. {FOURTH}.", "b")
    c = story(db, service, "Tin thứ ba", f"{THIRD}. {FOURTH}.", "c")
    story_d = story(db, service, "Tin thứ tư", f"{THIRD}. {FOURTH}.", "d")
    clusters, _ = plan_of(merger)
    merger.accept = lambda evidence: evidence["share"] >= 0.6 and not evidence["contradicted"]
    for group in [{p["target"], *p["sources"]} for p in merger.plan(clusters)]:
        assert not {a, c} <= group and not {a, story_d} <= group
    assert b
