"""Copy the news pipeline's entity dictionary and context rules into KIE.

    KIE_SOURCE_MONGO_URI=... python -m kie.import_mongo

One way and repeatable; MongoDB is only read. Rows KIE collected itself stay.
"""

import json
import os

from psycopg.types.json import Jsonb
from pymongo import MongoClient

from .config import load_settings
from .database import Database


def import_from(source, db: Database) -> dict:
    """``source`` is the pipeline's Mongo database."""
    counts = dict.fromkeys(("entities", "words", "classes", "rules", "cases"), 0)
    with db.transaction() as connection, connection.cursor() as cursor:
        def load(name, query, rows):
            cursor.executemany(query, rows)
            counts[name] = len(rows)

        load("entities", """
            INSERT INTO entities AS e (name, type, status, canonical, source, count, found_by, examples)
            VALUES (%s, %s, %s, %s, %s, %s, %s::text[], %s::text[])
            ON CONFLICT (name, type) DO UPDATE SET
                status = EXCLUDED.status, canonical = EXCLUDED.canonical, source = EXCLUDED.source,
                count = greatest(e.count, EXCLUDED.count),
                examples = CASE WHEN cardinality(EXCLUDED.examples) > 0 THEN EXCLUDED.examples ELSE e.examples END
        """, [(d["name"], d["type"], d.get("status", "candidate"), d.get("canonical") or None, d.get("source"),
               d.get("count") or 0, list(d.get("found_by") or []), [str(x) for x in d.get("examples") or []])
              for d in source.entity_dictionary.find()])
        load("words", """
            INSERT INTO context_words (word, canonical, default_sense) VALUES (%s, %s, %s)
            ON CONFLICT (word) DO UPDATE SET canonical = EXCLUDED.canonical, default_sense = EXCLUDED.default_sense
        """, [(d["word"], d["canonical"], d["default"]) for d in source.entity_context_words.find()])
        load("classes", """
            INSERT INTO context_classes (name, values) VALUES (%s, %s::text[])
            ON CONFLICT (name) DO UPDATE SET values = EXCLUDED.values
        """, [(d["name"], d["values"]) for d in source.entity_context_classes.find()])
        load("rules", """
            INSERT INTO context_rules (id, word, sense, condition, status, trust, correct, wrong)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (id) DO UPDATE SET sense = EXCLUDED.sense, condition = EXCLUDED.condition,
                status = EXCLUDED.status, trust = EXCLUDED.trust, correct = EXCLUDED.correct, wrong = EXCLUDED.wrong
        """, [(d["id"], d["word"], d["sense"], Jsonb(d["when"]), d.get("status", "active"),
               d.get("trust"), d.get("correct"), d.get("wrong")) for d in source.entity_context_rules.find()])
        load("cases", """
            INSERT INTO context_cases (key, word, text, start_pos, seen, verdict, reviewer)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (key) DO UPDATE SET seen = EXCLUDED.seen, verdict = EXCLUDED.verdict,
                reviewer = EXCLUDED.reviewer
        """, [(d["key"], d["word"], d["text"], d["start"], d.get("seen") or 0, d.get("verdict"), d.get("reviewer"))
              for d in source.entity_context_cases.find()])
    return counts


def main():
    settings = load_settings()
    db = Database(settings.database_url)
    db.migrate()
    client = MongoClient(os.environ["KIE_SOURCE_MONGO_URI"])
    print(json.dumps(import_from(client[os.environ.get("KIE_SOURCE_MONGO_DB", "vn-news")], db)))
    db.close()


if __name__ == "__main__":
    main()
