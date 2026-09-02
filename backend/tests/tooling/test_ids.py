"""Stable test IDs and non-invasive taxonomy inference for historical tests."""

import hashlib
import re

import pytest

_ID = re.compile(
    r"^(?:EV|EE|EL|AE|FG|FR|SA|CI|E2E|REG|DET|DIA|LEGACY)-[A-Z0-9]+(?:-[A-Z0-9]+)*$"
)


def historical_test_id(nodeid: str) -> str:
    digest = hashlib.sha256(nodeid.encode("utf-8")).hexdigest()[:8].upper()
    return f"LEGACY-CORE-{digest}"


def effective_test_id(nodeid: str, explicit_ids: tuple[str, ...] = ()) -> str:
    if len(explicit_ids) > 1:
        raise pytest.UsageError(f"multiple test_id markers on {nodeid}")
    if not explicit_ids:
        return historical_test_id(nodeid)
    base = explicit_ids[0]
    if not isinstance(base, str) or not _ID.fullmatch(base):
        raise pytest.UsageError(f"malformed test_id {base!r} on {nodeid}")
    parameter = (
        nodeid.rpartition("[")[2][:-1] if nodeid.endswith("]") and "[" in nodeid else ""
    )
    if not parameter:
        return base
    suffix = hashlib.sha256(parameter.encode("utf-8")).hexdigest()[:8].upper()
    return f"{base}-{suffix}"


def validate_unique_ids(records: list[tuple[str, str]]) -> None:
    by_id: dict[str, str] = {}
    for nodeid, test_id in records:
        if test_id in by_id:
            raise pytest.UsageError(
                f"duplicate effective test_id {test_id}: {by_id[test_id]} and {nodeid}"
            )
        by_id[test_id] = nodeid


def infer_markers(nodeid: str) -> tuple[str, ...]:
    path = nodeid.split("::", 1)[0]
    lowered = nodeid.casefold()
    level = "layer"
    if "/contract/" in path:
        level = "integration"
    elif path.endswith("fact_relationships/test_relationship_builder.py"):
        level = "integration"
    elif "/integration/" in path:
        # Worker orchestration across several pipeline/* modules, or an API
        # route boundary sitting in front of a service -- doesn't own a
        # single module's invariants, so it's integration, not layer.
        level = "integration"
    elif "/pipeline/" in path or "test_pipeline.py" in path:
        level = "pipeline"
    elif "/diagnostics/" in path or "diagnostic" in lowered:
        level = "diagnostic"
    elif "determin" in lowered or "hash_seed" in lowered:
        level = "determinism"
    elif any(
        token in lowered
        for token in ("regression", "stage5_7b", "geo_alias", "false_positive")
    ):
        level = "regression"

    if "story_assembly" in path:
        stage = "story_assembly"
    elif "entity_linking" in path:
        stage = "entity_linking"
    elif "entity_v2" in path or path.endswith("test_entity_v2.py"):
        stage = "entity_extraction"
    elif "fact_relationship" in path:
        stage = "fact_relationships"
    elif "fact_grounding" in path:
        stage = (
            "action_extraction"
            if any(token in lowered for token in ("action", "coordination", "scope"))
            else "fact_grounding"
        )
    elif "/clustering/" in path:
        stage = "clustering"
    elif "/trending/" in path:
        stage = "trending"
    elif "/facts/" in path:
        stage = "facts"
    elif "/scripting/" in path:
        stage = "scripting"
    elif "/preprocessing/" in path:
        stage = "preprocessing"
    elif "/features/" in path:
        stage = "features"
    elif "/images/" in path:
        stage = "images"
    elif "evidence" in lowered or "article_extraction" in lowered:
        stage = "evidence"
    elif any(token in lowered for token in ("source", "crawler", "rss")):
        stage = "source_snapshot"
    else:
        return (level,)
    return level, stage
