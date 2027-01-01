"""uvicorn creator.app:create_app --factory --env-file .env --host 127.0.0.1 --port 8030"""

import os
import secrets
from pathlib import Path

from fastapi import BackgroundTasks, Depends, FastAPI, File, Header, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel, Field

from .service import JobError, TemplateService

ROOT = Path(__file__).resolve().parents[1]


class TemplateIn(BaseModel):
    yaml: str = Field(min_length=1, max_length=100_000)


def create_app(service: TemplateService | None = None, key: str | None = None) -> FastAPI:
    key = key if key is not None else os.environ.get("TEMPLATE_CREATOR_API_KEY", "")
    if not key:
        raise RuntimeError("TEMPLATE_CREATOR_API_KEY must be set")
    service = service or TemplateService(
        ROOT / "data",
        Path(os.environ.get("TEMPLATE_DIR") or ROOT.parent / "backend/pipeline/scripting/templates"))

    def authorised(x_creator_key: str = Header("")):
        if not secrets.compare_digest(x_creator_key.encode(), key.encode()):
            raise HTTPException(401, "invalid key")

    app = FastAPI(title="Template Creator")
    guard = [Depends(authorised)]

    @app.exception_handler(JobError)
    def job_failed(_: Request, exc: JobError):
        return JSONResponse({"detail": str(exc)}, status_code=exc.status)

    @app.get("/healthz")
    def healthz():
        return {"status": "ok"}

    @app.get("/", response_class=HTMLResponse)
    def page():  # holds no data: every call it makes needs the key
        return (Path(__file__).parent / "page.html").read_text(encoding="utf-8")

    @app.post("/api/jobs", dependencies=guard)
    def upload(background: BackgroundTasks, video: UploadFile = File()):
        job = service.upload(video.filename, video.file)
        background.add_task(service.process, job["id"])
        return job

    @app.get("/api/jobs", dependencies=guard)
    def jobs():
        return service.jobs()

    @app.get("/api/jobs/{job_id}", dependencies=guard)
    def job(job_id: str):
        return service.get(job_id)

    @app.post("/api/jobs/{job_id}/retry", dependencies=guard)
    def retry(job_id: str, background: BackgroundTasks):
        job = service.retry(job_id)
        background.add_task(service.process, job_id)
        return job

    @app.post("/api/jobs/{job_id}/add", dependencies=guard)
    def add(job_id: str, body: TemplateIn):
        return service.decide(job_id, body.yaml)

    @app.post("/api/jobs/{job_id}/reject", dependencies=guard)
    def reject(job_id: str):
        return service.decide(job_id, None)

    return app
