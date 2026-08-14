"""Assign normalized source items to story clusters."""

import argparse

from story_intelligence.settings.db import client
from story_intelligence.repositories import ensure_indexes

from .worker import ClusterWorker


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, default=100)
    parser.add_argument("--max-attempts", type=int, default=3)
    return parser.parse_args()


def main():
    args = parse_args()
    db = client["vn-news"]
    ensure_indexes(db)
    counters = ClusterWorker(db, max_attempts=args.max_attempts).run(limit=args.limit)
    print(f"Cluster worker done: {counters}")


if __name__ == "__main__":
    main()
