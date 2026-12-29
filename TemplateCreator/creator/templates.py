"""Draft a template from an analysis, check it, and add it to story-api's template folder."""

import re
from pathlib import Path

import yaml

from .analyzer import ROLES

NEEDED = ("hook", "main_event", "key_details", "closing")
LONG_FACTS = 30  # same split as the shipped short-news-45s / long-news


class TemplateError(Exception):
    pass


def categories(directory: Path) -> list[str]:
    return sorted({p.stem for p in (directory / "categories").glob("*.yaml")} | {"chinh-sach"})


def draft(measures: dict, analysis: dict | None) -> str:
    analysis = analysis or {}
    seconds = max(1, round(measures["duration_seconds"]))
    landscape = measures["width"] > measures["height"]
    short = seconds <= 90
    found = {s["role"]: s for s in analysis.get("sections", [])}
    beats = analysis.get("hook") or []
    sections = {}
    for role in ROLES:
        section = found.get(role)
        count = max(1, section["max_items"]) if section else int(role in NEEDED)
        sections[role] = {
            "required": role in ("hook", "main_event", "key_details"),
            "max_items": count,
            "instruction": section["instruction"] if section else "Chỉ dùng khi cụm tin có thông tin này.",
        }
    if beats:
        sections["hook"]["instruction"] += " Theo thứ tự: " + " → ".join(
            f"{b['technique']} (\"{b['sentence_pattern']}\")" for b in beats)
    template = {
        "template_id": analysis.get("template_id") or "new-template",
        "name": analysis.get("name") or "Template mới",
        "format": "youtube_long" if landscape else "youtube_short",
        "duration": {"mode": "content_adaptive", "preferred_seconds": seconds,
                     "min_seconds": round(seconds * 0.85), "max_seconds": round(seconds * 1.15),
                     "enforce": short},
        "article_type": analysis.get("article_type") or ("breaking_news" if short else "standard_report"),
        "sections": sections,
    }
    if landscape:
        template["resolution"] = {"width": 1920, "height": 1080}
    if analysis.get("category"):
        template["use_for"] = {"categories": [analysis["category"]],
                               **({"max_facts": LONG_FACTS - 1} if short else {"min_facts": LONG_FACTS})}
    return yaml.safe_dump(template, allow_unicode=True, sort_keys=False, width=110)


def check(text: str, directory: Path) -> dict:
    """The parsed template, or TemplateError listing everything wrong with it."""
    try:
        template = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise TemplateError(f"YAML không đọc được: {exc}") from exc
    if not isinstance(template, dict):
        raise TemplateError("Template phải là một object YAML")
    errors = []
    template_id = str(template.get("template_id") or "")
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{2,60}", template_id) or template_id == "auto":
        errors.append("template_id: chỉ dùng a-z, 0-9, dấu gạch ngang (3-61 ký tự)")
    elif (directory / f"{template_id}.yaml").exists():
        errors.append(f"template_id '{template_id}' đã tồn tại")
    if not template.get("name"):
        errors.append("thiếu name")
    duration = template.get("duration") or {}
    seconds = [duration.get(k) for k in ("min_seconds", "preferred_seconds", "max_seconds")]
    if not all(isinstance(v, (int, float)) for v in seconds) or not 0 < seconds[0] <= seconds[1] <= seconds[2]:
        errors.append("duration: cần 0 < min_seconds <= preferred_seconds <= max_seconds")
    sections = template.get("sections") or {}
    for role in set(sections) - set(ROLES):
        errors.append(f"section lạ: {role}")
    for role in NEEDED:
        if not (sections.get(role) or {}).get("max_items"):
            errors.append(f"section {role}: cần max_items >= 1")
    for role, section in sections.items():
        if not (section or {}).get("instruction"):
            errors.append(f"section {role}: thiếu instruction")
    if "use_for" in template:
        errors += _clashes(template["use_for"] or {}, directory)
    if errors:
        raise TemplateError("; ".join(errors))
    return template


def _clashes(use_for: dict, directory: Path) -> list[str]:
    """story-api's "auto" raises when two templates of the same specificity match one cluster."""
    errors = []
    for path in sorted(directory.glob("*.yaml")):
        other = (yaml.safe_load(path.read_text(encoding="utf-8")) or {}).get("use_for")
        if other is None:
            continue
        mine, theirs = set(use_for.get("categories") or []), set(other.get("categories") or [])
        if bool(mine) != bool(theirs) or (mine and not mine & theirs):
            continue
        low = max(use_for.get("min_facts", 0), other.get("min_facts", 0))
        high = min(use_for.get("max_facts", 10**9), other.get("max_facts", 10**9))
        if low <= high:
            errors.append(f"use_for trùng với '{path.stem}'; đổi categories/min_facts/max_facts "
                          "hoặc bỏ use_for (chỉ dùng khi gọi đích danh)")
    return errors


def add(text: str, directory: Path) -> Path:
    template = check(text, directory)
    path = directory / f"{template['template_id']}.yaml"
    with path.open("x", encoding="utf-8") as stream:  # never overwrites a template
        stream.write(text if text.endswith("\n") else text + "\n")
    return path
