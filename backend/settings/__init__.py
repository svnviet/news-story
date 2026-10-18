import logging
import os

from dotenv import load_dotenv

load_dotenv()


class Config:
    DB_PASSWORD = os.environ.get("DB_PASSWORD", default="<PASSWORD>")
    DB_USER = os.environ.get("DB_USER", default="<DB_USER>")
    DB_NAME = os.environ.get("DB_NAME", default="<DB_USER>")
    DB_HOST = os.environ.get("DB_HOST", default="<DB_HOST>")
    MONGO_URI = (
        f"mongodb://{DB_USER}:{DB_PASSWORD}@{DB_HOST}:27017/{DB_NAME}?authSource=admin"
    )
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
    YB_INTEGRATION_URL = os.environ.get(
        "YB_INTEGRATION_URL", default="http://127.0.0.1:8002"
    )
    # news-collection's Flask app -- used by NewsCollectionClient to build the
    # /news/<source_item_key> landing-page link attached to cluster memberships
    # (see clients/news_collection_client.py, services/dashboard_service.py).
    NEWS_COLLECTION_URL = os.environ.get(
        "NEWS_COLLECTION_URL", default="http://127.0.0.1:5000"
    )
    # This service's own public base URL, as reachable from yb-integration
    # (now off-host, see YB_INTEGRATION_URL above). Used to build a
    # /story-intelligence/clusters/{id}/video/file URL yb-integration can
    # fetch the render from, since it can no longer read vimo-ai's local
    # path directly -- see clients/youtube_integration_client.py.
    STORY_API_PUBLIC_URL = os.environ.get(
        "STORY_API_PUBLIC_URL", default="http://127.0.0.1:8003"
    )
    # LinkFlow (see clients/shortlink_client.py, https://api.lnkfl.sbs/developers).
    # Kept as its own setting (not reused from another *_URL) so switching
    # providers later is a config change, not a code change.
    SHORTLINK_SERVICE_URL = os.environ.get(
        "SHORTLINK_SERVICE_URL", default="https://api.lnkfl.sbs"
    )
    # Bearer token (JWT or lfk_... API key) for LinkFlow -- empty until issued.
    SHORTLINK_API_KEY = os.environ.get("SHORTLINK_API_KEY", default="")
    # Shared volume vimo-ai renders land in (same one yb-integration reads
    # from to upload to YouTube, and news-collection's Flask app mounts
    # under the same env var name). video_uri on a job doc is an absolute
    # path under this root -- routes_video.py's /video/file route serves it
    # to the browser directly, since story-api is otherwise never given
    # network access to vimo-ai's storage layer.
    VIMO_ARTIFACT_ROOT = os.environ.get(
        "VIMO_ARTIFACT_ROOT", default="/shared/artifacts"
    )
    # How often api/app.py's single StoryPipelineWorker checks scheduled
    # inputs and drains clustering/verification/context queues.
    # Replaces the old standalone story-pipeline container's shell loop.
    STORY_PIPELINE_INTERVAL_SECONDS = int(
        os.environ.get("STORY_PIPELINE_INTERVAL_SECONDS", default="1800")
    )
    # How many category pipelines pipeline/auto_publish/worker.py advances
    # in parallel per tick. Default is 1 -- news-vimo-ai is a single-process
    # worker with no distributed lock (see its README) and its own
    # concurrency is a hardcoded take:10 with no per-render thread cap, so
    # this side deliberately never submits more than one video generation
    # at a time unless that machine is sized and tuned for more.
    AUTO_PUBLISH_CONCURRENCY = int(
        os.environ.get("AUTO_PUBLISH_CONCURRENCY", default="1")
    )
    # A script_plan whose own recommended_seconds (selected facts' word
    # count at vimo-ai's real speaking rate) comes in under this is too
    # thin to be worth a video -- pipeline/auto_publish/worker.py skips it
    # and tries a different cluster next tick instead of generating/
    # publishing something threadbare.
    AUTO_PUBLISH_MIN_SCRIPT_SECONDS = int(
        os.environ.get("AUTO_PUBLISH_MIN_SCRIPT_SECONDS", default="20")
    )
    # ScriptPlanner.build()'s recommended_seconds (selected facts' word
    # count / words-per-second) divided by this before use -- the raw
    # word-count estimate consistently runs longer than vimo-ai's actual
    # rendered video, so a value > 1 here shortens the estimate.
    SCRIPT_DURATION_COMPRESSION_FACTOR = float(
        os.environ.get("SCRIPT_DURATION_COMPRESSION_FACTOR", default="1.3")
    )
    # How often api/app.py runs one AutoPublishWorker.run() tick, in-process
    # -- same "runs automatically as soon as story-api starts" model as
    # STORY_PIPELINE_INTERVAL_SECONDS above, so no separate cron/systemd
    # timer is required. 300s (5 min) matches the granularity slots are
    # advanced at (LEAD_TIME / upload-time precision in worker.py).
    AUTO_PUBLISH_INTERVAL_SECONDS = int(
        os.environ.get("AUTO_PUBLISH_INTERVAL_SECONDS", default="300")
    )
    # How often api/app.py runs one GroupProposalWorker.run() tick,
    # in-process -- same "runs automatically as soon as story-api starts"
    # model as STORY_PIPELINE_INTERVAL_SECONDS above. Much longer than
    # AUTO_PUBLISH_INTERVAL_SECONDS: clustering/entity data doesn't churn
    # that fast, and each tick's matcher re-scoring is heavier (every open
    # ungrouped cluster as a potential seed, plus every existing group's
    # own grow/shrink re-check).
    GROUP_PROPOSAL_INTERVAL_SECONDS = int(
        os.environ.get("GROUP_PROPOSAL_INTERVAL_SECONDS", default="1800")
    )
    GOOGLE_TRENDS_ENABLED = os.environ.get(
        "GOOGLE_TRENDS_ENABLED", "true"
    ).strip().lower() in {"1", "true", "yes"}
    GOOGLE_TRENDS_GEO = os.environ.get("GOOGLE_TRENDS_GEO", "VN").strip().upper()
    GOOGLE_TRENDS_INTERVAL_SECONDS = int(
        os.environ.get("GOOGLE_TRENDS_INTERVAL_SECONDS", "1800")
    )
    GOOGLE_TRENDS_TIMEOUT_SECONDS = float(
        os.environ.get("GOOGLE_TRENDS_TIMEOUT_SECONDS", "20")
    )
    # OpenTelemetry tracing -- see tracing.py. OTEL_EXPORTER_OTLP_ENDPOINT
    # empty (the default) is how tracing stays off: init_tracing() no-ops
    # rather than pointing at a guessed default collector, so nothing here
    # is a hardcoded endpoint/credential -- both must be supplied by the
    # deployment environment.
    OTEL_SERVICE_NAME = os.environ.get("OTEL_SERVICE_NAME", default="story-api")
    OTEL_EXPORTER_OTLP_ENDPOINT = os.environ.get(
        "OTEL_EXPORTER_OTLP_ENDPOINT", default=""
    )
    OTEL_TOKEN = os.environ.get("OTEL_TOKEN", default="")
    APP_ENV = os.environ.get("APP_ENV", default="production")
    LOG_LEVEL = logging.DEBUG
    LOG_FORMAT = "('%(asctime)s - %(levelname)s - %(message)s')"
    logging.basicConfig(
        level=LOG_LEVEL, format=LOG_FORMAT, handlers=[logging.StreamHandler()]
    )
