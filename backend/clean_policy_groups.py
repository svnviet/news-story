"""One-off clean-up of policy groups built before the focus filter existed.

1. Every proposed/materialized policy group drops members that only mention
   the document in passing (policy.references.title_coverage). Uses
   ClusterGroupingService.remove_members, so the synthetic cluster is rebuilt
   in place and a group left with < 2 members is dissolved.
2. Brief facts that are OCR noise are dropped; a facts_ready brief left with
   fewer than MIN_FACTS goes back to awaiting_text.

Groups whose synthetic cluster already has a video job are never touched.
A JSON backup of every changed group / brief is written first.

    python clean_policy_groups.py            # dry run
    python clean_policy_groups.py --apply
"""

import argparse
import json
from datetime import datetime, timezone

from pymongo import MongoClient

from policy.facts import is_readable
from policy.references import FOCUSED_COVERAGE
from policy.repositories import PolicyLinkRepository
from policy.services import MIN_FACTS
from services.policy_group_adapter import PolicyClusterGroupAdapter
from settings import Config

MIN_CONFIDENCE = 0.9


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--backup", default="policy_groups_backup.json")
    args = parser.parse_args()

    db = MongoClient(Config.MONGO_URI)[Config.DB_NAME]
    links = PolicyLinkRepository(db)
    adapter = PolicyClusterGroupAdapter(db)
    backup = {"groups": [], "briefs": []}
    stats = {"groups": 0, "trimmed": 0, "dissolved": 0, "untouched": 0, "skipped_has_video": 0, "members_removed": 0}

    for group in db.cluster_groups.find({"group_type": "policy", "status": {"$in": ["proposed", "materialized"]}}):
        stats["groups"] += 1
        number = group["policy_document_number"]
        synthetic = group.get("materialized_cluster_id")
        if synthetic and db.cluster_video_jobs.count_documents({"cluster_id": synthetic}):
            stats["skipped_has_video"] += 1
            continue
        brief = db.policy_briefs.find_one({"document_number": number}) or {}
        focused = set(links.focused_cluster_ids(number, brief.get("title") or "", MIN_CONFIDENCE, FOCUSED_COVERAGE))
        drop = [cid for cid in group["member_cluster_ids"] if cid not in focused]
        if not drop:
            stats["untouched"] += 1
            continue
        remaining = len(group["member_cluster_ids"]) - len(drop)
        stats["members_removed"] += len(drop)
        stats["dissolved" if remaining < 2 else "trimmed"] += 1
        print(f"  {number}: {len(group['member_cluster_ids'])} -> {remaining}{' (dissolve)' if remaining < 2 else ''}")
        backup["groups"].append({k: v for k, v in group.items() if k != "_id"} | {"removed": drop})
        if args.apply:
            adapter.grouping.remove_members(group["group_id"], drop)

    fact_changes = 0
    for brief in db.policy_briefs.find({"status": {"$in": ["facts_ready", "awaiting_text"]}, "facts.0": {"$exists": True}}):
        facts = brief["facts"]
        kept = [f for f in facts if is_readable(f.get("content") or "")]
        if len(kept) == len(facts):
            continue
        fact_changes += 1
        status = brief["status"] if len(kept) >= MIN_FACTS else "awaiting_text"
        backup["briefs"].append({"document_number": brief["document_number"], "status": brief["status"], "facts": facts})
        if args.apply:
            db.policy_briefs.update_one({"_id": brief["_id"]}, {"$set": {"facts": kept, "status": status}})

    print(stats, "| briefs with OCR facts removed:", fact_changes)
    if args.apply and (backup["groups"] or backup["briefs"]):
        backup["at"] = datetime.now(timezone.utc).isoformat()
        with open(args.backup, "w", encoding="utf-8") as fh:
            json.dump(backup, fh, ensure_ascii=False, default=str, indent=1)
        print("backup:", args.backup)


if __name__ == "__main__":
    main()
