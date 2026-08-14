"""story_intelligence's HTTP service. Runs via:

    uvicorn story_intelligence.api.app:app --host 127.0.0.1 --port 8001

Uses BSON extended JSON for responses so ObjectId/datetime fields survive
the round trip intact -- app.py's client decodes with bson.json_util.loads,
so templates that call e.g. run.started_at.strftime(...) keep working
unchanged, same as when story_intelligence was called in-process.
"""

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware

from story_intelligence.exceptions import StoryIntelligenceError
from story_intelligence.settings import Config
from story_intelligence.settings.db import get_db
from story_intelligence import StoryPipeline

from . import create_router
from .responses import MongoJSONResponse
from .routes_dashboard import create_dashboard_router
from .routes_video import create_video_router

config = Config()


def verify_token(x_story_api_token: str = Header(default="")):
    if config.STORY_API_TOKEN and x_story_api_token != config.STORY_API_TOKEN:
        raise HTTPException(401, "Invalid or missing X-Story-Api-Token")


db = get_db("core")
pipeline = StoryPipeline(db)

app = FastAPI(title="story_intelligence", default_response_class=MongoJSONResponse)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"] if config.STORY_API_CORS_ORIGINS == "*" else config.STORY_API_CORS_ORIGINS.split(","),
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(StoryIntelligenceError)
def handle_not_found(request: Request, exc: StoryIntelligenceError):
    # Every StoryIntelligenceError subclass raised today (ClusterNotFound,
    # SourceItemNotFound, TemplateNotFound) represents a missing resource --
    # without this handler, e.g. an invalid template_id on generate-script
    # (routes_fact_sheets.py) surfaces as an unhandled 500 instead of a 404.
    return MongoJSONResponse({"detail": str(exc) or type(exc).__name__}, status_code=404)


app.include_router(create_router(pipeline), dependencies=[Depends(verify_token)])
app.include_router(create_dashboard_router(pipeline), dependencies=[Depends(verify_token)])
app.include_router(create_video_router(pipeline, db), dependencies=[Depends(verify_token)])


@app.get("/healthz")
def healthz():
    return {"ok": True}
