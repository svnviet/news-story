"""On a host that also holds the backend: take the read token from backend/.env
without printing it, then run the story-api sync."""

import os
import runpy
import sys
from pathlib import Path

root = Path(__file__).resolve().parents[3]


def _value(path: Path, name: str) -> str:
    for line in path.read_text(encoding="utf-8").splitlines():
        key, _, value = line.partition("=")
        if key.strip() == name:
            return value.strip().strip('"').strip("'")
    return ""


os.environ.setdefault("STORY_API_TOKEN", _value(root / "backend" / ".env", "STORY_API_READ_TOKEN")
                      or _value(root / "backend" / ".env", "STORY_API_TOKEN"))
os.environ.setdefault("KIE_DATABASE_URL", _value(root / "KIEEngine" / ".env", "KIE_DATABASE_URL"))
sys.argv[0] = "story_api"
runpy.run_module("kie.pipeline.story_api", run_name="__main__")
