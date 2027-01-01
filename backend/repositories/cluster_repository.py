import re


class ClusterRepository:
    def __init__(self, db):
        self.collection = db.story_clusters

    def get(self, cluster_id):
        return self.collection.find_one({"cluster_id": cluster_id})

    def create(self, document):
        self.collection.insert_one(document)
        return document

    def update(self, cluster_id, changes):
        self.collection.update_one({"cluster_id": cluster_id}, {"$set": changes})
        return self.get(cluster_id)

    def unset(self, cluster_id, fields):
        """Removes `fields` entirely rather than $set-ing them to None --
        selector.py's own eligibility query matches
        folded_into_group_id with {"$exists": False}, which a leftover
        null value would NOT satisfy. Used by
        ClusterGroupingService.remove_members/_dissolve to free a cluster
        a group proposal worker folded in and later decided didn't fit."""
        self.collection.update_one(
            {"cluster_id": cluster_id}, {"$unset": {field: "" for field in fields}}
        )
        return self.get(cluster_id)

    def set_case_id(self, cluster_ids, case_id):
        """Points clusters at their legal case (see CaseLinkRepository). Only
        a cluster with no case yet is touched: `case_id` is a pointer to the
        primary case, case_links stays the source of truth for the rest."""
        if not cluster_ids:
            return 0
        return self.collection.update_many(
            {
                "cluster_id": {"$in": list(cluster_ids)},
                "$or": [{"case_id": {"$exists": False}}, {"case_id": None}],
            },
            {"$set": {"case_id": case_id}},
        ).modified_count

    def list(self, query=None, limit=100, sort=None):
        ordering = sort or [("last_activity_at", -1)]
        return list(self.collection.find(query or {}).sort(ordering).limit(limit))

    def find_candidates(self, category_id, since, limit):
        query = {
            "status": {"$in": ["developing", "active"]},
            "last_activity_at": {"$gte": since},
        }
        if category_id and category_id != "chua-xac-dinh":
            # Several RSS publishers do not provide a normalized category.
            # Keep their clusters eligible; similarity still decides whether
            # the actual event matches.
            query["category_id"] = {"$in": [category_id, None]}
        return list(
            self.collection.find(query).sort("last_activity_at", -1).limit(limit)
        )

    def find_token_candidates(self, tokens, since, until=None, limit=3000):
        """Live clusters whose title tokens share at least one of `tokens`,
        active in [since, until]; newest first. Returns light documents (id,
        category, tokens, activity) for ranking -- the caller fetches the few
        it keeps. Served by the (candidate_tokens, last_activity_at) index."""
        if not tokens:
            return []
        activity = {"$gte": since}
        if until is not None:
            activity["$lte"] = until
        return list(
            self.collection.find(
                {
                    "status": {"$in": ["developing", "active"]},
                    "last_activity_at": activity,
                    "candidate_tokens": {"$in": list(tokens)},
                },
                {
                    "cluster_id": 1,
                    "category_id": 1,
                    "candidate_tokens": 1,
                    "last_activity_at": 1,
                },
            )
            .sort("last_activity_at", -1)
            .limit(limit)
        )

    def find_key_candidates(self, keys, since, until=None, limit=150):
        """Live clusters sharing an article key (a rare name, a copied sentence), newest first.
        Served by the (candidate_keys, last_activity_at) index."""
        activity = {"$gte": since}
        if until is not None:
            activity["$lte"] = until
        return list(
            self.collection.find(
                {"status": {"$in": ["developing", "active"]}, "last_activity_at": activity,
                 "candidate_keys": {"$in": list(keys)}}
            )
            .sort("last_activity_at", -1)
            .limit(limit)
        )

    def token_document_frequencies(self, tokens, since, until=None):
        """{token: number of live clusters carrying it} among clusters active
        in [since, until], plus the window's total under the key None. One
        indexed count per token (candidate_tokens, last_activity_at)."""
        activity = {"$gte": since}
        if until is not None:
            activity["$lte"] = until
        live = {"status": {"$in": ["developing", "active"]}, "last_activity_at": activity}
        frequencies = {
            token: self.collection.count_documents({**live, "candidate_tokens": token})
            for token in tokens
        }
        frequencies[None] = self.collection.count_documents(live)
        return frequencies

    def get_many_list(self, cluster_ids):
        by_id = self.get_many(cluster_ids)
        return [by_id[i] for i in cluster_ids if i in by_id]

    def find_closed_candidates(self, category_id, since, limit):
        """Closed clusters in `category_id` active within `since` --
        candidate "earlier occurrence" pool for FollowupMatcher. status is
        a single equality value (not $in) since a follow-up's whole point
        is that the earlier event has already closed/been judged over;
        this still uses the (status, category_id, last_activity_at) index
        as a normal equality prefix, same as find_candidates."""
        query = {"status": "closed", "last_activity_at": {"$gte": since}}
        if category_id and category_id != "chua-xac-dinh":
            query["category_id"] = {"$in": [category_id, None]}
        return list(
            self.collection.find(query).sort("last_activity_at", -1).limit(limit)
        )

    def find_candidates_any_status(self, category_id, since, limit):
        """Any live cluster (developing/active/closed -- excludes "merged",
        a dead pointer-only status) active within `since` -- candidate pool
        for TopicMatcher, which groups by theme regardless of each event's
        own lifecycle stage. status here can't anchor the (status,
        category_id, last_activity_at) index as an equality prefix -- see
        the extra (category_id, last_activity_at) index below."""
        query = {"status": {"$ne": "merged"}, "last_activity_at": {"$gte": since}}
        if category_id and category_id != "chua-xac-dinh":
            query["category_id"] = {"$in": [category_id, None]}
        return list(
            self.collection.find(query).sort("last_activity_at", -1).limit(limit)
        )

    def search(
        self,
        *,
        since,
        title=None,
        category_id=None,
        statuses=None,
        min_articles=0,
        sort="recent",
        limit=50,
        after=None,
    ):
        """Catalog query for curation: clusters active since `since`, newest
        (or largest) first. `title` is a case-insensitive substring match.
        `after` is a (last_activity_at, cluster_id) cursor from the previous
        page; it only applies to sort="recent", whose order is total."""
        query = {"last_activity_at": {"$gte": since}}
        if after and sort == "recent":
            when, cluster_id = after
            query = {
                "$and": [
                    query,
                    {
                        "$or": [
                            {"last_activity_at": {"$lt": when}},
                            {"last_activity_at": when, "cluster_id": {"$lt": cluster_id}},
                        ]
                    },
                ]
            }
        query["status"] = {"$in": statuses} if statuses else {"$ne": "merged"}
        if category_id:
            query["category_id"] = category_id
        if title:
            query["canonical_title"] = {"$regex": re.escape(title), "$options": "i"}
        if min_articles:
            query["article_count"] = {"$gte": min_articles}
        ordering = (
            [("article_count", -1), ("last_activity_at", -1)]
            if sort == "articles"
            else [("last_activity_at", -1), ("cluster_id", -1)]
        )
        return list(self.collection.find(query).sort(ordering).limit(limit))

    def get_many(self, cluster_ids):
        return {
            c["cluster_id"]: c
            for c in self.collection.find({"cluster_id": {"$in": list(cluster_ids)}})
        }

    def ensure_indexes(self):
        self.collection.create_index("cluster_id", unique=True)
        self.collection.create_index(
            [("status", 1), ("category_id", 1), ("last_activity_at", -1)]
        )
        self.collection.create_index(
            [("candidate_tokens", 1), ("last_activity_at", -1)]
        )
        self.collection.create_index(
            [("candidate_keys", 1), ("last_activity_at", -1)]
        )
        self.collection.create_index([("trend.level", 1), ("trend.score", -1)])
        self.collection.create_index([("category_id", 1), ("last_activity_at", -1)])
        # Dashboard tiles scope by last_activity_at alone (no category) --
        # none of the compound indexes above can serve a bare date range.
        self.collection.create_index([("last_activity_at", -1)])
        # Primary legal case a cluster was filed into (set_case_id).
        self.collection.create_index("case_id", sparse=True)
