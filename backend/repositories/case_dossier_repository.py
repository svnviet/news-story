class CaseDossierRepository:
    """One row per legal case (keyed by the seed cluster the dossier was
    built from). `member_cluster_ids` holds the seed plus every related
    cluster, so a later seed already inside a recent dossier is recognised
    as the same case instead of getting a duplicate dossier."""

    def __init__(self, db):
        self.collection = db.case_dossiers

    def get(self, seed_cluster_id):
        return self.collection.find_one({"seed_cluster_id": seed_cluster_id})

    def save(self, dossier):
        self.collection.replace_one(
            {"seed_cluster_id": dossier["seed_cluster_id"]}, dossier, upsert=True
        )
        return dossier

    def find_covering(self, cluster_id):
        """A dossier, built from a DIFFERENT seed, that lists `cluster_id`
        as a member -- the same case, already filed."""
        return self.collection.find_one(
            {"member_cluster_ids": cluster_id, "seed_cluster_id": {"$ne": cluster_id}}
        )

    def list(self, *, ready=None, limit=50):
        query = {} if ready is None else {"ready": ready}
        return list(self.collection.find(query).sort("built_at", -1).limit(limit))

    def ensure_indexes(self):
        self.collection.create_index("seed_cluster_id", unique=True)
        self.collection.create_index("member_cluster_ids")
        self.collection.create_index([("ready", 1), ("built_at", -1)])
