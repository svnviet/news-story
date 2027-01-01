"""What waits for a label, and applying one. Every label is also kept as a claim
with its judgment, so it can be audited and nothing rejected is forgotten. A model never overrules a person."""

import re

from psycopg.types.json import Jsonb

KINDS = ("entity", "phrase")
REVIEWERS = ("HUMAN", "MODEL")
TYPES = ("PERSON", "ORGANIZATION", "LOCATION")
STATUS = {"TRUE": "approved", "FALSE": "rejected", "UNCERTAIN": "candidate"}


class ReviewService:
    def __init__(self, db, evaluation):
        self.db, self.evaluation = db, evaluation

    def queue(self, kind: str, status: str = "candidate", limit: int = 50, query: str = "",
              fresh: bool = False) -> list[dict]:
        """``fresh`` leaves out what a model or a person has already looked at."""
        if kind not in KINDS or status not in STATUS.values():
            raise ValueError("unknown kind or status")
        limit, like = max(1, min(limit, 200)), f"%{query}%"
        if kind == "entity":
            return self.db.all(
                "SELECT name AS key, name AS text, type, status, canonical, count AS frequency, examples, source "
                "FROM entities WHERE status = %s AND name ILIKE %s AND (NOT %s OR COALESCE(source, '') "
                "NOT IN ('model', 'human')) ORDER BY count DESC, name LIMIT %s",
                (status, like, fresh, limit))
        return self.db.all(
            """
            SELECT p.id::text AS key, p.canonical_text AS text, p.status, p.frequency, f.priority_score AS priority,
                   ARRAY(SELECT c.sentence_text FROM phrase_contexts c WHERE c.phrase_id = p.id
                         ORDER BY c.context_hash LIMIT 3) AS examples
              FROM phrases p LEFT JOIN phrase_profiles f ON f.phrase_id = p.id
             WHERE p.status = %s AND p.canonical_text ILIKE %s AND (NOT %s OR NOT EXISTS (
                   SELECT 1 FROM knowledge_claims k WHERE k.subject_type = 'phrase' AND k.subject_id = p.id::text))
             ORDER BY f.priority_score DESC NULLS LAST, p.frequency DESC LIMIT %s
            """, (status, like, fresh, limit))

    def label(self, kind: str, key: str, judgment: str, reviewer: str, entity_type: str = "",
              canonical: str = "", reviewer_type: str = "HUMAN") -> dict:
        if kind not in KINDS or judgment not in STATUS or not reviewer or reviewer_type not in REVIEWERS:
            raise ValueError("kind, judgment and reviewer are required")
        if kind == "entity" and entity_type not in TYPES:
            raise ValueError("unknown entity type")
        status, source = STATUS[judgment], reviewer_type.lower()
        claim_id = f"{entity_type}:{key}" if kind == "entity" else key
        if reviewer_type != "HUMAN" and self._settled(kind, key, entity_type, claim_id):
            raise ValueError("already decided by a person or the reference list")
        if kind == "entity":
            canonical = canonical.strip() or None
            row = self.db.one(
                "UPDATE entities SET status = %s, canonical = %s, source = %s WHERE name = %s AND type = %s "
                "RETURNING name AS text",
                (status, None if canonical == key else canonical, source, key, entity_type))
        else:
            row = self.db.one("UPDATE phrases SET status = %s WHERE id = %s RETURNING canonical_text AS text",
                              (status, key))
        if not row:
            raise ValueError("unknown item")
        claim = self.evaluation.claim(kind, claim_id, "IS_VALID", "true", reviewer_type)
        self.evaluation.judge(claim, judgment, reviewer_type, reviewer)
        return {"kind": kind, "text": row["text"], "status": status}

    def entities(self, status: str = "", entity_type: str = "", query: str = "", limit: int = 50,
                 offset: int = 0) -> list[dict]:
        """Read entities for a reviewer, most seen first. Empty filters match everything."""
        if status and status not in STATUS.values() or entity_type and entity_type not in TYPES:
            raise ValueError("unknown status or entity type")
        return self.db.all(
            "SELECT name, type, status, canonical, source, count, examples FROM entities "
            "WHERE (%s = '' OR status = %s) AND (%s = '' OR type = %s) "
            "AND position(lower(%s) in lower(name)) > 0 "
            "ORDER BY count DESC, name, type LIMIT %s OFFSET %s",
            (status, status, entity_type, entity_type, query, max(1, min(limit, 200)), max(0, offset)))

    def entity(self, name: str, entity_type: str) -> dict | None:
        """One entity with every judgment made on it, oldest first. ``None`` when it is unknown."""
        if entity_type not in TYPES:
            raise ValueError("unknown entity type")
        row = self.db.one(
            "SELECT name, type, status, canonical, source, count, examples FROM entities "
            "WHERE name = %s AND type = %s", (name, entity_type))
        if row is None:
            return None
        row["judgments"] = self.db.all(
            "SELECT j.judgment, j.reviewer_type, j.reviewer_id, j.reason, j.created_at "
            "FROM knowledge_judgments j JOIN knowledge_claims k ON k.id = j.claim_id "
            "WHERE k.subject_type = 'entity' AND k.subject_id = %s AND k.predicate = 'IS_VALID' "
            "ORDER BY j.created_at", (f"{entity_type}:{name}",))
        return row

    def _settled(self, kind, key, entity_type, claim_id) -> bool:
        if kind == "entity" and self.db.one(
                "SELECT 1 AS x FROM entities WHERE name = %s AND type = %s AND source IN ('human', 'reference_list')",
                (key, entity_type)):
            return True
        return bool(self.db.one(
            "SELECT 1 AS x FROM knowledge_claims k JOIN knowledge_judgments j ON j.claim_id = k.id "
            "WHERE k.subject_type = %s AND k.subject_id = %s AND k.predicate = 'IS_VALID' "
            "AND j.reviewer_type = 'HUMAN' LIMIT 1", (kind, claim_id)))

    def facts(self, limit: int = 20, unnamed: bool = True) -> list[dict]:
        """Unread facts of the newest clusters; ``unnamed`` keeps those the extractor found nothing in."""
        return self.db.all(
            """
            SELECT d.cluster_id, f->>'fact_id' AS fact_id, f->>'text' AS text, f->'entities' AS entities
              FROM (SELECT cluster_id, facts, updated_at FROM source_documents
                     ORDER BY updated_at DESC NULLS LAST LIMIT 2000) d
             CROSS JOIN LATERAL jsonb_array_elements(d.facts) WITH ORDINALITY AS t(f, n)
             -- a few facts of each cluster, so one long document does not fill the batch
             WHERE t.n <= 4 AND length(f->>'text') >= 60
               AND (NOT %s OR jsonb_array_length(COALESCE(f->'entities', '[]'::jsonb)) = 0)
               AND NOT EXISTS (SELECT 1 FROM fact_annotations a
                                WHERE a.cluster_id = d.cluster_id AND a.fact_id = f->>'fact_id')
             ORDER BY d.updated_at DESC NULLS LAST, d.cluster_id, f->>'fact_id' LIMIT %s
            """, (unnamed, max(1, min(limit, 100))))

    def annotate_fact(self, cluster_id: str, fact_id: str, entities: list[dict], reviewer: str,
                      reviewer_type: str = "MODEL") -> dict:
        """The complete list of names in one fact. A name must be written in the fact."""
        if reviewer_type not in REVIEWERS or not reviewer:
            raise ValueError("reviewer is required")
        row = self.db.one(
            "SELECT f->>'text' AS text FROM source_documents d CROSS JOIN LATERAL jsonb_array_elements(d.facts) f "
            "WHERE d.cluster_id = %s AND f->>'fact_id' = %s LIMIT 1", (cluster_id, fact_id))
        if not row:
            raise ValueError("unknown fact")
        for entity in entities:
            name = entity.get("name") or ""
            if entity.get("type") not in TYPES or not 0 < len(name) <= 120 \
                    or not re.search(rf"(?<!\w){re.escape(name)}(?!\w)", row["text"]):
                raise ValueError(f"not a name written in the fact: {name[:60]}")
        added, kept = 0, []
        for entity in entities:
            name, kind = entity["name"], entity["type"]
            added += self.db.one(
                "INSERT INTO entities (name, type, source, count, examples) VALUES (%s, %s, 'fact', 1, ARRAY[%s]) "
                "ON CONFLICT (name, type) DO NOTHING RETURNING 1 AS x", (name, kind, row["text"][:300])) is not None
            current = self.db.one("SELECT status FROM entities WHERE name = %s AND type = %s", (name, kind))
            if current["status"] == "rejected" and reviewer_type != "HUMAN":
                kept.append(name)  # an earlier verdict stands; report the disagreement
                continue
            try:
                self.label("entity", name, "TRUE", reviewer, kind, entity.get("canonical") or "", reviewer_type)
            except ValueError:
                kept.append(name)
        self.db.execute(
            "INSERT INTO fact_annotations (cluster_id, fact_id, text, entities, reviewer, reviewer_type) "
            "VALUES (%s, %s, %s, %s, %s, %s) ON CONFLICT (cluster_id, fact_id) DO NOTHING",
            (cluster_id, fact_id, row["text"], Jsonb(entities), reviewer, reviewer_type))
        return {"names": len(entities), "new": added, "kept_earlier_verdict": kept}
