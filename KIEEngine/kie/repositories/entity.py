_COLUMNS = "name, type, status, canonical, source, count, found_by, examples"


class EntityRepository:
    """The entity registry."""

    def __init__(self, db):
        self.db = db

    def get(self, name: str, kind: str | None = None) -> list[dict]:
        if kind:
            return self.db.all(f"SELECT {_COLUMNS} FROM entities WHERE name = %s AND type = %s", (name, kind))
        return self.db.all(f"SELECT {_COLUMNS} FROM entities WHERE name = %s", (name,))

    def approved(self) -> list[dict]:
        return self.db.all("SELECT name, type, canonical FROM entities WHERE status = 'approved'")

    def aliases(self, canonical: str, kind: str) -> list[str]:
        rows = self.db.all(
            "SELECT name FROM entities WHERE canonical = %s AND type = %s AND status = 'approved'",
            (canonical, kind))
        return sorted(row["name"] for row in rows)

    def reviewed(self) -> list[dict]:
        return self.db.all("SELECT name, type, canonical, status FROM entities "
                           "WHERE status IN ('approved', 'rejected')")

    def common(self, seen: int) -> list[str]:
        """Names of people and organisations seen more often than ``seen``."""
        return [row["name"] for row in self.db.all(
            "SELECT DISTINCT name FROM entities WHERE type IN ('PERSON', 'ORGANIZATION') AND count > %s", (seen,))]

    def observe(self, name: str, kind: str, seen: int, examples: list[str], source: str) -> None:
        """Count sightings; keep the three latest contexts. A spelling that differs only in case or
        spacing counts toward the object already held, so the most seen names rise to the top."""
        held = self.db.one(
            "SELECT name FROM entities WHERE type = %s AND lower(regexp_replace(trim(name), '\\s+', ' ', 'g')) = "
            "lower(regexp_replace(trim(%s), '\\s+', ' ', 'g')) ORDER BY count DESC LIMIT 1", (kind, name))
        if held:
            name = held["name"]
        self.db.execute(
            """
            INSERT INTO entities AS e (name, type, source, count, found_by, examples)
            VALUES (%s, %s, 'observed', %s, ARRAY[%s], %s::text[])
            ON CONFLICT (name, type) DO UPDATE SET
                count = e.count + EXCLUDED.count,
                seen_at = now(),
                found_by = CASE WHEN %s = ANY(e.found_by) THEN e.found_by ELSE e.found_by || %s::text END,
                examples = (e.examples || EXCLUDED.examples)
                    [greatest(cardinality(e.examples || EXCLUDED.examples) - 2, 1):]
            """,
            (name, kind, seen, source, examples, source, source))

    def add_candidate(self, name: str, kind: str, context: str, source: str) -> None:
        self.observe(name, kind, 1, [context[:300]] if context else [], source)
