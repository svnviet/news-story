"""Literal-type status/level vocabularies used across story_intelligence.

Plain `Literal` aliases (not `enum.Enum`) so they serialize as plain strings
through pydantic and Mongo without an extra `.value` step anywhere.
"""

from typing import Literal

ClusterStatus = Literal["developing", "active", "closed", "merged"]
ClusterAction = Literal["created", "joined", "review_required"]
AssignmentMethod = Literal["tfidf-rule-v1"]
AssignmentStatus = Literal["automatic", "review_required", "manual"]
TrendLevel = Literal["normal", "rising", "trending", "hot", "breaking"]
FactStatus = Literal["confirmed", "single_source", "conflicting", "unknown"]
FactSheetStatus = Literal["draft", "review", "approved", "superseded"]
ScriptStatus = Literal["draft", "needs_review", "needs_rewrite", "insufficient_data", "approved", "rendered"]
