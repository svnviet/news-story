import logging
import os

from dotenv import load_dotenv

load_dotenv()


class Config:
    DB_PASSWORD = os.environ.get("DB_PASSWORD", default="<PASSWORD>")
    DB_USER = os.environ.get("DB_USER", default="<DB_USER>")
    DB_NAME = os.environ.get("DB_NAME", default="<DB_USER>")
    DB_HOST = os.environ.get("DB_HOST", default="<DB_HOST>")
    DB_PORT = int(os.environ.get("DB_PORT", default="27017"))
    MONGO_URI = (
        f"mongodb://{DB_USER}:{DB_PASSWORD}@{DB_HOST}:{DB_PORT}/{DB_NAME}?authSource=admin"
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
            "port": DB_PORT,
            "name": DB_NAME if DB_NAME not in ("", "<DB_USER>") else "vn-news",
        },
        "ml": {
            "user": DB_USER,
            "password": DB_PASSWORD,
            "host": DB_HOST,
            "port": DB_PORT,
            "name": ML_DB_NAME,
        },
    }
    # STORY_API_TOKEN empty means no auth check -- fine for local dev, must
    # be set before this crosses onto a shared/production host.
    STORY_API_TOKEN = os.environ.get("STORY_API_TOKEN", default="")
    # A second token that can only read (GET/HEAD): hand this one to other services.
    STORY_API_READ_TOKEN = os.environ.get("STORY_API_READ_TOKEN", default="")
    # The /news-story/ dashboard no longer carries the token: nginx's
    # /story-api/ location stamps X-Story-Ui-Proxy: 1 on every request it
    # forwards, and with this flag on such requests skip the token check
    # (see api/auth.py). Anyone who can reach /story-api/ through nginx is
    # then trusted, so protect that path at nginx/Cloudflare level.
    STORY_API_TRUST_UI_PROXY = os.environ.get("STORY_API_TRUST_UI_PROXY", default="false").strip().lower() in ("1", "true", "yes")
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
    # news-nlp-sports (football clusters/stories), see clients/sports_client.py.
    SPORTS_API_URL = os.environ.get("SPORTS_API_URL", default="https://football.vimob.sbs")
    SPORTS_API_KEY = os.environ.get("NEWS_NLP_SPORTS_API_KEY", default="")
    # Teams offered in the football page's team search (comma-separated team
    # ids; empty = every team). Only Man Utd for now.
    FOOTBALL_VISIBLE_TEAMS = [
        t.strip()
        for t in os.environ.get("FOOTBALL_VISIBLE_TEAMS", default="team:man_utd").split(",")
        if t.strip()
    ]
    # Football video publisher (pipeline/football_publish/): uploads the
    # finished videos of news-nlp-sports to YouTube. Which channel, and
    # whether it runs at all, comes from an enabled auto-publish schedule with
    # source "football" (settings UI); only the pacing is configured here.
    # Wait between scans while an upload is in flight or videos are still due.
    FOOTBALL_PUBLISH_INTERVAL_SECONDS = int(
        os.environ.get("FOOTBALL_PUBLISH_INTERVAL_SECONDS", default="300")
    )
    # Longest wait when nothing is due: the next scan is normally timed to the
    # service's next_upload_at, this only bounds it in case a video is
    # rescheduled earlier.
    FOOTBALL_PUBLISH_IDLE_MAX_SECONDS = int(
        os.environ.get("FOOTBALL_PUBLISH_IDLE_MAX_SECONDS", default="900")
    )
    # New uploads started per tick (the channel's pacing).
    FOOTBALL_PUBLISH_MAX_UPLOADS_PER_TICK = int(
        os.environ.get("FOOTBALL_PUBLISH_MAX_UPLOADS_PER_TICK", default="1")
    )
    # Sent as X-API-Key to vimo-ai (staging requires it; empty = no header).
    ORCHESTRATOR_SERVICE_API_KEY = os.environ.get("ORCHESTRATOR_SERVICE_API_KEY", default="")
    # Kill switch for fact_condenser's same-metric-at-several-dates merge
    # (timeline dedupe stays on); set to "0" to send every metric fact as-is.
    CONDENSE_STORY_PLAN_METRICS = (
        os.environ.get("CONDENSE_STORY_PLAN_METRICS", default="1") != "0"
    )
    # How long one poll thread waits on a vimo-ai video project before
    # handing it to VideoPublishService.reconcile_generating (a long qna/
    # extended render took ~75 min); VIMO_MAX_RENDER_SECONDS is the hard
    # ceiling after which a still-unfinished project is failed.
    VIMO_POLL_TIMEOUT_SECONDS = int(
        os.environ.get("VIMO_POLL_TIMEOUT_SECONDS", default="2400")
    )
    VIMO_MAX_RENDER_SECONDS = int(
        os.environ.get("VIMO_MAX_RENDER_SECONDS", default="10800")
    )
    YB_INTEGRATION_URL = os.environ.get(
        "YB_INTEGRATION_URL", default="http://127.0.0.1:8002"
    )
    # yb-integration's publish button for the Tin360 Facebook Page.
    FACEBOOK_CHANNEL_ID = os.environ.get("FACEBOOK_CHANNEL_ID", default="fb-tin360")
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
    # Thumbnail/image service (POST /api/v1/thumbnails, GET /api/v1/images/{id}),
    # see clients/thumbnail_client.py.
    THUMBNAIL_SERVICE_URL = os.environ.get(
        "THUMBNAIL_SERVICE_URL", default="https://im.vimob.sbs"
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
    #
    # NOTE 2026-10-20: a real dense cluster (ffbc9f67-...,
    # facts_word_count=9548, extended-news/qa_blocks) computed
    # recommended_seconds=1537s at this 1.3 factor, but vimo-ai's own
    # /v1/story-plans/estimate formula (achievable_word_count =
    # facts_word_count*0.4, see docs/vimo-ai-integration-notes.md) only
    # supports ~849s of real narration for that same content at the
    # corrected TARGET_WPM (pipeline/video/story_plan.py, now 300 since
    # vimo-ai raised its target_wpm ceiling) -- a ~1.8x overshoot at the
    # time this was measured. Tried bumping this to 2.6 to match, but it's
    # a GLOBAL
    # factor applied to every template (short/long/extended/qna-news alike)
    # -- doubling it broke 13 previously-passing
    # tests/pipeline/test_auto_publish_worker.py tests whose short/long-news
    # fixtures were already correctly calibrated at 1.3, so a single global
    # bump isn't safe. Left at 1.3 pending a template-scoped (or
    # content-volume-scoped) correction instead of a blanket one -- see
    # TARGET_WPM's own comment for the qa_blocks-specific data this
    # discovery came from.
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
    # Minimum gap between successive real YouTube upload attempts on the
    # same channel. worker.py's _maybe_upload holds a "ready" slot rather
    # than starting its upload when the channel's last attempt (reserve(),
    # regardless of outcome -- even a failed one still hit the provider
    # API) was more recent than this. Exists because a burst of
    # back-to-back upload/retry calls in a short window is a plausible
    # trigger for YouTube flagging the channel's OAuth grant as abuse and
    # revoking it (observed in production 2026-10-14/15: 5-7 retries within
    # minutes of each other on '@tin-360-pr', credentials revoked
    # throughout). Raised from 600s to 7200s (2h), then lowered to 3600s (1h)
    # per user instruction (2026-12-12): back-to-back uploads are not
    # reasonable -- spread them so the channel keeps enough YouTube quota for
    # every video. No daily cap.
    AUTO_PUBLISH_MIN_UPLOAD_INTERVAL_SECONDS = int(
        os.environ.get("AUTO_PUBLISH_MIN_UPLOAD_INTERVAL_SECONDS", default="3600")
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
    # Weekly recap groups (services/recap_group_service.py): a "weekly_recap"
    # cluster group that is ordered here and handed to vimo-ai, which builds
    # the video itself from the scripts and TTS it already holds. This service
    # never renders. The loop only CREATES the draft group, on RECAP_WEEKLY_WEEKDAY
    # (0 = Monday) at/after RECAP_WEEKLY_HOUR (Asia/Ho_Chi_Minh) for the week just
    # ended; RECAP_AUTO_SEND=true additionally sends it to vimo-ai (off by default:
    # a person reviews the draft first).
    # Inbound webhooks (api/routes_webhooks.py). A source answers 503 until its
    # secret is set. The sender signs `t=<unix>,v1=<hmac>` in X-Webhook-Signature.
    WEBHOOK_VIMO_SECRET = os.environ.get("WEBHOOK_VIMO_SECRET", default="")
    WEBHOOK_MAX_SKEW_SECONDS = int(os.environ.get("WEBHOOK_MAX_SKEW_SECONDS", default="300"))
    RECAP_WEEKLY_ENABLED = os.environ.get(
        "RECAP_WEEKLY_ENABLED", "true"
    ).strip().lower() in {"1", "true", "yes"}
    RECAP_WEEKLY_WEEKDAY = int(os.environ.get("RECAP_WEEKLY_WEEKDAY", default="0"))
    RECAP_WEEKLY_HOUR = int(os.environ.get("RECAP_WEEKLY_HOUR", default="6"))
    RECAP_WEEKLY_CHECK_INTERVAL_SECONDS = int(
        os.environ.get("RECAP_WEEKLY_CHECK_INTERVAL_SECONDS", default="900")
    )
    RECAP_AUTO_SEND = os.environ.get(
        "RECAP_AUTO_SEND", "false"
    ).strip().lower() in {"1", "true", "yes"}
    RECAP_MAX_ITEMS = int(os.environ.get("RECAP_MAX_ITEMS", default="15"))
    RECAP_MAX_PER_CHAPTER = int(os.environ.get("RECAP_MAX_PER_CHAPTER", default="5"))
    RECAP_MAX_MINUTES = int(os.environ.get("RECAP_MAX_MINUTES", default="60"))
    # Trailing sentences vimo-ai drops from each source's last scene (the closing
    # "Quý vị đánh giá thế nào…" question). 0 until vimo-ai ships sentence timings.
    RECAP_DROP_TRAILING_SENTENCES = int(
        os.environ.get("RECAP_DROP_TRAILING_SENTENCES", default="0")
    )
    RECAP_OUTPUT_WIDTH = int(os.environ.get("RECAP_OUTPUT_WIDTH", default="1920"))
    RECAP_OUTPUT_HEIGHT = int(os.environ.get("RECAP_OUTPUT_HEIGHT", default="1080"))
    # Comma-separated. Crime/court stories that name individuals are kept out
    # of the automatic pick by default; a person can still add them by hand.
    RECAP_EXCLUDE_CATEGORIES = os.environ.get("RECAP_EXCLUDE_CATEGORIES", default="")
    RECAP_EXCLUDE_KEYWORDS = os.environ.get(
        "RECAP_EXCLUDE_KEYWORDS",
        default="bắt,khởi tố,truy nã,tạm giữ,sát hại,giết,ma túy,lừa đảo,xét xử,tử vong,tù,bị cáo,bị can",
    )
    # policy/ cycle (new government documents -> briefs, article links,
    # per-document cluster groups, "Chính sách" cluster classification).
    POLICY_WORKER_ENABLED = os.environ.get(
        "POLICY_WORKER_ENABLED", "true"
    ).strip().lower() in {"1", "true", "yes"}
    POLICY_WORKER_INTERVAL_SECONDS = int(
        os.environ.get("POLICY_WORKER_INTERVAL_SECONDS", default="3600")
    )
    # Gov documents as their own "Chính sách" clusters (policy/gov_clusters.py),
    # with news attached, replacing the per-document cluster groups. Off until enabled.
    POLICY_GOV_CLUSTERS_ENABLED = os.environ.get(
        "POLICY_GOV_CLUSTERS_ENABLED", "false"
    ).strip().lower() in {"1", "true", "yes"}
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
    APP_ENV = os.environ.get("APP_ENV", default="production")
    LOG_LEVEL = logging.DEBUG
    LOG_FORMAT = "('%(asctime)s - %(levelname)s - %(message)s')"
    logging.basicConfig(
        level=LOG_LEVEL, format=LOG_FORMAT, handlers=[logging.StreamHandler()]
    )
