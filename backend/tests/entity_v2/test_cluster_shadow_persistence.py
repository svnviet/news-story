from datetime import datetime, timezone

import mongomock
from pipeline.clustering.cluster_service import ClusterService
from pipeline.entity.pipeline import EntityPipeline
from repositories import ClusterRepository, MembershipRepository, SourceItemRepository

from .helpers import evidence


def test_cluster_recompute_does_not_persist_retired_entity_fields():
    db = mongomock.MongoClient().db
    now = datetime.now(timezone.utc)
    title = "Ngân hàng Hà Nội thông báo tăng lãi suất huy động kỳ hạn dài"
    db.source_items.insert_one(
        {
            "_id": "item-1",
            "source_item_key": "item-1",
            "source_id": "source-a",
            "canonical_url": "https://example.test/item-1",
            "title_raw": title,
            "summary_raw": "",
            "category_id": "kinh-te",
            "published_at": now,
        }
    )
    db.story_clusters.insert_one(
        {
            "cluster_id": "cluster-1",
            "canonical_title": title,
            "representative_item_id": "item-1",
            "first_published_at": now,
            "last_activity_at": now,
            "entities": {
                "people": [],
                "organizations": ["legacy organization"],
                "locations": ["legacy location"],
            },
        }
    )
    db.cluster_memberships.insert_one(
        {
            "cluster_id": "cluster-1",
            "source_item_id": "item-1",
            "source_id": "source-a",
            "active": True,
            "assigned_at": now,
        }
    )
    mentions = EntityPipeline().extract(evidence(title))
    db.article_extractions.insert_one(
        {
            "source_item_id": "item-1",
            "processing": {"extractor_version": 8},
            "created_at": now,
            "entity_mentions_v2": [mention.model_dump() for mention in mentions]
            + [{"invalid": True}],
        }
    )
    service = ClusterService(
        SourceItemRepository(db), ClusterRepository(db), MembershipRepository(db)
    )

    updated = service.recalculate_cluster_metadata("cluster-1")

    assert "entities" in updated
    assert "entities_v2" not in updated
    assert "entity_shadow" not in updated


def test_new_cluster_has_no_retired_entity_fields_without_projection():
    db = mongomock.MongoClient().db
    now = datetime.now(timezone.utc)
    db.source_items.insert_one(
        {
            "_id": "item-1",
            "source_item_key": "item-1",
            "source_id": "source-a",
            "canonical_url": "https://example.test/item-1",
            "title_raw": "Hà Nội công bố dự án giao thông mới",
            "summary_raw": "",
            "category_id": "thoi-su",
            "published_at": now,
        }
    )
    db.story_clusters.insert_one(
        {
            "cluster_id": "cluster-1",
            "canonical_title": "Hà Nội công bố dự án giao thông mới",
            "representative_item_id": "item-1",
            "first_published_at": now,
            "last_activity_at": now,
        }
    )
    db.cluster_memberships.insert_one(
        {
            "cluster_id": "cluster-1",
            "source_item_id": "item-1",
            "source_id": "source-a",
            "active": True,
            "assigned_at": now,
        }
    )
    service = ClusterService(
        SourceItemRepository(db), ClusterRepository(db), MembershipRepository(db)
    )

    updated = service.recalculate_cluster_metadata("cluster-1")

    assert "entities_v2" not in updated
    assert "entity_shadow" not in updated
