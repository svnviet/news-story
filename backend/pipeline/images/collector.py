"""Per-event (cluster) image catalog for later video generation.

Images already live inside each member article's own snapshot
(`source_snapshots.extracted_blocks`, type "image") - crawled once, per
docs/pipeline.md's boundary rules (media generation must not read
content_html directly; only approved, rights-cleared assets). This module
just aggregates those blocks at the cluster ("event") level, deduplicated
across member articles, and tags each with the metadata a later curation
step or the media-generation asset_collector needs:

- source_id / source_item_id: where the image actually came from (traceable
  back to the originating article for attribution).
- description: the article's own caption, falling back to its title.
- rights_status: defaults to "unknown" - nothing here is usable by
  media_generation.asset_collector (which requires an explicit
  owned/licensed/public_domain/creative_commons rights value) until a human
  clears it. This module only catalogs candidates, it never grants rights.
- usage_status: a simple curation workflow (candidate/selected/rejected),
  independent of rights_status.
"""

import hashlib
from datetime import datetime, timezone


class ClusterImageCollector:
    def __init__(self, db, images_repository):
        self.db = db
        self.images = images_repository

    def collect_for_cluster(self, cluster_id, members):
        """members: item dicts from MembershipRepository.list_for_cluster(cluster_id, include_items=True)."""
        now = datetime.now(timezone.utc)
        collected_hashes = []
        for item in members:
            snapshot = self.db.source_snapshots.find_one(
                {"source_item_id": item.get("source_item_key")}, {"extracted_blocks": 1}
            )
            if not snapshot:
                continue
            for position, block in enumerate(snapshot.get("extracted_blocks") or []):
                if block.get("type") != "image" or not block.get("src"):
                    continue
                content_hash = hashlib.sha256(block["src"].encode("utf-8")).hexdigest()
                document = {
                    "cluster_id": cluster_id,
                    "content_hash": content_hash,
                    "source_item_id": item["_id"],
                    "source_id": item.get("source_id"),
                    "image_url": block["src"],
                    "description": block.get("caption") or item.get("title_raw", ""),
                    "position": position,
                    "rights_status": "unknown",
                    "usage_status": "candidate",
                    "updated_at": now,
                }
                self.images.upsert(document, now)
                collected_hashes.append(content_hash)
        return collected_hashes

    def list_for_cluster(self, cluster_id):
        """Group-aware: a materialized group's own cluster_id never has
        images directly filed under it (see
        ClusterImageRepository.resolve_image_cluster_ids's own
        docstring), so this falls back to the union of its member
        clusters' catalogs instead of returning empty."""
        cluster = self.db.story_clusters.find_one(
            {"cluster_id": cluster_id}, {"is_group": 1, "member_cluster_ids": 1}
        )
        cluster_ids = self.images.resolve_image_cluster_ids(cluster, cluster_id)
        return self.images.list_for_cluster_many(cluster_ids)
