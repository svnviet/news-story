import json
from pathlib import Path

import pytest

FIXTURES = Path(__file__).parent


@pytest.mark.test_id("REG-CATALOG-001")
def test_vietnamese_fixture_bundles_have_complete_risk_shapes():
    payload = json.loads(
        (FIXTURES / "vietnamese_cases.json").read_text(encoding="utf-8")
    )
    assert payload["review_status"] == "REVIEWED"
    required = {"positive", "near_positive", "negative", "ambiguous", "missing_anchor"}
    assert len(payload["bundles"]) == 6
    assert all(required <= bundle.keys() for bundle in payload["bundles"])
    categories = {
        category for bundle in payload["bundles"] for category in bundle["categories"]
    }
    assert {
        "unicode_nfc_nfd",
        "passive",
        "currency",
        "route",
        "cross_sentence",
    } <= categories


@pytest.mark.test_id("REG-CATALOG-002")
def test_permanent_regression_ledger_is_owned_and_points_to_executable_files():
    payload = json.loads((FIXTURES / "regressions.json").read_text(encoding="utf-8"))
    # REG-FR-AMOUNT-001, SA-REGRESSION-001-A..G, and REG-EL-PERSON-001 were
    # removed along with fact_relationships/, story_assembly/, and
    # entity_linking/ (see planning/facts-llm-migration.md) -- the code they
    # guarded against regressing no longer exists.
    expected = {
        "REG-GEO-ALIAS-001",
        "REG-DET-SET-001",
        "REG-EE-NESTED-001",
        "REG-EE-SPAN-001",
        "REG-EE-PUNCT-001",
        "REG-EE-CONNECTOR-001",
        "REG-EV-DUPLICATE-001",
    }
    assert {item["regression_id"] for item in payload["records"]} == expected
    root = FIXTURES.parents[2]
    assert all((root / item["test"]).is_file() for item in payload["records"])
    assert all(item["permanent"] and item["owner"] for item in payload["records"])
