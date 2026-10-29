class ClusterGroupRepository:
    """One row per proposed/approved grouping of clusters -- either
    group_type "same_event" (ClusterGroupMatcher: the clusters are
    believed to be the same real-world event) or "topic_series"
    (TopicMatcher: different events sharing a theme). Missing/None
    group_type on an old document means "same_event", the only type that
    existed before this field was added.

    Downstream of this: pipeline/grouping/group_materializer.py turns an
    approved group into a synthetic cluster + merged fact sheet (via
    ClusterRepository/FactSheetRepository), which the rest of the video
    pipeline (ScriptPlanner, build_story_plan, VideoPublishService) then
    consumes exactly like any other cluster -- unmodified."""

    def __init__(self, db):
        self.collection = db.cluster_groups

    def get(self, group_id):
        return self.collection.find_one({"group_id": group_id})

    def create(self, document):
        self.collection.insert_one(document)
        return document

    def update(self, group_id, changes):
        self.collection.update_one({"group_id": group_id}, {"$set": changes})
        return self.get(group_id)

    @staticmethod
    def _group_type_query(group_type):
        """A plain equality filter would silently stop matching any
        document created before this field existed once group_type=
        "same_event" is passed -- Mongo equality excludes a missing field,
        which would quietly break find_active_for_cluster's locking (and
        list's resolve/reconcile filtering) for every pre-existing
        same_event group the moment this parameter started being passed.
        "same_event" therefore also matches a missing/None group_type;
        "topic_series" never existed before this field, so plain equality
        is correct for it."""
        if group_type == "same_event":
            return {"$in": [group_type, None]}
        return group_type

    def list(self, status=None, group_type=None, limit=50):
        query = {}
        if status:
            query["status"] = status
        if group_type:
            query["group_type"] = self._group_type_query(group_type)
        return list(self.collection.find(query).sort("created_at", -1).limit(limit))

    def list_active(self, group_type=None, limit=200):
        """Every group a GroupProposalWorker tick still needs to look at --
        "proposed" (awaiting the content-sufficiency resolve step) or
        "materialized" (candidate for growth/shrink reconciliation).
        "rejected" groups are terminal; the worker never revisits them."""
        query = {"status": {"$in": ["proposed", "materialized"]}}
        if group_type:
            query["group_type"] = self._group_type_query(group_type)
        return list(self.collection.find(query).sort("created_at", -1).limit(limit))

    def find_active_for_cluster(self, cluster_id, group_type=None):
        """An existing non-rejected group this cluster already belongs to,
        if any -- a seed/candidate already spoken for should not be
        proposed into a second, overlapping group OF THE SAME group_type.
        group_type=None (the default) checks across every type, same as
        before this parameter existed. ClusterGroupingService passes its
        own group_type here so a cluster can be a "same_event" member and
        a "topic_series" member at once -- the two group types compete
        for membership independently, never with each other."""
        query = {
            "member_cluster_ids": cluster_id,
            "status": {"$in": ["proposed", "approved", "materialized"]},
        }
        if group_type:
            query["group_type"] = self._group_type_query(group_type)
        return self.collection.find_one(query)

    def find_by_policy_document(self, document_number):
        """The live (non-rejected) group tracking one government document,
        group_type "policy" -- one per document_number by construction."""
        return self.collection.find_one(
            {
                "group_type": "policy",
                "policy_document_number": document_number,
                "status": {"$ne": "rejected"},
            }
        )

    def ensure_indexes(self):
        self.collection.create_index("group_id", unique=True)
        self.collection.create_index("policy_document_number", sparse=True)
        self.collection.create_index("status")
        self.collection.create_index("member_cluster_ids")
