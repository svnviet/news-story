"""Connection pool for the engine's PostgreSQL database."""

from pathlib import Path

from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool


class Database:
    def __init__(self, url: str, max_size: int = 5):
        self.pool = ConnectionPool(url, min_size=1, max_size=max_size,
                                   kwargs={"row_factory": dict_row}, open=True)
        self.pool.wait(timeout=10)

    def migrate(self) -> None:
        """Create what is missing; safe to run on every start."""
        folder = Path(__file__).parent
        with self.pool.connection() as connection:
            connection.execute("SELECT pg_advisory_xact_lock(hashtext('kie-schema'))")
            for name in ("schema.sql", "nlp_schema.sql", "words_schema.sql"):
                connection.execute((folder / name).read_text(encoding="utf-8"))

    def all(self, query: str, params=()) -> list[dict]:
        with self.pool.connection() as connection:
            return connection.execute(query, params).fetchall()

    def one(self, query: str, params=()) -> dict | None:
        with self.pool.connection() as connection:
            return connection.execute(query, params).fetchone()

    def execute(self, query: str, params=()) -> None:
        with self.pool.connection() as connection:
            connection.execute(query, params)

    def transaction(self):
        """A connection that commits on success and rolls back on error."""
        return self.pool.connection()

    def close(self) -> None:
        self.pool.close()
