import logging
import os

from dotenv import load_dotenv

load_dotenv()


class Config:
    DB_PASSWORD = os.environ.get("DB_PASSWORD", default="<PASSWORD>")
    DB_USER = os.environ.get("DB_USER", default="<DB_USER>")
    DB_NAME = os.environ.get("DB_NAME", default="<DB_USER>")
    DB_HOST = os.environ.get("DB_HOST", default="<DB_HOST>")
    MONGO_URI = f"mongodb://{DB_USER}:{DB_PASSWORD}@{DB_HOST}:27017/{DB_NAME}?authSource=admin"
    # Named MongoDB connection targets (settings/db.py:get_db). "core" is the
    # one database everything uses today; every caller currently hardcodes
    # "vn-news" rather than using DB_NAME (which defaults to the placeholder
    # "<DB_USER>"), so that's the fallback here too, not DB_NAME verbatim.
    # ML_DB_NAME: a separate logical database (same deployment/credentials as
    # "core") purely for future ML training data (clustering_training_pairs,
    # see repositories/clustering_feedback_repository.py) -- physically
    # isolated from operational collections, never read by any clustering
    # decision today.
    ML_DB_NAME = os.environ.get("ML_DB_NAME", default="vn-news-story-ml")
    DB_TARGETS = {
        "core": {
            "user": DB_USER,
            "password": DB_PASSWORD,
            "host": DB_HOST,
            "name": DB_NAME if DB_NAME not in ("", "<DB_USER>") else "vn-news",
        },
        "ml": {
            "user": DB_USER,
            "password": DB_PASSWORD,
            "host": DB_HOST,
            "name": ML_DB_NAME,
        },
    }
    # STORY_API_TOKEN empty means no auth check -- fine for local dev, must
    # be set before this crosses onto a shared/production host.
    STORY_API_TOKEN = os.environ.get("STORY_API_TOKEN", default="")
    # Comma-separated origins allowed to call this FastAPI service directly
    # from a browser (story-intelligence-ui). "*" (default) is fine while
    # STORY_API_TOKEN is unset; tighten this once it's set, since CORS is
    # the only thing standing between an arbitrary site and this API.
    STORY_API_CORS_ORIGINS = os.environ.get("STORY_API_CORS_ORIGINS", default="*")
    # news-vimo-ai (NestJS video generation service) and yb-integration
    # (FastAPI YouTube publisher). Both are currently unauthenticated REST
    # APIs -- fine for local dev, must be locked down before this crosses
    # onto a shared/production host.
    VIMO_AI_URL = os.environ.get("VIMO_AI_URL", default="http://127.0.0.1:8000")
    YB_INTEGRATION_URL = os.environ.get("YB_INTEGRATION_URL", default="http://127.0.0.1:8002")
    # One LLM call per cluster to identify/consolidate facts
    # (facts/llm_fact_extractor.py). Empty key means the extractor raises at
    # call time, not at import time -- fine for local dev/tests that inject a
    # fake extractor, must be set before context_jobs runs for real.
    ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY", default="")
    FACT_EXTRACTION_MODEL = os.environ.get("FACT_EXTRACTION_MODEL", default="claude-sonnet-5")
    # "llm" (default) -- LLMFactExtractor, requires ANTHROPIC_API_KEY. "local"
    # -- LocalFactExtractor (facts/local_fact_extractor.py), no network/API
    # key needed but much lower quality: no subject/predicate parsing,
    # cross-source dedup, or conflict/unknown detection.
    FACT_EXTRACTION_MODE = os.environ.get("FACT_EXTRACTION_MODE", default="llm")
    # How often api/app.py's lifespan task (services/pipeline_scheduler.py)
    # re-runs the feature-extraction/clustering/verification/context stages.
    # Replaces the old standalone story-pipeline container's shell loop.
    STORY_PIPELINE_INTERVAL_SECONDS = int(os.environ.get("STORY_PIPELINE_INTERVAL_SECONDS", default="1800"))
    LOG_LEVEL = logging.DEBUG
    LOG_FORMAT = "('%(asctime)s - %(levelname)s - %(message)s')"
    logging.basicConfig(level=LOG_LEVEL, format=LOG_FORMAT, handlers=[logging.StreamHandler()])
