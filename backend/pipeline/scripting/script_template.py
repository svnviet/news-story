from pathlib import Path

import yaml
from settings.exceptions import TemplateNotFound


class ScriptTemplateLoader:
    PROFILE_ALIASES = {
        "multi-source-news": "short-news",
        "single-source-update": "short-news",
        "timeline-news": "short-news",
        "developing-conflict": "short-news",
    }

    def __init__(self, directory: Path | None = None):
        self.directory = directory or Path(__file__).parent / "templates"

    def load(self, template_id: str, category_id: str | None = None) -> dict:
        template_id = self.PROFILE_ALIASES.get(template_id, template_id)
        path = self.directory / f"{template_id}.yaml"
        if not path.is_file():
            raise TemplateNotFound(template_id)
        with path.open(encoding="utf-8") as stream:
            template = yaml.safe_load(stream)
        overlay_path = (
            self.directory / "categories" / f"{category_id}.yaml"
            if category_id
            else None
        )
        if overlay_path and overlay_path.is_file():
            with overlay_path.open(encoding="utf-8") as stream:
                overlay = yaml.safe_load(stream) or {}
            # Per-key merge within each overridden section: an overlay that
            # defines key_details.instruction only overrides `instruction`,
            # `required`/`max_items` still come from the base template. hook/
            # closing/main_event/timeline are the shared base and never
            # appear in an overlay file -- nothing stops one from defining
            # them, but by convention overlays only cover
            # key_details/explanation (see category_id boundary note:
            # category_id comes from a different service and is often
            # missing/wrong, so this must degrade to the base template
            # silently, which a missing or section-less overlay file already
            # does for free).
            for section_name, section_overlay in (
                overlay.get("sections") or {}
            ).items():
                template["sections"][section_name] = {
                    **template["sections"].get(section_name, {}),
                    **section_overlay,
                }
        return template
