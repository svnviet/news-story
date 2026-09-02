import mongomock
from pipeline.images import ClusterImageCollector
from repositories import ClusterImageRepository


def _member(item_id, source_item_key, source_id, title_raw):
    return {
        "_id": item_id,
        "source_item_key": source_item_key,
        "source_id": source_id,
        "title_raw": title_raw,
    }


def test_collect_for_cluster_extracts_images_and_dedupes_across_members():
    db = mongomock.MongoClient().db
    db.source_snapshots.insert_many(
        [
            {
                "source_item_id": "key-1",
                "extracted_blocks": [
                    {"type": "text", "content": "..."},
                    {
                        "type": "image",
                        "src": "https://cdn.test/a.jpg",
                        "caption": "Ảnh A",
                    },
                    {
                        "type": "image",
                        "src": "https://cdn.test/shared.jpg",
                        "caption": "Ảnh chung",
                    },
                ],
            },
            {
                "source_item_id": "key-2",
                "extracted_blocks": [
                    {
                        "type": "image",
                        "src": "https://cdn.test/shared.jpg",
                        "caption": "Ảnh chung (nguồn khác)",
                    },
                    {"type": "image", "src": None},  # malformed block, no src
                ],
            },
        ]
    )
    repository = ClusterImageRepository(db)
    repository.ensure_indexes()
    collector = ClusterImageCollector(db, repository)

    members = [
        _member("item-1", "key-1", "vnexpress", "Bài viết 1"),
        _member("item-2", "key-2", "dantri", "Bài viết 2"),
    ]
    hashes = collector.collect_for_cluster("cluster-1", members)

    images = collector.list_for_cluster("cluster-1")
    assert len(hashes) == 3
    # The shared image URL only produces one catalog entry (first writer wins),
    # even though it appeared in two different members' snapshots.
    assert len(images) == 2
    urls = {image["image_url"] for image in images}
    assert urls == {"https://cdn.test/a.jpg", "https://cdn.test/shared.jpg"}
    for image in images:
        assert image["cluster_id"] == "cluster-1"
        assert image["rights_status"] == "unknown"
        assert image["usage_status"] == "candidate"
        assert image["source_id"] in {"vnexpress", "dantri"}


def test_collect_for_cluster_skips_members_with_no_snapshot():
    db = mongomock.MongoClient().db
    repository = ClusterImageRepository(db)
    collector = ClusterImageCollector(db, repository)

    members = [_member("item-1", "missing-key", "vnexpress", "Bài viết")]
    hashes = collector.collect_for_cluster("cluster-2", members)

    assert hashes == []
    assert collector.list_for_cluster("cluster-2") == []


def test_collect_for_cluster_is_idempotent_on_rerun():
    db = mongomock.MongoClient().db
    db.source_snapshots.insert_one(
        {
            "source_item_id": "key-1",
            "extracted_blocks": [
                {"type": "image", "src": "https://cdn.test/a.jpg", "caption": "A"}
            ],
        }
    )
    repository = ClusterImageRepository(db)
    repository.ensure_indexes()
    collector = ClusterImageCollector(db, repository)
    members = [_member("item-1", "key-1", "vnexpress", "Bài viết")]

    collector.collect_for_cluster("cluster-3", members)
    collector.collect_for_cluster("cluster-3", members)

    assert len(collector.list_for_cluster("cluster-3")) == 1
