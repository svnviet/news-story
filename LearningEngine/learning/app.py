"""uvicorn learning.app:create_app --factory --host 127.0.0.1 --port 8020"""

import os
import secrets
from pathlib import Path

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel, Field

from .kie_client import KieClient, KieError
from .service import LearningService
from .store import Store
from .telemetry import instrument


class LabelIn(BaseModel):
    kind: str
    key: str = Field(max_length=200)
    judgment: str
    reviewer: str = Field(min_length=1, max_length=100)
    type: str = ""
    canonical: str = Field("", max_length=200)
    reviewer_type: str = "HUMAN"


class FactIn(BaseModel):
    cluster_id: str = Field(max_length=200)
    fact_id: str = Field(max_length=200)
    entities: list[dict] = Field(max_length=60)
    reviewer: str = Field(min_length=1, max_length=100)
    reviewer_type: str = "MODEL"


class MentionAnswerIn(BaseModel):
    text: str = Field("", max_length=300)
    type: str | None = Field(None, max_length=40)
    role: str | None = Field(None, max_length=40)
    reviewer: str = Field(min_length=1, max_length=100)
    reviewer_type: str = Field(pattern="^(HUMAN|MODEL)$")  # no default: a model must not pass as a person


class PatternStatusIn(BaseModel):
    status: str = Field(pattern="^(active|disabled|candidate)$")
    reviewer: str = Field(min_length=1, max_length=100)
    reviewer_type: str = Field("HUMAN", pattern="^(HUMAN|MODEL)$")


def create_app(service: LearningService | None = None, key: str | None = None) -> FastAPI:
    key = key if key is not None else os.environ.get("LEARNING_API_KEY", "")
    if not key:
        raise RuntimeError("LEARNING_API_KEY must be set")
    service = service or LearningService(
        KieClient(os.environ.get("KIE_URL", "http://127.0.0.1:8010"), os.environ["KIE_API_KEY"]),
        Store(os.environ["LEARNING_DATABASE_URL"]))

    def authorised(x_learning_key: str = Header("")):
        if not secrets.compare_digest(x_learning_key.encode(), key.encode()):
            raise HTTPException(401, "invalid key")

    app = FastAPI(title="Learning Engine")
    instrument(app)
    guard = [Depends(authorised)]

    @app.exception_handler(KieError)
    def kie_failed(_: Request, exc: KieError):
        refused = exc.status in (404, 409, 422)  # the caller's to fix, not a broken KIE
        return JSONResponse({"detail": str(exc)}, status_code=exc.status if refused else 502)

    @app.get("/healthz")
    def healthz():
        return {"status": "ok"}

    @app.get("/", response_class=HTMLResponse)
    def page():  # holds no data: every call it makes needs the key
        return (Path(__file__).with_name("page.html")).read_text(encoding="utf-8")

    @app.get("/api/queue", dependencies=guard)
    def queue(kind: str = "entity", status: str = "candidate", limit: int = 50, q: str = "", fresh: bool = False):
        return service.queue(kind, status, limit, q, fresh)

    @app.get("/api/facts", dependencies=guard)
    def facts(limit: int = 20, unnamed: bool = True):
        return service.facts(limit, unnamed)

    @app.post("/api/facts", dependencies=guard)
    def annotate_fact(body: FactIn):
        return service.annotate_fact(body.model_dump())

    @app.post("/api/labels", dependencies=guard)
    def label(body: LabelIn):
        return service.label(body.kind, body.key, body.judgment, body.reviewer, body.type, body.canonical,
                             body.reviewer_type)

    @app.get("/api/labels", dependencies=guard)
    def history(limit: int = 100):
        return service.store.labels(max(1, min(limit, 500)))

    @app.get("/api/mentions", dependencies=guard)
    def mention_queue(reviewer_type: str = "HUMAN", limit: int = 50):
        return service.mention_queue(reviewer_type, max(1, min(limit, 500)))

    @app.post("/api/mentions/{mention_id}", dependencies=guard)
    def answer_mention(mention_id: int, body: MentionAnswerIn):
        return service.answer_mention(mention_id, body.text, body.type, body.role, body.reviewer,
                                      body.reviewer_type)

    @app.get("/api/errors", dependencies=guard)
    def error_cases(limit: int = 100):
        return service.error_cases(max(1, min(limit, 500)))

    @app.get("/api/regression", dependencies=guard)
    def regression_set():
        return service.regression_set()

    @app.post("/api/patterns/learn", dependencies=guard)
    def learn_patterns():
        return service.learn_patterns()

    @app.get("/api/patterns", dependencies=guard)
    def patterns(status: str = ""):
        return service.patterns(status)

    @app.post("/api/patterns/{pattern_id}", dependencies=guard)
    def pattern_status(pattern_id: int, body: PatternStatusIn):
        return service.set_pattern_status(pattern_id, body.status, body.reviewer, body.reviewer_type)

    @app.get("/api/comparison", dependencies=guard)
    def comparison():
        return service.latest_comparison()

    @app.post("/api/comparison", dependencies=guard)
    def compare():
        return service.compare()

    @app.get("/api/feedback", dependencies=guard)
    def feedback():
        return service.feedback()

    return app
