"""Bulk read of clusters with their facts, for other services.

Ordered by the fact sheet's updated_at, so a consumer that stores
`next_after` and calls again receives only what was built or rebuilt since --
including facts extracted long after the cluster's last article.
"""

from datetime import datetime, timedelta, timezone

from bson import ObjectId
from bson.errors import InvalidId

DEFAULT_SINCE_DAYS = 7
MAX_LIMIT = 100
BATCH = 200
MAX_SCAN = 2000
FACT_FIELDS = (("confirmed_facts", "confirmed"), ("single_source_facts", "single_source"))


class ExportError(ValueError):
    pass


def _iso(value):
    if not isinstance(value, datetime):
        return value
    if value.tzinfo:
        value = value.astimezone(timezone.utc).replace(tzinfo=None)
    return value.isoformat() + "Z"


def _naive_utc(text):
    try:
        value = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ExportError(f"invalid time {text!r}, expected ISO 8601") from exc
    return value.astimezone(timezone.utc).replace(tzinfo=None) if value.tzinfo else value


class ExportService:
    def __init__(self, db):
        self.sheets = db.fact_sheets
        self.clusters = db.story_clusters
        self.filed = db.cluster_category_map

    def ensure_indexes(self):
        self.sheets.create_index([("updated_at", 1), ("_id", 1)])

    def clusters_with_facts(
        self, *, category_id=None, cluster_category_id=None, entity=None,
        fact_status=None, q=None, updated_since=None, after=None, min_facts=1, limit=50,
    ):
        if fact_status not in (None, "confirmed", "single_source"):
            raise ExportError("fact_status must be confirmed or single_source")
        limit = max(1, min(int(limit), MAX_LIMIT))
        since = (
            _naive_utc(updated_since)
            if updated_since
            else datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=DEFAULT_SINCE_DAYS)
        )
        position = None
        if after:
            try:
                stamp, oid = after.split("|")
                position = (_naive_utc(stamp), ObjectId(oid))
            except (ValueError, InvalidId) as exc:
                raise ExportError(f"invalid cursor {after!r}") from exc
        scope = {}
        if cluster_category_id:
            scope["cluster_id"] = {
                "$in": self.filed.distinct("cluster_id", {"category_id": cluster_category_id})
            }

        items, scanned, has_more = [], 0, True
        while has_more and len(items) < limit and scanned < MAX_SCAN:
            window = (
                {"$or": [
                    {"updated_at": {"$gt": position[0]}},
                    {"updated_at": position[0], "_id": {"$gt": position[1]}},
                ]}
                if position
                else {"updated_at": {"$gte": since}}
            )
            batch = list(
                self.sheets.find({**scope, **window})
                .sort([("updated_at", 1), ("_id", 1)])
                .limit(BATCH)
            )
            has_more = len(batch) == BATCH
            if not batch:
                break
            ids = list({s["cluster_id"] for s in batch})
            query = {"cluster_id": {"$in": ids}}
            if category_id:
                query["category_id"] = category_id
            clusters = {c["cluster_id"]: c for c in self.clusters.find(query)}
            latest = {}
            for row in self.sheets.find({"cluster_id": {"$in": list(clusters)}}, {"cluster_id": 1, "revision": 1}):
                latest[row["cluster_id"]] = max(latest.get(row["cluster_id"], 0), row.get("revision", 0))
            for index, sheet in enumerate(batch):
                position = (sheet["updated_at"], sheet["_id"])
                scanned += 1
                cluster = clusters.get(sheet["cluster_id"])
                # a superseded revision: the newer one comes later in this order
                if not cluster or sheet.get("revision", 0) < latest.get(sheet["cluster_id"], 0):
                    continue
                item = self._item(cluster, sheet, entity, fact_status, q)
                if item and len(item["facts"]) >= max(1, int(min_facts)):
                    items.append(item)
                    if len(items) >= limit:
                        has_more = has_more or index < len(batch) - 1
                        break
        return {
            "items": items,
            "count": len(items),
            "next_after": f"{position[0].isoformat()}|{position[1]}" if position else after,
            "has_more": has_more,
        }

    @staticmethod
    def _item(cluster, sheet, entity, fact_status, q):
        entities = cluster.get("entities") or {}
        if entity:
            wanted = entity.casefold()
            names = [n for group in entities.values() for n in group or []]
            if not any(str(n).casefold() == wanted for n in names):
                return None
        if q and q.casefold() not in (cluster.get("canonical_title") or "").casefold():
            return None
        facts = [
            {
                "fact_id": f.get("fact_id"),
                "fact_key": f.get("fact_key"),
                "text": f.get("sentence") or f.get("value") or "",
                "status": status,
                "event_time": _iso(f.get("event_time")),
                "priority": (f.get("priority") or {}).get("level"),
                "independent_source_count": f.get("independent_source_count"),
                "entities": f.get("entities") or [],
            }
            for field, status in FACT_FIELDS
            if fact_status in (None, status)
            for f in sheet.get(field) or []
        ]
        return {
            "cluster_id": cluster["cluster_id"],
            "title": cluster.get("canonical_title"),
            "category_id": cluster.get("category_id"),
            "status": cluster.get("status"),
            "keywords": cluster.get("keywords") or [],
            "entities": entities,
            "article_count": cluster.get("article_count", 0),
            "source_count": cluster.get("source_count", 0),
            "first_published_at": _iso(cluster.get("first_published_at")),
            "last_activity_at": _iso(cluster.get("last_activity_at")),
            "fact_sheet_revision": sheet.get("revision"),
            "updated_at": _iso(sheet.get("updated_at")),
            "facts": facts,
            "timeline": [
                {k: _iso(t.get(k)) for k in ("date", "event_time", "description", "fact_id")}
                for t in sheet.get("timeline") or []
            ],
            "conflicting_facts": sheet.get("conflicting_facts") or [],
            "unknowns": sheet.get("unknowns") or [],
        }
