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
        return JSONResponse({"detail": str(exc)}, status_code=502)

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
