"""Background scheduler for Story Intelligence's pipeline stages: feature
extraction -> clustering -> verification -> context/fact-sheet generation.

This replaces news-collection's old story-pipeline container, which ran
these same stages via main.py against a cross-repo `story_intelligence`
import shim (news-story/backend copied into news-collection's build at
image-build time). Those workers live natively in this repo, so story-api
now runs them itself on its own interval -- see api/app.py's lifespan --
instead of needing a separate container and the build-time shim.
"""

import asyncio
import logging

from pipeline.clustering.worker import ClusterWorker
from pipeline.context.worker import ContextWorker
from pipeline.features import ArticleExtractionService
from pipeline.verification.worker import VerificationWorker
from repositories import ensure_indexes

logger = logging.getLogger(__name__)

# Matches news-collection main.py's old --detail-limit/--story-limit defaults
# for these stages.
EXTRACTION_LIMIT = 100
STAGE_LIMIT = 100


def _extract_features(db, limit=EXTRACTION_LIMIT):
    service = ArticleExtractionService(db)
    counters = {"completed": 0, "failed": 0}
    snapshots = (
        db.source_snapshots.find({"normalization.status": {"$in": ["valid", "partial"]}})
        .sort("normalization.normalized_at", -1)
        .limit(max(0, limit))
    )
    for snapshot in snapshots:
        item = db.source_items.find_one({"source_item_key": snapshot.get("source_item_id")})
        if not item:
            counters["failed"] += 1
            continue
        try:
            # extract_item dedupes on input_hash + extractor_version and
            # short-circuits with a single indexed lookup when already done,
            # so re-scanning the same recent snapshots every cycle is cheap
            # once caught up -- no separate cursor/watermark needed.
            service.extract_item(item, snapshot)
            counters["completed"] += 1
        except Exception:
            counters["failed"] += 1
            logger.exception("Feature extraction failed for %s", item.get("canonical_url"))
    return counters


def run_once(db, anthropic_configured, limit=STAGE_LIMIT):
    """One pipeline cycle. Mirrors news-collection main.py's old steps 3-6."""
    features = _extract_features(db)
    logger.info("[pipeline] features: %s", features)

    clusters = ClusterWorker(db).run(limit)
    logger.info("[pipeline] clusters: %s", clusters)

    verification = VerificationWorker(db).run(limit)
    logger.info("[pipeline] verification: %s", verification)

    if anthropic_configured:
        context = ContextWorker(db).run(limit)
        logger.info("[pipeline] context: %s", context)
    else:
        logger.info("[pipeline] context skipped: ANTHROPIC_API_KEY not configured")
        context = {"completed": 0, "failed": 0, "insufficient_data": 0, "missing": 0}

    return {"features": features, "clusters": clusters, "verification": verification, "context": context}


async def run_forever(db, interval_seconds, anthropic_configured):
    # Blocking pymongo/worker calls run in a thread so they don't stall the
    # FastAPI event loop (and thus every other request) for the duration of
    # a cycle. MongoClient's connection pool is thread-safe, so sharing `db`
    # with the request-handling coroutines is fine.
    await asyncio.to_thread(ensure_indexes, db)
    while True:
        logger.info("[pipeline] starting cycle")
        try:
            await asyncio.to_thread(run_once, db, anthropic_configured)
        except Exception:
            logger.exception("[pipeline] cycle failed")
        logger.info("[pipeline] sleeping %ss", interval_seconds)
        await asyncio.sleep(interval_seconds)
