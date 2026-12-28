"""The engine's own database: every label a person gave, and every comparison."""

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

SCHEMA = """
CREATE TABLE IF NOT EXISTS labels (
    id         bigint PRIMARY KEY GENERATED ALWAYS AS IDENTITY,
    kind       text NOT NULL,
    item_key   text NOT NULL,
    text       text NOT NULL,
    type       text NOT NULL DEFAULT '',
    canonical  text NOT NULL DEFAULT '',
    judgment   text NOT NULL,
    reviewer   text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
ALTER TABLE labels ADD COLUMN IF NOT EXISTS reviewer_type text NOT NULL DEFAULT 'HUMAN';
CREATE TABLE IF NOT EXISTS comparisons (
    id         bigint PRIMARY KEY GENERATED ALWAYS AS IDENTITY,
    report     jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
"""


class Store:
    def __init__(self, url: str):
        self.pool = ConnectionPool(url, min_size=1, max_size=4, kwargs={"row_factory": dict_row}, open=True)
        self.pool.wait(timeout=10)
        with self.pool.connection() as connection:
            connection.execute("SELECT pg_advisory_xact_lock(hashtext('learning-schema'))")
            connection.execute(SCHEMA)

    def _all(self, query, params=()):
        with self.pool.connection() as connection:
            return connection.execute(query, params).fetchall()

    def add_label(self, row: dict) -> None:
        columns = ("kind", "item_key", "text", "type", "canonical", "judgment", "reviewer", "reviewer_type")
        with self.pool.connection() as connection:
            connection.execute(f"INSERT INTO labels ({', '.join(columns)}) VALUES ({', '.join(['%s'] * 8)})",
                               [row[c] for c in columns])

    def labels(self, limit: int = 100) -> list[dict]:
        return self._all("SELECT kind, text, type, canonical, judgment, reviewer, reviewer_type, created_at FROM labels "
                         "ORDER BY id DESC LIMIT %s", (limit,))

    def latest_entity_labels(self) -> list[dict]:
        return self._all("SELECT DISTINCT ON (item_key, type) item_key, type, canonical, judgment FROM labels "
                         "WHERE kind = 'entity' AND reviewer_type = 'HUMAN' ORDER BY item_key, type, id DESC")

    def add_comparison(self, report: dict) -> None:
        with self.pool.connection() as connection:
            connection.execute("INSERT INTO comparisons (report) VALUES (%s)", (Jsonb(report),))

    def comparisons(self, limit: int = 2) -> list[dict]:
        return self._all("SELECT id, report, created_at FROM comparisons ORDER BY id DESC LIMIT %s", (limit,))
