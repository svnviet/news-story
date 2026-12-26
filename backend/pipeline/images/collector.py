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
- fetch_status / checked_at / content_type / bytes: result of the download
  check (ImageProbe). An image that cannot be downloaded and shown is NOT
  attached to the cluster; one that was attached and has since gone is
  detached on the next collect. An undecidable probe (timeout, 5xx) never
  detaches an existing image and does not attach a new one yet.
"""

import hashlib
import logging
from datetime import datetime, timedelta, timezone

from .image_probe import BROKEN, OK

logger = logging.getLogger(__name__)

# An image verified this recently is not downloaded again on a re-collect.
RECHECK_AFTER = timedelta(days=7)


class ClusterImageCollector:
    def __init__(self, db, images_repository, probe=None):
        self.db = db
        self.images = images_repository
        self.probe = probe  # None = attach without checking the download

    def collect_for_cluster(self, cluster_id, members):
        """members: item dicts from MembershipRepository.list_for_cluster(cluster_id, include_items=True)."""
        now = datetime.now(timezone.utc)
        documents = []
        for item in members:
            snapshot = self.db.source_snapshots.find_one(
                {"source_item_id": item.get("source_item_key")}, {"extracted_blocks": 1}
            )
            if not snapshot:
                continue
            for position, block in enumerate(snapshot.get("extracted_blocks") or []):
                if block.get("type") != "image" or not block.get("src"):
                    continue
                documents.append(
                    {
                        "cluster_id": cluster_id,
                        "content_hash": hashlib.sha256(
                            block["src"].encode("utf-8")
                        ).hexdigest(),
                        "source_item_id": item["_id"],
                        "source_id": item.get("source_id"),
                        "image_url": block["src"],
                        "description": block.get("caption") or item.get("title_raw", ""),
                        "position": position,
                        "rights_status": "unknown",
                        "usage_status": "candidate",
                        "updated_at": now,
                    }
                )
        checks = self._check(cluster_id, documents, now)
        collected_hashes, detached, skipped = [], 0, 0
        for document in documents:
            verdict = checks.get(document["content_hash"])
            if verdict is None:  # not checking at all
                self.images.upsert(document, now)
                collected_hashes.append(document["content_hash"])
            elif verdict["fetch_status"] == OK:
                self.images.upsert({**document, **verdict}, now)
                collected_hashes.append(document["content_hash"])
            elif verdict["fetch_status"] == BROKEN:
                detached += self.images.delete_by_hash(
                    cluster_id, document["content_hash"]
                )
            else:  # undecided: keep what is attached, attach nothing new
                skipped += 1
        if detached or skipped:
            logger.info(
                "cluster %s images: %d attached, %d detached (not viewable), %d undecided",
                cluster_id,
                len(collected_hashes),
                detached,
                skipped,
            )
        return collected_hashes

    def _check(self, cluster_id, documents, now):
        """content_hash -> verdict fields, or {} when checking is off. Images
        verified OK within RECHECK_AFTER keep that verdict without a new
        download."""
        if self.probe is None or not documents:
            return {}
        recent = {}
        for row in self.images.collection.find(
            {
                "cluster_id": cluster_id,
                "content_hash": {"$in": [d["content_hash"] for d in documents]},
                "fetch_status": OK,
            },
            {"content_hash": 1, "checked_at": 1, "content_type": 1, "bytes": 1},
        ):
            checked = row.get("checked_at")
            if checked is not None and checked.tzinfo is None:
                checked = checked.replace(tzinfo=timezone.utc)
            if checked is not None and now - checked < RECHECK_AFTER:
                recent[row["content_hash"]] = {
                    "fetch_status": OK,
                    "checked_at": checked,
                    "content_type": row.get("content_type"),
                    "bytes": row.get("bytes"),
                }
        todo = {
            d["content_hash"]: d["image_url"]
            for d in documents
            if d["content_hash"] not in recent
        }
        results = self.probe.check_many(todo.values())  # keyed by url
        verdicts = dict(recent)
        for content_hash, url in todo.items():
            result = results[url]
            verdicts[content_hash] = {
                "fetch_status": result.status,
                "fetch_reason": result.reason,
                "checked_at": now,
                "content_type": result.content_type,
                "bytes": result.size,
            }
        return verdicts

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
