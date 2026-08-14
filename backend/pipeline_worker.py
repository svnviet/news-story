"""Drain every downstream Story Intelligence queue in dependency order.

Writer/LLM/TTS/media generation is scoped out of this package (see
README.md). Script Plans are built on demand via
pipeline.scripting.ScriptPlanner, exposed through api/routes_script_plans.py,
not a queue stage here.
"""

import argparse

from settings.db import get_db
from pipeline.clustering.worker import ClusterWorker
from pipeline.context.worker import ContextWorker
from repositories import ensure_indexes
from pipeline.verification.worker import VerificationWorker


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, default=500, help="Maximum jobs processed by each stage")
    parser.add_argument("--max-attempts", type=int, default=3)
    return parser.parse_args()


def main():
    args = parse_args()
    db = get_db("core")
    ensure_indexes(db)

    results = {
        "clusters": ClusterWorker(db, args.max_attempts).run(args.limit),
        "verification": VerificationWorker(db, args.max_attempts).run(args.limit),
        "context": ContextWorker(db, args.max_attempts).run(args.limit),
    }
    print(f"Story pipeline done: {results}")


if __name__ == "__main__":
    main()

