"""Assign normalized source items to story clusters."""

import argparse

from repositories import ensure_indexes
from settings.db import get_db

from .worker import ClusterWorker


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, default=100)
    parser.add_argument("--max-attempts", type=int, default=3)
    return parser.parse_args()


def main():
    args = parse_args()
    db = get_db("core")
    ensure_indexes(db)
    counters = ClusterWorker(db, max_attempts=args.max_attempts).run(limit=args.limit)
    print(f"Cluster worker done: {counters}")


if __name__ == "__main__":
    main()
