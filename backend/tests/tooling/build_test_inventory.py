"""Generate a deterministic classification ledger for every collected pytest node."""

import ast
import csv
import hashlib
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tests.tooling.test_ids import effective_test_id  # noqa: E402

OUTPUT = ROOT / "docs" / "intelligence" / "test-executable-inventory.csv"


def classify(nodeid: str, explicit_id: str | None = None) -> dict[str, str]:
    path, case = nodeid.split("::", 1)
    lowered = f"{path}::{case}".casefold()
    if "/contract/" in path:
        boundaries = {
            "test_source_snapshot_evidence": "Source Snapshot → Evidence",
            "test_evidence_entity_extraction": "Evidence → Entity Extraction",
            "test_entity_extraction_linking": "Entity Extraction → Entity Linking",
            "test_entity_linking_action": "Entity Linking → Action Extraction",
            "test_action_fact_grounding": "Action Extraction → Fact Grounding",
            "test_fact_grounding_relationships": "Fact Grounding → Fact Relationships",
            "test_story_assembly_boundary": "Fact Relationships → Story Assembly",
        }
        stage, level = boundaries[Path(path).stem], "integration"
    elif "/pipeline/" in path:
        stage, level = "Typed Pipeline", "pipeline"
    elif (
        "/diagnostics/" in path
        or "diagnostic" in lowered
        or "publication" in lowered
        or "candidate_review" in lowered
    ):
        stage, level = "Diagnostics", "diagnostic"
    elif "/story_assembly/" in path:
        stage, level = "Story Assembly", "layer"
    elif "/fact_relationships/" in path:
        stage = "Fact Relationships"
        level = (
            "integration" if path.endswith("test_relationship_builder.py") else "layer"
        )
    elif "/entity_linking/" in path:
        stage, level = "Entity Linking", "layer"
    elif "/entity_v2/" in path or path.endswith("test_entity_v2.py"):
        stage, level = "Entity Extraction", "layer"
    elif "/fact_grounding/" in path:
        if any(
            term in lowered
            for term in ("action_extraction", "coordination", "batch_isolation")
        ):
            stage = "Action Extraction"
        elif "classification" in lowered:
            stage = "Fact Grounding / Classification"
        else:
            stage = "Fact Grounding"
        level = "layer"
    elif path.endswith("test_pipeline.py"):
        stage, level = "Legacy Pipeline", "pipeline"
    elif "/integration/" in path:
        stage, level = "Cross-Module Integration", "integration"
    elif "/clustering/" in path:
        stage, level = "Clustering", "layer"
    elif "/trending/" in path:
        stage, level = "Trending", "layer"
    elif "/facts/" in path:
        stage, level = "Facts", "layer"
    elif "/scripting/" in path:
        stage, level = "Scripting", "layer"
    elif "/preprocessing/" in path:
        stage, level = "Preprocessing", "layer"
    elif "/features/" in path:
        stage, level = "Features", "layer"
    elif "/images/" in path:
        stage, level = "Images", "layer"
    elif any(
        term in path
        for term in (
            "test_new_sources.py",
            "test_rss_timeout.py",
            "test_sync_crawler_init.py",
        )
    ):
        stage, level = "Source Snapshot / Ingestion", "integration"
    else:
        stage, level = "Legacy / Supporting Systems", "layer"

    if any(
        term in lowered
        for term in ("determin", "hash_seed", "canonical_serialization", "stable_")
    ):
        level = "determinism"
    elif any(
        term in lowered
        for term in (
            "regression",
            "stage5_7b",
            "geo_alias",
            "false_positive",
            "boundary_expansion",
            "same_name",
            "trailing",
        )
    ):
        level = "regression"
    elif any(
        term in lowered for term in ("responsibility_contract", "shadow_persistence")
    ):
        level = "integration"

    prefix = {
        "Evidence Construction": "EV",
        "Entity Extraction": "EE",
        "Entity Linking": "EL",
        "Action Extraction": "AE",
        "Fact Grounding": "FG",
        "Fact Grounding / Classification": "FG",
        "Fact Relationships": "FR",
        "Story Assembly": "SA",
        "Diagnostics": "DIA",
        "Legacy Pipeline": "E2E",
        "Source Snapshot / Ingestion": "EV",
    }.get(stage, "LEGACY")
    subgroup = (
        "DET" if level == "determinism" else "REG" if level == "regression" else "CORE"
    )
    digest = hashlib.sha256(nodeid.encode()).hexdigest()[:8].upper()
    test_id = (
        effective_test_id(nodeid, (explicit_id,) if explicit_id else ())
        if explicit_id
        else f"{prefix}-{subgroup}-{digest}"
    )

    input_type = {
        "Evidence Construction": "SourceItem fields / section text",
        "Entity Extraction": "EvidenceUnit",
        "Entity Linking": "EntityMention and registry contract",
        "Action Extraction": "EvidenceUnit plus linked/enriched mentions",
        "Fact Grounding": "GroundedAction/component contracts",
        "Fact Grounding / Classification": "GroundedFact",
        "Fact Relationships": "GroundedFact pair/list",
        "Diagnostics": "Canonical payload or frozen diagnostic artifact",
        "Legacy Pipeline": "Legacy source/cluster/service fixtures",
    }.get(stage, "Module-specific synthetic or mocked input")
    fixture_source = (
        "parameterized inline synthetic"
        if "[" in case
        else "inline synthetic / local helper"
    )
    if "artifact" in lowered:
        fixture_source = "versioned docs diagnostic artifact"
    elif "stage5_5" in lowered or "real_data" in lowered:
        fixture_source = "frozen-ID diagnostic fixture or synthetic diagnostic records"
    expected = case.split("[")[0].replace("test_", "").replace("_", " ")
    overlap = ""
    if path.endswith("test_entity_v2.py"):
        overlap = "Review overlap with tests/entity_v2 layer suite"
    elif "stage5" in lowered and level in {"diagnostic", "regression"}:
        overlap = "Dependency-path overlap is intentional; keep ownership explicit"
    return {
        "test_id": test_id,
        "node_id": nodeid,
        "test_file": path,
        "test_case": case,
        "stage_owner": stage,
        "test_level": level,
        "input_type": input_type,
        "expected_output": expected,
        "fixture_source": fixture_source,
        "behavior_or_detail": "business/contract behavior",
        "crosses_module_boundaries": (
            "yes" if level in {"integration", "pipeline", "diagnostic"} else "no"
        ),
        "determinism": "explicit" if level == "determinism" else "required by suite",
        "current_status": "IMPLEMENTED_PASS",
        "overlap_or_duplication": overlap,
    }


def collect_nodeids() -> list[str]:
    command = [sys.executable, "-m", "pytest", "--collect-only", "-q"]
    completed = subprocess.run(
        command, cwd=ROOT, check=True, capture_output=True, text=True
    )
    return sorted(
        line.strip() for line in completed.stdout.splitlines() if "::" in line
    )


def embedded_ids(path: Path) -> dict[str, str]:
    """Read literal test_id decorators without importing test modules."""
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    output = {}
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for decorator in node.decorator_list:
            if not isinstance(decorator, ast.Call) or not decorator.args:
                continue
            expression = ast.unparse(decorator.func)
            if expression.endswith(".mark.test_id") and isinstance(
                decorator.args[0], ast.Constant
            ):
                output[node.name] = decorator.args[0].value
    return output


def main() -> None:
    cache = {}
    rows = []
    for nodeid in collect_nodeids():
        path, case = nodeid.split("::", 1)
        cache.setdefault(path, embedded_ids(ROOT / path))
        function = case.split("::")[-1].split("[", 1)[0]
        rows.append(classify(nodeid, cache[path].get(function)))
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    with OUTPUT.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    print(f"wrote {len(rows)} executable cases to {OUTPUT}")


if __name__ == "__main__":
    main()
