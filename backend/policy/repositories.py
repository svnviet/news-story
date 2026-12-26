"""Collections used by the policy context.

Owned (read/write): policy_briefs, cluster_policy_links, policy_state.
Read only: gov_items, gov_item_snapshots (crawler), source_items,
source_snapshots, cluster_memberships (news pipeline).
"""

from datetime import datetime, timedelta, timezone


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class GovItemRepository:
    """Read-only view of the crawler's government documents."""

    def __init__(self, db):
        self.items = db.gov_items
        self.snapshots = db.gov_item_snapshots

    def recent_documents(self, days: int, limit: int) -> list[dict]:
        since = utcnow() - timedelta(days=days)
        query = {"item_type": "document", "first_seen_at": {"$gte": since}}
        return list(self.items.find(query).sort("first_seen_at", -1).limit(limit))

    def get_many(self, item_ids: list) -> list[dict]:
        return list(self.items.find({"_id": {"$in": item_ids}}))

    def full_text(self, item_id) -> str:
        snapshot = self.snapshots.find_one({"item_id": item_id}, {"extracted_text": 1})
        return (snapshot or {}).get("extracted_text") or ""


class PolicyBriefRepository:
    """One brief per document number: its sourced facts and handoff status.

    Status: awaiting_text -> facts_ready; skipped (not citizen-facing).
    `facts_ready` is the only signal downstream consumers should rely on.
    """

    def __init__(self, db):
        self.collection = db.policy_briefs

    def ensure_indexes(self):
        self.collection.create_index("document_number", unique=True)
        self.collection.create_index([("status", 1), ("created_at", -1)])

    def get(self, document_number: str) -> dict | None:
        return self.collection.find_one({"document_number": document_number})

    def upsert(self, document_number: str, fields: dict) -> None:
        now = utcnow()
        self.collection.update_one(
            {"document_number": document_number},
            {"$set": {**fields, "updated_at": now}, "$setOnInsert": {"created_at": now}},
            upsert=True,
        )

    def final_numbers(self, document_numbers: list[str]) -> set[str]:
        """Numbers already settled (anything except awaiting_text)."""
        cursor = self.collection.find(
            {"document_number": {"$in": document_numbers}, "status": {"$ne": "awaiting_text"}},
            {"document_number": 1},
        )
        return {row["document_number"] for row in cursor}

    def awaiting_text(self, limit: int) -> list[dict]:
        return list(self.collection.find({"status": "awaiting_text"}).limit(limit))

    def tracked_numbers(self) -> list[str]:
        """Numbers worth linking news to (skipped documents are ignored)."""
        cursor = self.collection.find({"status": {"$ne": "skipped"}}, {"document_number": 1})
        return [row["document_number"] for row in cursor]

    def tracked_docs(self) -> dict[str, dict]:
        """document number -> issue date and title, for the documents worth linking news to."""
        cursor = self.collection.find({"status": {"$ne": "skipped"}}, {"document_number": 1, "issue_date": 1, "title": 1})
        return {row["document_number"]: {"issue_date": row.get("issue_date"), "title": row.get("title")} for row in cursor}

    def needing_backfill(self) -> list[dict]:
        """Tracked documents whose earlier news was never searched: the
        incremental link scan only moves forward, so an article that appeared
        before the document was crawled would otherwise stay unlinked."""
        query = {"status": {"$ne": "skipped"}, "link_backfilled_at": {"$exists": False}}
        return list(self.collection.find(query, {"document_number": 1, "issue_date": 1, "created_at": 1}))

    def mark_backfilled(self, document_number: str) -> None:
        self.collection.update_one({"document_number": document_number}, {"$set": {"link_backfilled_at": utcnow()}})

    def tracked(self, statuses: tuple[str, ...]) -> list[dict]:
        return list(self.collection.find({"status": {"$in": list(statuses)}}))

    def set_group(self, document_number: str, group_id: str) -> None:
        self.collection.update_one({"document_number": document_number}, {"$set": {"group_id": group_id}})

    def set_group_basis(self, document_number: str, basis: str) -> None:
        self.collection.update_one({"document_number": document_number}, {"$set": {"group_basis": basis}})

    def set_group_blocker(self, document_number: str, reason: str | None) -> None:
        self.collection.update_one({"document_number": document_number}, {"$set": {"group_blocker": reason}})

    def set_link_stats(self, document_number: str, stats: dict) -> None:
        self.collection.update_one({"document_number": document_number}, {"$set": {"link_stats": stats}})


class PolicyLinkRepository:
    """cluster <-> document links, one row per (article, document)."""

    def __init__(self, db):
        self.collection = db.cluster_policy_links

    def ensure_indexes(self):
        self.collection.create_index([("source_item_id", 1), ("document_number", 1)], unique=True)
        self.collection.create_index([("document_number", 1), ("published_at", -1)])
        self.collection.create_index("cluster_id")

    def upsert(self, link: dict) -> None:
        key = {"source_item_id": link["source_item_id"], "document_number": link["document_number"]}
        self.collection.update_one(key, {"$setOnInsert": {**link, "created_at": utcnow()}}, upsert=True)

    def unresolved(self, limit: int) -> list[dict]:
        return list(self.collection.find({"cluster_id": None}).limit(limit))

    def set_cluster(self, link_id, cluster_id: str) -> None:
        self.collection.update_one({"_id": link_id}, {"$set": {"cluster_id": cluster_id}})

    def stats(self, document_number: str) -> dict:
        rows = list(self.collection.find({"document_number": document_number}, {"cluster_id": 1, "source_id": 1}))
        return {
            "articles": len(rows),
            "clusters": len({r["cluster_id"] for r in rows if r.get("cluster_id")}),
            "sources": len({r["source_id"] for r in rows}),
        }

    def cluster_ids(self, document_number: str, min_confidence: float) -> list[str]:
        rows = self.collection.find(
            {"document_number": document_number, "cluster_id": {"$ne": None}, "confidence": {"$gte": min_confidence}},
            {"cluster_id": 1},
        )
        return sorted({row["cluster_id"] for row in rows})

    def focused_cluster_ids(self, document_number: str, document_title: str, min_confidence: float, min_coverage: float) -> list[str]:
        """Clusters with at least one article that is about the document
        itself: the text around its citation restates the document's title
        (see references.title_coverage). Passing mentions are left out."""
        from policy.references import title_coverage

        rows = self.collection.find(
            {"document_number": document_number, "cluster_id": {"$ne": None}, "confidence": {"$gte": min_confidence}},
            {"cluster_id": 1, "evidence": 1},
        )
        return sorted(
            {row["cluster_id"] for row in rows if title_coverage(document_title, row.get("evidence") or "") >= min_coverage}
        )

    def documents_by_cluster(self, min_confidence: float) -> dict[str, list[str]]:
        """cluster_id -> cited document numbers (exact citations only)."""
        mapping: dict[str, set[str]] = {}
        rows = self.collection.find(
            {"cluster_id": {"$ne": None}, "confidence": {"$gte": min_confidence}}, {"cluster_id": 1, "document_number": 1}
        )
        for row in rows:
            mapping.setdefault(row["cluster_id"], set()).add(row["document_number"])
        return {cid: sorted(numbers) for cid, numbers in mapping.items()}

    def all_cluster_rows(self) -> list[dict]:
        """Every link that already has a cluster (input of the mapping table)."""
        return list(self.collection.find({"cluster_id": {"$ne": None}}))

    def for_document(self, document_number: str, limit: int = 50) -> list[dict]:
        cursor = self.collection.find({"document_number": document_number}).sort("published_at", -1)
        return list(cursor.limit(limit))


class PolicyMappingRepository:
    """policy_cluster_mapping: one row per (document, cluster) joining the
    government document, the news cluster and the cluster's categories.
    A derived table -- rebuilt from links + briefs + category map each
    cycle, so it never needs hand repair."""

    def __init__(self, db):
        self.collection = db.policy_cluster_mapping

    def ensure_indexes(self):
        self.collection.create_index([("document_number", 1), ("cluster_id", 1)], unique=True)
        self.collection.create_index("cluster_id")
        self.collection.create_index("gov_item_id")
        self.collection.create_index([("cluster_category_ids", 1), ("last_article_at", -1)])

    def upsert(self, row: dict) -> None:
        key = {"document_number": row["document_number"], "cluster_id": row["cluster_id"]}
        self.collection.update_one(key, {"$set": row, "$setOnInsert": {"created_at": utcnow()}}, upsert=True)

    def delete_stale(self, live_keys: set[tuple[str, str]]) -> int:
        stale = [
            row["_id"]
            for row in self.collection.find({}, {"document_number": 1, "cluster_id": 1})
            if (row["document_number"], row["cluster_id"]) not in live_keys
        ]
        if stale:
            self.collection.delete_many({"_id": {"$in": stale}})
        return len(stale)


class PolicyStateRepository:
    """Checkpoints so each run only scans articles it has not seen."""

    def __init__(self, db):
        self.collection = db.policy_state

    def get(self, name: str) -> datetime | None:
        row = self.collection.find_one({"_id": name})
        return row["value"] if row else None

    def set(self, name: str, value: datetime) -> None:
        self.collection.update_one({"_id": name}, {"$set": {"value": value}}, upsert=True)


class NewsArticleRepository:
    """Read-only access to articles and their clusters."""

    BATCH = 500

    def __init__(self, db):
        self.items = db.source_items
        self.snapshots = db.source_snapshots
        self.memberships = db.cluster_memberships

    def items_since(self, since: datetime, limit: int) -> list[dict]:
        cursor = self.items.find({"first_seen_at": {"$gt": since}}, self.PROJECTION).sort("first_seen_at", 1)
        return list(cursor.limit(limit))

    def iter_published_since(self, since: datetime, batch: int):
        """Articles published on/after `since` (whenever they were collected), in pages."""
        query = {"published_at": {"$gte": since}}
        while True:
            page = list(self.items.find(query, self.PROJECTION).sort([("published_at", 1), ("_id", 1)]).limit(batch))
            if not page:
                return
            yield page
            last = page[-1]
            query = {"$or": [
                {"published_at": {"$gt": last["published_at"]}},
                {"published_at": last["published_at"], "_id": {"$gt": last["_id"]}},
            ]}

    PROJECTION = {
        "source_item_key": 1, "source_id": 1, "published_at": 1, "title_raw": 1,
        "summary_raw": 1, "canonical_url": 1, "first_seen_at": 1,
    }

    def texts(self, item_keys: list[str]) -> dict[str, str]:
        """source_item_key -> title + body, fetched in batches."""
        texts: dict[str, str] = {}
        for start in range(0, len(item_keys), self.BATCH):
            chunk = item_keys[start : start + self.BATCH]
            for row in self.snapshots.find({"source_item_id": {"$in": chunk}}, {"source_item_id": 1, "title": 1, "text_content": 1}):
                texts[row["source_item_id"]] = f"{row.get('title') or ''}\n{row.get('text_content') or ''}"
        return texts

    def clusters_for(self, item_ids: list) -> dict[str, str]:
        """str(source item _id) -> active cluster_id."""
        mapping: dict[str, str] = {}
        for start in range(0, len(item_ids), 5000):
            chunk = item_ids[start : start + 5000]
            rows = self.memberships.find({"source_item_id": {"$in": chunk}, "active": True}, {"source_item_id": 1, "cluster_id": 1})
            for row in rows:
                mapping[str(row["source_item_id"])] = row["cluster_id"]
        return mapping


class ClusterReadRepository:
    """Read-only view of story_clusters for classification. Skips group
    clusters, folded members and closed/merged clusters, mirroring what the
    cluster list screen shows."""

    VISIBLE = {
        "is_group": {"$ne": True},
        "folded_into_group_id": {"$exists": False},
        "status": {"$nin": ["closed", "merged"]},
    }
    PROJECTION = {"cluster_id": 1, "canonical_title": 1, "keywords": 1, "last_activity_at": 1, "category_id": 1}

    def __init__(self, db):
        self.collection = db.story_clusters

    def active_since(self, since: datetime | None, limit: int) -> list[dict]:
        query = dict(self.VISIBLE)
        # First run looks back a window instead of the whole history.
        query["last_activity_at"] = {"$gt": since or utcnow() - timedelta(days=30)}
        return list(self.collection.find(query, self.PROJECTION).sort("last_activity_at", 1).limit(limit))

    def get_many(self, cluster_ids: list[str]) -> list[dict]:
        query = {**self.VISIBLE, "cluster_id": {"$in": cluster_ids}}
        return list(self.collection.find(query, self.PROJECTION))

    def get_any(self, cluster_ids: list[str]) -> list[dict]:
        """Like get_many but also folded members and group clusters: the
        mapping must keep a document's member clusters after they are
        merged into its group."""
        return list(self.collection.find({"cluster_id": {"$in": cluster_ids}}, self.PROJECTION))


def ensure_indexes(db) -> None:
    PolicyBriefRepository(db).ensure_indexes()
    PolicyLinkRepository(db).ensure_indexes()
    PolicyMappingRepository(db).ensure_indexes()
