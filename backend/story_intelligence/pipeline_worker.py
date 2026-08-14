"""Drain every downstream Story Intelligence queue in dependency order.

story_intelligence.generation (ScriptWorker) has been removed -- see
story_intelligence/README.md, which already scoped Writer/LLM/TTS/media out
of this package. Scripts are generated on demand via
story_intelligence.scripting.ScriptService, exposed through
story_intelligence/api's fact-sheet/script endpoints, not a queue stage here.
"""

import argparse

from story_intelligence.settings.db import get_db
from story_intelligence.clustering.worker import ClusterWorker
from story_intelligence.context.worker import ContextWorker
from story_intelligence.repositories import ensure_indexes
from story_intelligence.verification.worker import VerificationWorker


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

