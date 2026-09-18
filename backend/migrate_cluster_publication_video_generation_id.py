"""Backfill video_generation_id onto existing cluster_publications documents.

cluster_publications used to be keyed uniquely by (cluster_id, platform) --
ClusterPublicationRepository.reserve() now keys uniqueness on
(video_generation_id, platform) instead, so a regenerated video isn't
permanently blocked from publishing by an earlier generation's publish
history (see the repository's class docstring). Every publication created
before this change is missing video_generation_id; this backfills it from
the cluster's current cluster_video_jobs.video_generation_id, which is
accurate for every cluster that has only ever had one generation
(true for all of them at the time this was written -- the bug this fixes
had not yet been possible to hit twice for the same cluster).

Dry-run by default. Production usage:
    PYTHONPATH=backend python backend/migrate_cluster_publication_video_generation_id.py --apply

Run this BEFORE ClusterPublicationRepository.ensure_indexes() is called
with the new unique index on a database that still has publications missing
video_generation_id -- multiple docs with a missing field collide on the
implicit null under a unique index.
"""

import argparse

from settings.db import get_db


def backfill(db, *, apply=False):
    counters = {"eligible": 0, "updated": 0, "already_set": 0, "no_matching_job": 0}
    for publication in db.cluster_publications.find({}):
        if publication.get("video_generation_id"):
            counters["already_set"] += 1
            continue
        counters["eligible"] += 1
        job = db.cluster_video_jobs.find_one({"cluster_id": publication["cluster_id"]})
        video_generation_id = job.get("video_generation_id") if job else None
        if not video_generation_id:
            counters["no_matching_job"] += 1
            continue
        if apply:
            db.cluster_publications.update_one(
                {"_id": publication["_id"]},
                {"$set": {"video_generation_id": video_generation_id}},
            )
        counters["updated"] += 1
    return counters


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    result = backfill(get_db("core"), apply=args.apply)
    print(result)
    if not args.apply:
        print("Dry run -- pass --apply to write changes.")
