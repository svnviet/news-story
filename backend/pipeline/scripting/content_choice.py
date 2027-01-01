from functools import lru_cache
from pathlib import Path

import yaml
from settings.exceptions import TemplateNotFound

AUTO_TEMPLATE_ID = "auto"


@lru_cache(maxsize=1)
def content_rules() -> dict:
    with (Path(__file__).parent / "content_choice.yaml").open(encoding="utf-8") as stream:
        return yaml.safe_load(stream)


class TemplateChooser:
    """Each template says which news it is for in its own `use_for` block, so a new kind of news is a new YAML file.
    A template without `use_for` is only used when a caller names it.

        use_for:
          categories: [phap-luat]  # optional; omitted means any category
          min_facts: 30            # optional
          max_facts: 29            # optional

    A template that names the category beats one for any category."""

    def __init__(self, directory: Path | None = None):
        self.directory = directory or Path(__file__).parent / "templates"

    def choose(self, category_id: str | None, fact_count: int) -> str:
        matches = []
        for path in sorted(self.directory.glob("*.yaml")):
            with path.open(encoding="utf-8") as stream:
                use_for = (yaml.safe_load(stream) or {}).get("use_for")
            if use_for is None:
                continue
            categories = use_for.get("categories")
            if categories and category_id not in categories:
                continue
            if not use_for.get("min_facts", 0) <= fact_count <= use_for.get("max_facts", fact_count):
                continue
            matches.append((bool(categories), path.stem))
        best = [name for specific, name in matches if specific == max(matches)[0]]
        if len(best) != 1:
            raise TemplateNotFound(f"auto: {len(best)} templates for category={category_id} facts={fact_count}: {best}")
        return best[0]


def must_tell_first(facts: list[dict], pool: list[dict], normalize) -> list[dict]:
    """`facts` led by one fact of each must-tell group, taken from the whole `pool`: the outcome often shares no word
    with main_event, so it may not be in `facts` at all."""
    rules = content_rules()
    leading: list[dict] = []
    for markers in rules["must_tell_groups"]:
        for fact in pool:
            sentence = normalize(str(fact.get("sentence") or ""))
            if (
                fact not in leading
                and any(marker in sentence for marker in markers)
                and not any(marker in sentence for marker in rules["back_reference_markers"])
            ):
                leading.append(fact)
                break
    rest = sorted(
        (f for f in facts if f not in leading),
        key=lambda f: any(m in normalize(str(f.get("sentence") or "")) for m in rules["back_reference_markers"]),
    )
    return leading + rest
