"""One-off: the "Chính sách" category keeps only gov clusters.

- removes the category rows filed by policy-worker (single RSS clusters) and
  policy-group (per-document news groups);
- dissolves per-document policy groups so their member clusters are free again
  and the documents become eligible for a gov cluster (the gov stage skips a
  document that a policy group already covers). Groups whose synthetic cluster
  already has a video job are kept as they are.

A JSON backup of every removed row / dissolved group is written first.

    python drop_policy_news_packages.py            # dry run
    python drop_policy_news_packages.py --apply
"""

import argparse
import json
from datetime import datetime, timezone

from pymongo import MongoClient

from services.policy_group_adapter import PolicyClusterGroupAdapter
from settings import Config

CATEGORY_ID = "chinh-sach"
DROPPED_ASSIGNERS = ["policy-worker", "policy-group"]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--backup", default="policy_packages_backup.json")
    args = parser.parse_args()

    db = MongoClient(Config.MONGO_URI)[Config.DB_NAME]
    rows = list(db.cluster_category_map.find({"category_id": CATEGORY_ID, "assigned_by": {"$in": DROPPED_ASSIGNERS}}))
    groups = list(db.cluster_groups.find({"group_type": "policy", "status": {"$in": ["proposed", "materialized"]}}))
    to_dissolve, kept = [], []
    for group in groups:
        synthetic = group.get("materialized_cluster_id")
        has_video = synthetic and db.cluster_video_jobs.count_documents({"cluster_id": synthetic})
        (kept if has_video else to_dissolve).append(group)

    by_assigner = {a: sum(1 for r in rows if r["assigned_by"] == a) for a in DROPPED_ASSIGNERS}
    print(f"category rows to remove: {len(rows)} {by_assigner}")
    print(f"policy groups: dissolve {len(to_dissolve)}, keep (already have a video) {len(kept)}")
    if not args.apply:
        return

    backup = {
        "at": datetime.now(timezone.utc).isoformat(),
        "category_rows": [{k: v for k, v in r.items() if k != "_id"} for r in rows],
        "groups": [{k: v for k, v in g.items() if k != "_id"} for g in to_dissolve],
    }
    with open(args.backup, "w", encoding="utf-8") as fh:
        json.dump(backup, fh, ensure_ascii=False, default=str, indent=1)

    adapter = PolicyClusterGroupAdapter(db)
    for group in to_dissolve:
        # removing every member dissolves the group: members unfolded, synthetic cluster closed
        adapter.grouping.remove_members(group["group_id"], list(group["member_cluster_ids"]))
    deleted = db.cluster_category_map.delete_many({"_id": {"$in": [r["_id"] for r in rows]}})
    print(f"dissolved {len(to_dissolve)} groups; removed {deleted.deleted_count} category rows; backup: {args.backup}")


if __name__ == "__main__":
    main()
