"""story_intelligence's HTTP service. Runs via:

    uvicorn api.app:app --host 127.0.0.1 --port 8001

Uses BSON extended JSON for responses so ObjectId/datetime fields survive
the round trip intact -- app.py's client decodes with bson.json_util.loads,
so templates that call e.g. run.started_at.strftime(...) keep working
unchanged, same as when story_intelligence was called in-process.
"""

import asyncio
import logging
import os
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from svn_obskit.middleware.fastapi import ObservabilityMiddleware
from pipeline.entity import context_rules
from repositories.context_rule_repository import ContextRuleRepository
from repositories.entity_dictionary_repository import EntityDictionaryRepository
from repositories.script_outline_case_repository import ScriptOutlineCaseRepository
from repositories.video_job_repository import VideoJobRepository
from services import knowledge_bridge, otel_logs
from services.export_service import ExportService
from services.observability import telemetry
from services.video_workflow_tracer import VideoWorkflowTracer
from services.auto_publish_worker_loop import run_auto_publish_worker_forever
from services.background_task_supervisor import run_supervised
from services.football_publish_worker_loop import run_football_publish_worker_forever
from services.google_trends_worker_loop import run_google_trends_worker_forever
from services.group_proposal_worker_loop import run_group_proposal_worker_forever
from services.policy_worker_loop import run_policy_worker_forever
from services.recap_weekly_loop import run_recap_weekly_forever
from services.story_api_services import StoryApiServices
from services.story_pipeline_worker_loop import run_story_pipeline_worker_forever
from services.vimo_webhook_handlers import VimoWebhookHandlers
from services.webhook_dispatcher import WebhookDispatcher
from services.video_publish_service import VideoPublishService
from settings import Config
from settings.db import get_db
from settings.exceptions import StoryIntelligenceError

from . import create_router
from .auth import verify_token
from .responses import MongoJSONResponse
from .routes_auto_publish import create_auto_publish_router
from .routes_case_dossiers import create_case_dossiers_router
from .routes_cluster_categories import create_cluster_categories_router
from .routes_cluster_groups import create_cluster_groups_router
from .routes_curation import create_curation_router
from .routes_export import create_export_router
from .routes_dashboard import create_dashboard_router
from .routes_football import create_football_router
from .routes_system_stats import create_system_stats_router
from .routes_traffic_stats import create_traffic_stats_router
from .routes_google_trends import create_google_trends_router
from .routes_recap_groups import create_recap_groups_router
from .routes_verification import create_verification_router
from .routes_video import create_video_router
from .routes_webhooks import create_webhooks_router

config = Config()


db = get_db("core")
story_services = StoryApiServices(db)
knowledge_bridge.connect(EntityDictionaryRepository(get_db("core")))
context_rules.configure(ContextRuleRepository(get_db("core")).load,
                        ContextRuleRepository(get_db("core")).observe)
story_services.clustering_feedback.ensure_indexes()
ScriptOutlineCaseRepository(get_db("ml")).ensure_indexes()


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Before any telemetry.worker(): the SDK only heartbeats workers created
    # after initialize(). No-op until OBSKIT_PLATFORM_URL/OBSKIT_API_KEY are set.
    telemetry.initialize()
    # After initialize(): the SDK reconfigures root logging there. Inert
    # without OTEL_EXPORTER_OTLP_ENDPOINT.
    otlp_logs = otel_logs.setup()
    VideoJobRepository.add_listener(VideoWorkflowTracer().on_event)
    # A job left GENERATING/UPLOADING when this process last exited has no
    # poller left watching it -- the in-process background thread that
    # would carry it to a terminal state dies with the process, so it just
    # sits there indefinitely otherwise (observed: a story-api restart
    # mid-render orphaned a job for hours until someone noticed the video
    # never showed up). Re-attach a poller for anything still in flight.
    VideoPublishService(story_services, db).resume_pending()

    # Runs Story Intelligence's pipeline stages (feature extraction ->
    # clustering -> verification -> context) on an interval, in-process --
    # replaces the standalone story-pipeline container. See
    # services/story_pipeline_worker_loop.py.
    telemetry.worker("story-pipeline")
    task = asyncio.create_task(
        run_supervised(
            "story-pipeline",
            lambda: run_story_pipeline_worker_forever(
                db,
                config.STORY_PIPELINE_INTERVAL_SECONDS,
                facts_service=story_services.facts,
                wakeup=story_services.pipeline_worker_wakeup,
                gov_clusters=config.POLICY_GOV_CLUSTERS_ENABLED,
            ),
        )
    )
    # Autonomous video publisher (pipeline/auto_publish/) -- runs whenever
    # this process runs, same as the pipeline loop above. Enabling/disabling
    # individual schedules is entirely a settings-page concern
    # (auto_publish_schedules[].enabled): the loop itself is always ticking,
    # it just finds nothing to do when every schedule is disabled. See
    # services/auto_publish_worker_loop.py.
    telemetry.worker("auto-publish")
    telemetry.worker("video-reconcile")  # runs inside the auto-publish loop
    telemetry.worker("recap-reconcile")  # likewise: recap compositions in flight
    auto_publish_task = asyncio.create_task(
        run_supervised(
            "auto-publish",
            lambda: run_auto_publish_worker_forever(
                story_services,
                db,
                config.AUTO_PUBLISH_INTERVAL_SECONDS,
                wakeup=story_services.auto_publish_wakeup,
            ),
        )
    )
    # Uploads news-nlp-sports' finished videos (pipeline/football_publish/).
    # Idle until an enabled schedule with source "football" names a channel.
    telemetry.worker("football-publish")
    football_publish_task = asyncio.create_task(
        run_supervised(
            "football-publish",
            lambda: run_football_publish_worker_forever(story_services, db, config),
        )
    )
    google_trends_task = None
    if config.GOOGLE_TRENDS_ENABLED:
        telemetry.worker("google-trends")
        google_trends_task = asyncio.create_task(
            run_supervised(
                "google-trends",
                lambda: run_google_trends_worker_forever(
                    story_services.google_trends,
                    config.GOOGLE_TRENDS_INTERVAL_SECONDS,
                ),
            )
        )
    # Keeps cluster_groups (pipeline/grouping/) proposed/resolved/
    # reconciled on its own -- see pipeline/grouping/worker.py's own
    # docstring. Same always-on model as the two tasks above; nothing
    # disables it today (no settings-page toggle exists yet, unlike
    # auto-publish's per-schedule enabled flag).
    telemetry.worker("group-proposal")
    group_proposal_task = asyncio.create_task(
        run_supervised(
            "group-proposal",
            lambda: run_group_proposal_worker_forever(
                story_services, config.GROUP_PROPOSAL_INTERVAL_SECONDS
            ),
        )
    )
    # policy/ is a self-contained context (see policy/__init__.py); this loop
    # is its only scheduler. Disable with POLICY_WORKER_ENABLED=false.
    policy_task = None
    if config.POLICY_WORKER_ENABLED:
        telemetry.worker("policy")
        policy_task = asyncio.create_task(
            run_supervised(
                "policy",
                lambda: run_policy_worker_forever(
                    db,
                    config.POLICY_WORKER_INTERVAL_SECONDS,
                    gov_clusters=config.POLICY_GOV_CLUSTERS_ENABLED,
                ),
            )
        )
    # Creates the weekly recap draft (recap_groups) once the week has ended;
    # vimo-ai builds the video, this service never does. Disable with
    # RECAP_WEEKLY_ENABLED=false.
    recap_task = None
    if config.RECAP_WEEKLY_ENABLED:
        telemetry.worker("recap-weekly")
        recap_task = asyncio.create_task(
            run_supervised(
                "recap-weekly",
                lambda: run_recap_weekly_forever(story_services.recap_groups, config),
            )
        )
    yield
    VideoJobRepository.clear_listeners()
    telemetry.shutdown()  # intentional stop, not a crash
    if otlp_logs is not None:
        try:
            otlp_logs.shutdown()  # flush the last batch
        except Exception:
            pass
    task.cancel()
    if policy_task:
        policy_task.cancel()
    auto_publish_task.cancel()
    if football_publish_task:
        football_publish_task.cancel()
    if google_trends_task:
        google_trends_task.cancel()
    group_proposal_task.cancel()
    if recap_task:
        recap_task.cancel()


# redirect_slashes=False: the default redirect replies with a Location
# header built from request.url, which has no idea nginx strips a
# /story-api/ prefix before proxying here -- a client that ends up with an
# empty path param (e.g. removeMembership(id, '')) got redirected to a URL
# missing that prefix, which nginx then routed to a completely different
# service, returning an HTML error page the frontend couldn't parse as
# JSON. Without the redirect, an unmatched path just 404s directly from
# this app instead.
app = FastAPI(
    title="story_intelligence",
    default_response_class=MongoJSONResponse,
    lifespan=lifespan,
    redirect_slashes=False,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=(
        ["*"]
        if config.STORY_API_CORS_ORIGINS == "*"
        else config.STORY_API_CORS_ORIGINS.split(",")
    ),
    allow_methods=["*"],
    allow_headers=["*"],
)
app.add_middleware(ObservabilityMiddleware, service_name="story-intelligence")
telemetry.mount_metrics(app)


@app.exception_handler(StoryIntelligenceError)
def handle_not_found(request: Request, exc: StoryIntelligenceError):
    # Every StoryIntelligenceError subclass raised today (ClusterNotFound,
    # SourceItemNotFound, TemplateNotFound) represents a missing resource --
    # without this handler, e.g. an invalid template_id on generate-script
    # (routes_fact_sheets.py) surfaces as an unhandled 500 instead of a 404.
    return MongoJSONResponse(
        {"detail": str(exc) or type(exc).__name__}, status_code=404
    )


@app.exception_handler(Exception)
def handle_unexpected_error(request: Request, exc: Exception):
    # Without a catch-all handler, an unhandled exception propagates past
    # CORSMiddleware entirely and Starlette's own default
    # 500 response carries no CORS headers -- the browser then blocks it as
    # a cross-origin failure, and fetch() throws, so the frontend shows a
    # misleading "cannot connect to the API" instead of the real error.
    #
    # Registering a handler for `Exception` (as opposed to a specific
    # subclass like StoryIntelligenceError below) does NOT route the
    # response back through CORSMiddleware: Starlette's
    # build_middleware_stack() special-cases handlers for `Exception`/500,
    # wiring them into ServerErrorMiddleware, which sits OUTSIDE all user
    # middleware (including CORSMiddleware) in the stack. So this response
    # needs its CORS header set by hand.
    logging.getLogger(__name__).exception(
        "Unhandled error in %s %s", request.method, request.url.path
    )
    response = MongoJSONResponse(
        {"detail": str(exc) or type(exc).__name__}, status_code=500
    )
    origin = request.headers.get("origin")
    if config.STORY_API_CORS_ORIGINS == "*":
        response.headers["Access-Control-Allow-Origin"] = "*"
    elif origin and origin in config.STORY_API_CORS_ORIGINS.split(","):
        response.headers["Access-Control-Allow-Origin"] = origin
        response.headers["Vary"] = "Origin"
    return response


app.include_router(create_router(story_services), dependencies=[Depends(verify_token)])
app.include_router(
    create_dashboard_router(story_services), dependencies=[Depends(verify_token)]
)
app.include_router(
    create_system_stats_router(db), dependencies=[Depends(verify_token)]
)
app.include_router(
    create_traffic_stats_router(db), dependencies=[Depends(verify_token)]
)
app.include_router(
    create_cluster_categories_router(db), dependencies=[Depends(verify_token)]
)
app.include_router(
    create_football_router(story_services), dependencies=[Depends(verify_token)]
)
app.include_router(
    create_verification_router(story_services), dependencies=[Depends(verify_token)]
)
app.include_router(
    create_cluster_groups_router(story_services), dependencies=[Depends(verify_token)]
)
app.include_router(
    create_case_dossiers_router(story_services.case_dossiers),
    dependencies=[Depends(verify_token)],
)
app.include_router(
    create_video_router(story_services, db), dependencies=[Depends(verify_token)]
)
app.include_router(
    create_curation_router(story_services.curation), dependencies=[Depends(verify_token)]
)
export_service = ExportService(db)
export_service.ensure_indexes()
app.include_router(
    create_export_router(export_service), dependencies=[Depends(verify_token)]
)
app.include_router(
    create_auto_publish_router(db, wakeup=story_services.auto_publish_wakeup),
    dependencies=[Depends(verify_token)],
)
# Inbound webhooks (vimo-ai today; other sources register on the same dispatcher).
# Deliberately NOT behind verify_token: the sender signs with its own HMAC secret.
webhook_dispatcher = WebhookDispatcher()
VimoWebhookHandlers(
    story_services.recap_groups,
    story_services.video_jobs,
    VideoPublishService(story_services, db),
).register(webhook_dispatcher, "vimo")
app.include_router(
    create_webhooks_router(
        webhook_dispatcher,
        {"vimo": config.WEBHOOK_VIMO_SECRET},
        max_skew_seconds=config.WEBHOOK_MAX_SKEW_SECONDS,
    )
)
app.include_router(
    create_recap_groups_router(
        story_services.recap_groups,
        story_services.vimo_client,
        link_secret=config.STORY_API_TOKEN,
    ),
    dependencies=[Depends(verify_token)],
)
app.include_router(
    create_google_trends_router(story_services.google_trends),
    dependencies=[Depends(verify_token)],
)


@app.get("/healthz")
def healthz():
    return {"ok": True}


@app.get("/health")
def health():
    """OBS probes this (see .claude/skills/obs-integration). Same liveness as
    /healthz in the OBS shape; process-level cpu/memory need psutil, so
    `system` is only filled when it is installed."""
    body = {"status": "ok", "system": {}}
    try:
        import psutil

        body["system"] = {
            "cpu_percent": psutil.cpu_percent(interval=None),
            "memory_percent": psutil.virtual_memory().percent,
            "disk_percent": psutil.disk_usage(os.path.abspath(os.sep)).percent,
        }
    except Exception:
        pass
    return body
