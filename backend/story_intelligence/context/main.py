"""Run Layer 5 fact-sheet context jobs."""

import argparse

from story_intelligence.settings.db import get_db
from story_intelligence.repositories import ensure_indexes

from .worker import ContextWorker


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, default=100)
    parser.add_argument("--max-attempts", type=int, default=3)
    args = parser.parse_args()
    db = get_db("core")
    ensure_indexes(db)
    print(f"Context worker done: {ContextWorker(db, args.max_attempts).run(args.limit)}")


if __name__ == "__main__":
    main()
