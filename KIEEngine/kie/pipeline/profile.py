"""Phase 4: Priority = 100 * (.25 A + .20 S + .20 D + .20 U + .15 E), all in 0..1.
Frequency is not in it: a common but ambiguous phrase still needs work."""

import math


def scores(documents: int, total: int, categories: dict, concepts: int, verified: int, max_documents: int) -> dict:
    share = [c / max(sum(categories.values()), 1) for c in categories.values() if c]
    entropy = -sum(p * math.log(p) for p in share)
    values = {
        "frequency_score": math.log1p(documents) / math.log1p(max(max_documents, 1)),
        "specificity_score": min(1.0, math.log(max(total, 2) / max(documents, 1)) / math.log(max(total, 2))),
        "ambiguity_score": min(1.0, max(concepts - 1, 0) / 2),
        "domain_dependency_score": max(0.0, 1 - entropy / math.log(11)),
        "uncertainty_score": 1.0 if not concepts else 1 - verified / concepts,
        "error_impact_score": math.log1p(documents) / math.log1p(max(max_documents, 1)),
    }
    values["priority_score"] = 100 * (
        0.25 * values["ambiguity_score"] + 0.20 * values["specificity_score"]
        + 0.20 * values["domain_dependency_score"] + 0.20 * values["uncertainty_score"]
        + 0.15 * values["error_impact_score"])
    return {k: round(v, 4) for k, v in values.items()}


def labels(values: dict, concepts: int) -> list[str]:
    found = []
    if values["ambiguity_score"] > 0:
        found.append("AMBIGUOUS")
    if values["domain_dependency_score"] >= 0.4:
        found.append("DOMAIN_SPECIFIC")
    elif values["frequency_score"] >= 0.6:
        found.append("COMMON")
    if not concepts:
        found.append("UNKNOWN")
    return found
