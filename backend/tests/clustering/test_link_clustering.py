"""Clusters are formed by shared sentences and rare names, not by how alike two titles look."""

from datetime import datetime, timezone

import mongomock
from bson import ObjectId

from pipeline.clustering.cluster_service import ClusterService
from repositories import ClusterRepository, MembershipRepository, SourceItemRepository

FIRST = "Cơ quan điều tra cho biết đường dây mua bán hoá đơn bị phát hiện sau nhiều tuần theo dõi tại địa bàn tỉnh"
SECOND = "Doanh nghiệp đã xuất hơn hai nghìn tờ hoá đơn khống cho nhiều đơn vị ở các địa phương lân cận trong năm"
UNRELATED = "Người dân đội mưa xếp hàng từ sáng sớm để chờ nhận quà trong phiên chợ cuối năm của phường"


def article(db, title, body, category, source):
    _id = ObjectId()
    db.source_items.insert_one({
        "_id": _id, "title_raw": title, "summary_raw": "", "content_text": body, "source_id": source,
        "category_id": category, "published_at": datetime(2026, 12, 20, 9, tzinfo=timezone.utc),
        "canonical_url": f"https://example.vn/{_id}", "source_item_key": str(_id)})
    return _id


def build():
    db = mongomock.MongoClient(tz_aware=True).db
    service = ClusterService(SourceItemRepository(db), ClusterRepository(db), MembershipRepository(db))
    return db, service


def test_copied_sentences_join_whatever_the_title_and_category():
    db, service = build()
    one = service.process_source_item(article(db, "Phá đường dây hoá đơn khống", f"{FIRST}. {SECOND}.", "phap-luat", "a"))
    two = service.process_source_item(article(db, "Chủ xưởng gỗ vướng vòng lao lý", f"{SECOND}. {FIRST}.", "kinh-doanh", "b"))
    assert two["cluster_id"] == one["cluster_id"]
    assert "SHARED_SENTENCES" in two["mapping_evidence"]["reason_codes"]
    assert service.clusters.get(one["cluster_id"])["candidate_keys"]


def test_a_like_title_alone_does_not_join():
    db, service = build()
    one = service.process_source_item(article(db, "Phiên chợ cuối năm đông khách", f"{FIRST}.", "xa-hoi", "a"))
    two = service.process_source_item(article(db, "Phiên chợ cuối năm đông khách mua", f"{UNRELATED}.", "xa-hoi", "b"))
    assert two["cluster_id"] != one["cluster_id"]
