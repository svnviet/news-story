"""Who actually reads the site: real people vs bots, and what Google crawls.

Read-only aggregation over the two raw collections news-collection writes:
`traffic_hits` -- every request that reached the origin, bots included,
imported from nginx's access log (web/traffic_logs.py in that repo) -- and
`traffic_events` -- beacons from the page's own JavaScript, which only real
browsers send. This service never writes; it classifies on read.

A visitor (a random id kept in the browser's localStorage) over the window is:
  bot        any beacon came from a bot user-agent, or the browser reported
             `navigator.webdriver` (headless/automation)
  human      a browser that scrolled, tapped/typed, or stayed on a page for
             a few seconds
  unengaged  ran our JavaScript but showed none of that (a bounce, or a
             light bot) -- reported separately, never counted as human
Search-engine crawlers are told apart in `traffic_hits`: web/traffic.py
verifies Googlebot/Bingbot by reverse DNS, so a fake Googlebot is its own
class instead of inflating Google's crawl numbers.
"""

import threading
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone

from repositories.traffic_stats_snapshot_repository import TrafficStatsSnapshotRepository

from .ttl_cache import TTLCache

VN_TZ = timezone(timedelta(hours=7))
MAX_DAYS = 90
ALL_TIME = 0  # snapshot(days=0): the whole recorded history
TODAY = 1  # live, never stored

# Minimum signs that a JavaScript-running browser is being used by a person.
HUMAN_MIN_ACTIVE_SECONDS = 3
HUMAN_MIN_SCROLL_PERCENT = 25

TOP_N = 15

# Hit rows for things that are not pages a reader opened (static files, load_more).
NOT_PAGES = ["asset", "xhr"]


def classify_visitor(row: dict) -> str:
    if row["bot"]:
        return "bot"
    if (
        row["interactions"] > 0
        or row["active_s"] >= HUMAN_MIN_ACTIVE_SECONDS
        or row["max_scroll"] >= HUMAN_MIN_SCROLL_PERCENT
    ):
        return "human"
    return "unengaged"


class TrafficStatsService:
    def __init__(self, db, snapshots=None):
        self.db = db
        self.snapshots = snapshots or TrafficStatsSnapshotRepository(db)
        self._cache = TTLCache(ttl_seconds=60)
        self._compute_lock = threading.Lock()

    def snapshot(self, days: int = 7) -> dict:
        """``days`` 0 means everything recorded so far (from the first day with
        data); otherwise the last ``days`` days, capped at MAX_DAYS."""
        days = ALL_TIME if int(days) <= 0 else min(int(days), MAX_DAYS)
        if days == TODAY:
            # "Today" is only meaningful live, so it is never stored.
            return self._cache.get_or_compute(f"snapshot:{days}", lambda: self._compute(days))
        return self._cache.get_or_compute(f"snapshot:{days}", lambda: self._daily(days))

    def _daily(self, days: int) -> dict:
        """The stored result for this window and VN day; computed (and stored)
        only the first time it is asked for that day. Figures therefore stand
        as of that moment, not minute by minute."""
        day = datetime.now(VN_TZ).date().isoformat()
        stored = self.snapshots.get(days, day)
        if stored is not None:
            return stored
        with self._compute_lock:  # concurrent first requests compute once
            stored = self.snapshots.get(days, day)
            if stored is not None:
                return stored
            result = self._compute(days)
            result["snapshot_day"] = day
            self.snapshots.save(days, day, result)
            return result

    def _first_day(self) -> str | None:
        """Earliest day with any recorded traffic (events or hits)."""
        days = []
        for collection in (self.db.traffic_events, self.db.traffic_hits):
            row = next(iter(collection.find({}, {"day": 1}).sort("day", 1).limit(1)), None)
            if row and row.get("day"):
                days.append(row["day"])
        return min(days) if days else None

    # -- raw reads ---------------------------------------------------------

    def _visitor_days(self, since_day: str) -> list[dict]:
        """One row per (visitor, day) with that day's summed engagement."""
        pipeline = [
            {"$match": {"day": {"$gte": since_day}}},
            {"$sort": {"at": 1}},
            {
                "$group": {
                    "_id": {"v": "$visitor_id", "d": "$day"},
                    "pageviews": {"$sum": {"$cond": [{"$eq": ["$event", "pv"]}, 1, 0]}},
                    "active_s": {"$sum": "$active_s"},
                    "max_scroll": {"$max": "$max_scroll"},
                    "interactions": {"$sum": "$interactions"},
                    "bot": {
                        "$max": {
                            "$cond": [
                                {"$or": [{"$ne": ["$ua_kind", "browser"]}, {"$eq": ["$webdriver", True]}]},
                                1,
                                0,
                            ]
                        }
                    },
                    "ref_class": {"$first": "$ref_class"},
                    "country": {"$first": "$country"},
                }
            },
        ]
        return [
            {
                "visitor": row["_id"]["v"],
                "day": row["_id"]["d"],
                "pageviews": row["pageviews"],
                "active_s": row["active_s"] or 0,
                "max_scroll": row["max_scroll"] or 0,
                "interactions": row["interactions"] or 0,
                "bot": bool(row["bot"]),
                "ref_class": row.get("ref_class") or "direct",
                "country": row.get("country") or "",
            }
            for row in self.db.traffic_events.aggregate(pipeline)
        ]

    def _visitor_paths(self, since_day: str) -> list[tuple[str, str, int]]:
        pipeline = [
            {"$match": {"day": {"$gte": since_day}, "event": "pv"}},
            {"$group": {"_id": {"v": "$visitor_id", "p": "$path"}, "n": {"$sum": 1}}},
        ]
        return [(r["_id"]["v"], r["_id"]["p"], r["n"]) for r in self.db.traffic_events.aggregate(pipeline)]

    def _hits_by_day_class(self, since_day: str) -> list[dict]:
        pipeline = [
            {"$match": {"day": {"$gte": since_day}, "kind": {"$nin": NOT_PAGES}}},
            {"$group": {"_id": {"d": "$day", "c": "$ua_class"}, "n": {"$sum": 1}}},
        ]
        return [{"day": r["_id"]["d"], "class": r["_id"]["c"], "n": r["n"]} for r in self.db.traffic_hits.aggregate(pipeline)]

    def _googlebot_paths(self, since_day: str) -> list[dict]:
        pipeline = [
            {
                "$match": {
                    "day": {"$gte": since_day},
                    "ua_class": "search_bot_verified",
                    "bot_name": {"$regex": "google"},
                    "kind": "page",
                }
            },
            {"$group": {"_id": "$path", "n": {"$sum": 1}}},
            {"$sort": {"n": -1}},
            {"$limit": TOP_N},
        ]
        return [{"path": r["_id"], "count": r["n"]} for r in self.db.traffic_hits.aggregate(pipeline)]

    def _browser_asset_signal(self, since_day: str) -> dict:
        """Log-only human signal, no JavaScript needed: a real browser fetches
        a page's stylesheet/script/images, most crawlers fetch the page alone.
        Counted per (ip, user-agent) per day among browser-looking hits."""
        pipeline = [
            {"$match": {"day": {"$gte": since_day}, "ua_class": "browser", "kind": {"$in": ["page", "asset"]}}},
            {
                "$group": {
                    "_id": {"ip": "$ip_hash", "ua": "$ua"},
                    "pages": {"$sum": {"$cond": [{"$eq": ["$kind", "page"]}, 1, 0]}},
                    "assets": {"$sum": {"$cond": [{"$eq": ["$kind", "asset"]}, 1, 0]}},
                }
            },
            {"$match": {"pages": {"$gt": 0}}},
            {
                "$group": {
                    "_id": {"$gt": ["$assets", 0]},
                    "visitors": {"$sum": 1},
                    "pages": {"$sum": "$pages"},
                }
            },
        ]
        out = {"with_assets": {"visitors": 0, "pages": 0}, "page_only": {"visitors": 0, "pages": 0}}
        for row in self.db.traffic_hits.aggregate(pipeline):
            key = "with_assets" if row["_id"] else "page_only"
            out[key] = {"visitors": row["visitors"], "pages": row["pages"]}
        return out

    # -- assembly ----------------------------------------------------------

    def _compute(self, days: int) -> dict:
        today = datetime.now(VN_TZ).date()
        all_time = days == ALL_TIME
        if all_time:
            first = self._first_day()
            days = (today - datetime.fromisoformat(first).date()).days + 1 if first else 1
            days = max(1, days)
        day_keys = [(today - timedelta(days=i)).isoformat() for i in range(days - 1, -1, -1)]
        since_day = day_keys[0]

        rows = self._visitor_days(since_day)
        merged: dict[str, dict] = {}
        for row in rows:
            m = merged.setdefault(
                row["visitor"],
                {"bot": False, "active_s": 0, "max_scroll": 0, "interactions": 0, "ref_class": row["ref_class"], "country": row["country"]},
            )
            m["bot"] = m["bot"] or row["bot"]
            m["active_s"] += row["active_s"]
            m["max_scroll"] = max(m["max_scroll"], row["max_scroll"])
            m["interactions"] += row["interactions"]
        klass = {visitor: classify_visitor(m) for visitor, m in merged.items()}

        daily = {key: defaultdict(set) for key in day_keys}
        daily_pv = {key: Counter() for key in day_keys}
        for row in rows:
            bucket = daily.get(row["day"])
            if bucket is None:
                continue
            bucket[klass[row["visitor"]]].add(row["visitor"])
            daily_pv[row["day"]][klass[row["visitor"]]] += row["pageviews"]

        hits = self._hits_by_day_class(since_day)
        hits_total: Counter = Counter()
        hits_daily: dict[str, Counter] = {key: Counter() for key in day_keys}
        for hit in hits:
            label = hit["class"] or "unknown"
            hits_total[label] += hit["n"]
            if hit["day"] in hits_daily:
                hits_daily[hit["day"]][label] += hit["n"]

        humans = [v for v, c in klass.items() if c == "human"]
        page_visitors: dict[str, set] = defaultdict(set)
        page_views: Counter = Counter()
        for visitor, path, n in self._visitor_paths(since_day):
            if klass.get(visitor) == "human":
                page_visitors[path].add(visitor)
                page_views[path] += n

        googlebot_daily = [
            {"day": key, "count": sum(n for label, n in hits_daily[key].items() if label == "search_bot_verified")}
            for key in day_keys
        ]
        crawl_files = self.db.traffic_hits.aggregate(
            [
                {"$match": {"day": {"$gte": since_day}, "path": {"$in": ["/robots.txt", "/sitemap.xml"]}, "ua_class": "search_bot_verified"}},
                {"$group": {"_id": "$path", "n": {"$sum": 1}}},
            ]
        )
        crawl_files = {r["_id"]: r["n"] for r in crawl_files}
        pageview_events = sum(row["pageviews"] for row in rows)

        return {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "days": days,
            "all_time": all_time,
            "visitors": {
                "human": sum(1 for c in klass.values() if c == "human"),
                "unengaged": sum(1 for c in klass.values() if c == "unengaged"),
                "bot": sum(1 for c in klass.values() if c == "bot"),
                "total": len(klass),
            },
            "human_pageviews": sum(daily_pv[k]["human"] for k in day_keys),
            "avg_active_seconds": round(sum(merged[v]["active_s"] for v in humans) / len(humans), 1) if humans else 0,
            "avg_max_scroll": round(sum(merged[v]["max_scroll"] for v in humans) / len(humans), 1) if humans else 0,
            "daily": [
                {
                    "day": key,
                    "human_visitors": len(daily[key]["human"]),
                    "human_pageviews": daily_pv[key]["human"],
                    "unengaged_visitors": len(daily[key]["unengaged"]),
                    "bot_visitors": len(daily[key]["bot"]),
                    "hits_by_class": dict(hits_daily[key]),
                }
                for key in day_keys
            ],
            "hits_by_class": dict(hits_total),
            "referrers": dict(Counter(merged[v]["ref_class"] for v in humans)),
            "countries": dict(Counter(merged[v]["country"] or "??" for v in humans).most_common(10)),
            "top_pages": [
                {"path": path, "pageviews": n, "visitors": len(page_visitors[path])}
                for path, n in page_views.most_common(TOP_N)
            ],
            "google": {
                "verified_hits": hits_total.get("search_bot_verified", 0),
                "fake_hits": hits_total.get("search_bot_fake", 0),
                "daily": googlebot_daily,
                "top_paths": self._googlebot_paths(since_day),
                "robots_fetches": crawl_files.get("/robots.txt", 0),
                "sitemap_fetches": crawl_files.get("/sitemap.xml", 0),
                "organic_human_visitors": sum(1 for v in humans if merged[v]["ref_class"] == "google"),
            },
            "coverage": {
                "browser_hits": hits_total.get("browser", 0),
                "pageview_events": pageview_events,
            },
            "browser_log_signal": self._browser_asset_signal(since_day),
        }
