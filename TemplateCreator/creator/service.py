"""One folder per uploaded video: the video and job.json."""

import json
import logging
import os
import shutil
import uuid
from datetime import datetime, timezone
from pathlib import Path

from . import media, templates
from .analyzer import AnalyzerError, ClaudeAnalyzer

logger = logging.getLogger(__name__)
SUFFIXES = (".mp4", ".mov", ".mkv", ".webm", ".m4v")
MAX_BYTES = 500 * 1024 * 1024


class JobError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


class TemplateService:
    def __init__(self, data: Path, template_dir: Path, analyzer=None, analyse_media=media.analyse):
        self.data, self.template_dir = data, template_dir
        self.analyzer = analyzer or ClaudeAnalyzer()
        self.analyse_media = analyse_media

    def upload(self, filename: str, stream) -> dict:
        suffix = Path(filename or "").suffix.lower()
        if suffix not in SUFFIXES:
            raise JobError(f"chỉ nhận {', '.join(SUFFIXES)}")
        job_id = uuid.uuid4().hex[:12]
        folder = self.data / job_id
        folder.mkdir(parents=True)
        size = 0
        with (folder / f"video{suffix}").open("wb") as out:
            while chunk := stream.read(1024 * 1024):
                size += len(chunk)
                if size > MAX_BYTES:
                    break
                out.write(chunk)
        if not size or size > MAX_BYTES:
            shutil.rmtree(folder)
            raise JobError("file rỗng hoặc lớn hơn 500 MB")
        return self._save({"id": job_id, "filename": Path(filename).name, "video": f"video{suffix}",
                           "status": "processing", "created_at": datetime.now(timezone.utc).isoformat()})

    def process(self, job_id: str) -> None:
        job = self.get(job_id)
        folder = self.data / job_id
        try:
            if "measures" not in job:
                job["measures"] = self.analyse_media(folder / job["video"])
                self._save(job)
            job["analysis"], job["analysis_error"] = None, None
            try:
                job["analysis"] = self.analyzer.analyse(
                    job["measures"], templates.categories(self.template_dir))
            except AnalyzerError as exc:
                job["analysis_error"] = str(exc)
            job["draft"] = templates.draft(job["measures"], job["analysis"])
            job["status"] = "review"
        except Exception as exc:  # shown to the reviewer; the job must not stay "processing"
            logger.exception("job %s failed", job_id)
            job["status"], job["error"] = "failed", str(exc)
        self._save(job)

    def jobs(self) -> list[dict]:
        found = [json.loads(p.read_text(encoding="utf-8")) for p in self.data.glob("*/job.json")]
        return [{k: j.get(k) for k in ("id", "filename", "status", "created_at")}
                for j in sorted(found, key=lambda j: j["created_at"], reverse=True)]

    def get(self, job_id: str) -> dict:
        path = self.data / job_id / "job.json"
        if not job_id.isalnum() or not path.is_file():
            raise JobError("không có job này", 404)
        return json.loads(path.read_text(encoding="utf-8"))

    def retry(self, job_id: str) -> dict:
        job = self.get(job_id)
        if job["status"] not in ("review", "failed"):
            raise JobError(f"job đang ở trạng thái {job['status']}", 409)
        job["status"], job["error"] = "processing", None
        return self._save(job)

    def decide(self, job_id: str, text: str | None) -> dict:
        """Add the reviewed template, or reject the job when text is None."""
        job = self.get(job_id)
        if job["status"] != "review":
            raise JobError(f"job đang ở trạng thái {job['status']}", 409)
        if text is None:
            job["status"] = "rejected"
        else:
            try:
                path = templates.add(text, self.template_dir)
            except (templates.TemplateError, FileExistsError) as exc:
                raise JobError(str(exc), 422) from exc
            job["status"], job["draft"], job["added_as"] = "added", text, path.name
        return self._save(job)

    def _save(self, job: dict) -> dict:
        path = self.data / job["id"] / "job.json"
        temporary = path.with_suffix(".tmp")
        temporary.write_text(json.dumps(job, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(temporary, path)
        return job
