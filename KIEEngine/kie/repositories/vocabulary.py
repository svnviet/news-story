# Unassigned sentences kept per phrase; every sighting is still counted.
CONTEXTS_PER_PHRASE = 50

_PHRASE = """
SELECT p.id::text AS id, p.canonical_text AS text, p.status, p.frequency,
       ARRAY(SELECT v.variant_text FROM phrase_variants v WHERE v.phrase_id = p.id ORDER BY 1) AS variants,
       COALESCE((SELECT jsonb_agg(jsonb_build_object('id', c.id, 'name', c.canonical_name,
                        'definition', c.definition, 'type', c.concept_type, 'status', c.status)
                        ORDER BY c.canonical_name)
                 FROM phrase_concepts pc JOIN concepts c ON c.id = pc.concept_id
                 WHERE pc.phrase_id = p.id), '[]') AS concepts
FROM phrases p
"""


class VocabularyRepository:
    def __init__(self, db):
        self.db = db

    def add(self, key: str, text: str, variants: list[tuple[str, str]], status: str) -> bool:
        """``variants`` are ``(written form, key)``. An existing phrase keeps its status."""
        with self.db.transaction() as connection:
            row = connection.execute(
                "INSERT INTO phrases (canonical_text, normalized_text, token_count, status) "
                "VALUES (%s, %s, %s, %s) ON CONFLICT (language, normalized_text) "
                "DO UPDATE SET canonical_text = phrases.canonical_text RETURNING id, (xmax = 0) AS created",
                (text, key, len(key.split()), status)).fetchone()
            for variant, variant_key in variants:
                connection.execute(
                    "INSERT INTO phrase_variants VALUES (%s, %s, %s) ON CONFLICT DO NOTHING",
                    (row["id"], variant, variant_key))
        return row["created"]

    def observe(self, key: str, text: str, sentence: str, start: int, end: int, document_id: str | None) -> None:
        with self.db.transaction() as connection:
            phrase = connection.execute(
                "INSERT INTO phrases (canonical_text, normalized_text, token_count, frequency, "
                "first_seen_at, last_seen_at) VALUES (%s, %s, %s, 1, now(), now()) "
                "ON CONFLICT (language, normalized_text) DO UPDATE SET frequency = phrases.frequency + 1, "
                "first_seen_at = COALESCE(phrases.first_seen_at, now()), last_seen_at = now() RETURNING id",
                (text, key, len(key.split()))).fetchone()
            connection.execute(
                "INSERT INTO phrase_contexts (phrase_id, document_id, sentence_text, start_offset, end_offset) "
                "SELECT %s, %s, %s, %s, %s WHERE (SELECT count(*) FROM phrase_contexts "
                "WHERE phrase_id = %s AND concept_id IS NULL) < %s ON CONFLICT DO NOTHING",
                (phrase["id"], document_id, sentence, start, end, phrase["id"], CONTEXTS_PER_PHRASE))

    def link(self, key: str, concept_id: str) -> bool:
        with self.db.transaction() as connection:
            phrase = connection.execute("SELECT id FROM phrases WHERE normalized_text = %s", (key,)).fetchone()
            if not phrase:
                return False
            connection.execute("INSERT INTO phrase_concepts (phrase_id, concept_id) VALUES (%s, %s) "
                               "ON CONFLICT DO NOTHING", (phrase["id"], concept_id))
        return True

    def find(self, key: str) -> dict | None:
        return self.db.one(
            _PHRASE + "WHERE p.normalized_text = %s OR p.id IN "
            "(SELECT phrase_id FROM phrase_variants WHERE normalized_text = %s) "
            "ORDER BY (p.normalized_text = %s) DESC LIMIT 1", (key, key, key))

    def search(self, key: str, limit: int) -> list[dict]:
        return self.db.all(
            "SELECT canonical_text AS text, status, frequency, similarity(normalized_text, %s) AS score "
            "FROM phrases WHERE normalized_text %% %s ORDER BY score DESC, frequency DESC LIMIT %s",
            (key, key, limit))

    def approved(self) -> list[dict]:
        return self.db.all(_PHRASE + "WHERE p.status = 'approved'")
