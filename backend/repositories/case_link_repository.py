from datetime import datetime, timezone

# Statuses a person set by hand; an automatic rebuild never changes them.
MANUAL_STATUSES = ("confirmed", "rejected")
VALID_STATUSES = ("auto", "stale") + MANUAL_STATUSES


class CaseLinkRepository:
    """Mapping table: which clusters AND which articles (source items)
    belong to a legal case. One row per (case_id, kind, ref_id):

    kind="cluster": ref_id is a cluster_id, with the finder's score,
      overlap, shared_tokens, relation, confidence (strong|weak), reason.
    kind="article": ref_id is a source_item_id; cluster_id is the member
      cluster that holds it (derived from cluster_memberships).

    Automatic fields are refreshed on every rebuild; `status` is not. A link
    that fell out of the finder's window is marked `stale`, never deleted,
    and a `confirmed` / `rejected` decision survives every rebuild."""

    def __init__(self, db):
        self.collection = db.case_links

    def sync(self, case_id, found, now=None):
        """Upsert `found` (dicts with kind, ref_id and automatic fields),
        revive stale rows that were seen again, and mark `auto` rows not
        seen in this pass as `stale`."""
        now = now or datetime.now(timezone.utc)
        for link in found:
            key = {"case_id": case_id, "kind": link["kind"], "ref_id": link["ref_id"]}
            fields = {k: v for k, v in link.items() if k not in ("kind", "ref_id", "status")}
            self.collection.update_one(
                key,
                {
                    "$set": {**fields, "last_seen_at": now},
                    "$setOnInsert": {"status": "auto", "found_at": now},
                },
                upsert=True,
            )
            self.collection.update_one(
                {**key, "status": "stale"}, {"$set": {"status": "auto"}}
            )
        self.collection.update_many(
            {"case_id": case_id, "status": "auto", "last_seen_at": {"$lt": now}},
            {"$set": {"status": "stale"}},
        )

    def list_for_case(self, case_id, kind=None, statuses=None):
        query = {"case_id": case_id}
        if kind:
            query["kind"] = kind
        if statuses:
            query["status"] = {"$in": list(statuses)}
        return list(self.collection.find(query).sort("score", -1))

    def find_case_ids(self, kind, ref_id):
        """Cases a cluster / article is linked into: a strong automatic link
        or one a person confirmed (weak, stale and rejected ones do not
        count -- a weak link must never pull a cluster into another case)."""
        return [
            row["case_id"]
            for row in self.collection.find(
                {
                    "kind": kind,
                    "ref_id": ref_id,
                    "$or": [
                        {"status": "confirmed"},
                        {"status": "auto", "confidence": "strong"},
                    ],
                }
            )
        ]

    def set_status(self, case_id, kind, ref_id, status):
        if status not in VALID_STATUSES:
            raise ValueError(f"invalid link status {status!r}")
        result = self.collection.update_one(
            {"case_id": case_id, "kind": kind, "ref_id": ref_id},
            {"$set": {"status": status, "status_changed_at": datetime.now(timezone.utc)}},
        )
        return result.matched_count > 0

    def ensure_indexes(self):
        self.collection.create_index(
            [("case_id", 1), ("kind", 1), ("ref_id", 1)], unique=True
        )
        # Reverse lookup: which case(s) does this cluster / article sit in.
        self.collection.create_index([("kind", 1), ("ref_id", 1)])
        self.collection.create_index([("case_id", 1), ("status", 1)])
