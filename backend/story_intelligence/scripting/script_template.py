from pathlib import Path

import yaml

from story_intelligence.exceptions import TemplateNotFound


class ScriptTemplateLoader:
    PROFILE_ALIASES = {
        "multi-source-news": "short-news-v1",
        "single-source-update": "short-news-v1",
        "timeline-news": "short-news-v1",
        "developing-conflict": "short-news-v1",
    }

    def __init__(self, directory: Path | None = None):
        self.directory = directory or Path(__file__).parent / "templates"

    def load(self, template_id: str) -> dict:
        template_id = self.PROFILE_ALIASES.get(template_id, template_id)
        path = self.directory / f"{template_id}.yaml"
        if not path.is_file():
            raise TemplateNotFound(template_id)
        with path.open(encoding="utf-8") as stream:
            return yaml.safe_load(stream)
