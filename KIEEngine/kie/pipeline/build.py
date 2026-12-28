"""Fill the engine from the synced documents, then grade story-api against it.

    python -m kie.pipeline.build fill                 # reference names, phrases, contexts, embeddings, relations
    python -m kie.pipeline.build export tasks.json --limit 300
    python -m kie.pipeline.build annotate labels.json --reviewer MODEL
    python -m kie.pipeline.build profile
    python -m kie.pipeline.build evaluate --note "..."   # report + release
"""

import argparse
import json
from pathlib import Path

from ..config import load_settings
from ..database import Database
from ..reference import names as reference_names
from ..services.evaluation import EvaluationService
from ..services.semantic import SemanticService
from ..services.text import key
from .check import Checker
from .mine import mine
from .profile import labels, scores

MODEL = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
# code -> domain name, as given in the engine's taxonomy
DOMAINS = {
    "chinh-tri": "Chính trị – Chính sách", "phap-luat": "Pháp luật – Tư pháp", "kinh-te": "Kinh tế – Tài chính",
    "xa-hoi": "Xã hội – Đời sống", "doanh-nghiep": "Doanh nghiệp – Thị trường", "cong-nghe": "Khoa học – Công nghệ",
    "quoc-te": "Quốc tế – Ngoại giao", "moi-truong": "Môi trường – Thiên tai",
    "van-hoa": "Văn hóa – Giải trí – Thể thao",
}


def vector(values) -> str:
    return "[" + ",".join(f"{v:.6f}" for v in values) + "]"


def documents(db) -> list[dict]:
    return db.all("SELECT cluster_id, title, category, entities, facts FROM source_documents ORDER BY cluster_id")


def fill_reference(db) -> int:
    rows = reference_names()
    for name, kind, canonical in rows:
        db.execute(
            "INSERT INTO entities (name, type, status, canonical, source) VALUES (%s, %s, 'approved', %s, "
            "'reference_list') ON CONFLICT (name, type) DO UPDATE SET status = 'approved', "
            "canonical = EXCLUDED.canonical, source = 'reference_list' WHERE entities.source <> 'human'",
            (name, kind, None if canonical == name else canonical))
    return len(rows)


def harvest_entities(db, docs) -> dict:
    """Names story-api's extractor already classified, in clusters and facts, kept as
    unreviewed candidates. Counts are clusters, so running twice changes nothing;
    a verdict already given is never touched."""
    fields = {"people": "PERSON", "organizations": "ORGANIZATION", "locations": "LOCATION"}
    found: dict = {}
    for doc in docs:
        texts = [doc["title"]] + [f.get("text") or "" for f in doc["facts"]]
        named = {(kind, name) for field, kind in fields.items() for name in (doc["entities"] or {}).get(field) or []}
        named |= {(e.get("type"), e.get("name")) for f in doc["facts"] for e in f.get("entities") or []}
        for kind, name in named:
            if kind not in fields.values() or not isinstance(name, str) or not 0 < len(name) <= 120:
                continue
            item = found.setdefault((name, kind), [0, []])
            item[0] += 1
            if len(item[1]) < 3:
                sentence = next((t for t in texts if name in t), "")[:300]
                if sentence and sentence not in item[1]:
                    item[1].append(sentence)
    before = db.one("SELECT count(*) AS n FROM entities")["n"]
    with db.transaction() as connection, connection.cursor() as cursor:
        cursor.executemany(
            """
            INSERT INTO entities AS e (name, type, source, count, found_by, examples)
            VALUES (%s, %s, 'story-api-ner', %s, ARRAY['story-api'], %s::text[])
            ON CONFLICT (name, type) DO UPDATE SET count = GREATEST(e.count, EXCLUDED.count),
                examples = CASE WHEN cardinality(e.examples) = 0 THEN EXCLUDED.examples ELSE e.examples END
            """, [(name, kind, count, examples) for (name, kind), (count, examples) in found.items()])
    return {"names": len(found), "new": db.one("SELECT count(*) AS n FROM entities")["n"] - before}


def fill_phrases(db, docs) -> int:
    """Frequency is the number of clusters saying the phrase, so filling twice does not double it."""
    found = mine(docs)
    with db.transaction() as connection:
        for item in found:
            row = connection.execute(
                "INSERT INTO phrases (canonical_text, normalized_text, token_count, frequency, first_seen_at, "
                "last_seen_at) VALUES (%s, %s, %s, %s, now(), now()) ON CONFLICT (language, normalized_text) "
                "DO UPDATE SET frequency = EXCLUDED.frequency, last_seen_at = now() RETURNING id",
                (item["text"], key(item["text"]), len(item["text"].split()), item["documents"])).fetchone()
            for sentence, cluster_id in item["examples"]:
                start = sentence.find(item["text"])
                connection.execute(
                    "INSERT INTO phrase_contexts (phrase_id, document_id, sentence_text, start_offset, end_offset) "
                    "VALUES (%s, %s, %s, %s, %s) ON CONFLICT DO NOTHING",
                    (row["id"], cluster_id, sentence[:2000], start, start + len(item["text"])))
    return len(found)


def fill_embeddings(db) -> dict:
    semantic = SemanticService(MODEL)
    db.execute("INSERT INTO embedding_models VALUES (%s, 384) ON CONFLICT DO NOTHING", (MODEL,))
    missing = db.all("SELECT id, canonical_text FROM phrases p WHERE NOT EXISTS "
                     "(SELECT 1 FROM phrase_embeddings e WHERE e.phrase_id = p.id AND e.model = %s)", (MODEL,))
    for start in range(0, len(missing), 256):
        batch = missing[start:start + 256]
        for row, values in zip(batch, semantic.embed([r["canonical_text"] for r in batch])):
            db.execute("INSERT INTO phrase_embeddings VALUES (%s, %s, %s::vector)", (row["id"], MODEL, vector(values)))
    # likeness of vectors is a suggestion to review, never a synonym
    db.execute("""
        INSERT INTO phrase_relations (source_phrase_id, target_phrase_id, relation_type, confidence)
        SELECT a.phrase_id, n.phrase_id, 'SIMILAR_TO', 1 - n.distance
          FROM phrase_embeddings a CROSS JOIN LATERAL (
               SELECT b.phrase_id, a.embedding <=> b.embedding AS distance FROM phrase_embeddings b
                WHERE b.phrase_id > a.phrase_id AND b.model = a.model
                ORDER BY a.embedding <=> b.embedding LIMIT 3) n
         WHERE n.distance <= 0.15
        ON CONFLICT DO NOTHING""")
    return {"embedded": len(missing),
            "similar_pairs": db.one("SELECT count(*) AS n FROM phrase_relations")["n"]}


def export_tasks(db, limit: int) -> list[dict]:
    """Without story-api's category, so that labels stay independent of it."""
    return db.all(
        "SELECT p.canonical_text AS phrase, p.frequency, (SELECT c.sentence_text FROM phrase_contexts c "
        "WHERE c.phrase_id = p.id ORDER BY c.context_hash LIMIT 1) AS example FROM phrases p "
        "WHERE p.status = 'candidate' AND p.frequency > 0 ORDER BY p.frequency DESC, p.canonical_text LIMIT %s",
        (limit,))


def annotate(db, engine_labels: dict, reviewer_type: str) -> dict:
    """``{"reject": [...], "common": [...], "domains": {code: [...]},
    "senses": {phrase: [[domain, name, definition], ...]}}``"""
    evaluation = EvaluationService(db)
    counts = dict.fromkeys(("rejected", "approved", "concepts"), 0)
    roots = {}
    for code, title in DOMAINS.items():
        row = db.one("SELECT id::text AS id FROM knowledge_nodes WHERE parent_id IS NULL AND name = %s", (title,))
        roots[code] = (row or db.one(
            "INSERT INTO knowledge_nodes (name, node_type, status) VALUES (%s, 'DOMAIN', 'VERIFIED') "
            "RETURNING id::text AS id", (title,)))["id"]

    def phrase_id(text, status):
        row = db.one("UPDATE phrases SET status = %s WHERE normalized_text = %s RETURNING id::text AS id",
                     (status, key(text)))
        return row and row["id"]

    def sense(pid, text, code, name, definition):
        claim = evaluation.claim("phrase", pid, "EXPRESSES_IN_DOMAIN", f"{code}:{name}", "MODEL")
        status = evaluation.judge(claim, "TRUE", reviewer_type, "annotation-v1")
        existing = db.one("SELECT c.id::text AS id FROM concepts c JOIN phrase_concepts pc ON pc.concept_id = c.id "
                          "WHERE pc.phrase_id = %s AND c.canonical_name = %s", (pid, name))
        if existing or status != "ACCEPTED":
            return
        concept = db.one(
            "INSERT INTO concepts (canonical_name, definition, concept_type, status) "
            "VALUES (%s, %s, 'ABSTRACT', 'VERIFIED') RETURNING id::text AS id", (name, definition))["id"]
        db.execute("INSERT INTO phrase_concepts (phrase_id, concept_id) VALUES (%s, %s)", (pid, concept))
        db.execute("INSERT INTO knowledge_nodes (parent_id, concept_id, node_type, name, status) "
                   "VALUES (%s, %s, 'CONCEPT', %s, 'VERIFIED') ON CONFLICT DO NOTHING", (roots[code], concept, name))
        counts["concepts"] += 1

    for text in engine_labels.get("reject", []):
        pid = phrase_id(text, "rejected")
        if pid:
            evaluation.judge(evaluation.claim("phrase", pid, "IS_A_PHRASE", "true", "RULE"),
                             "FALSE", reviewer_type, "annotation-v1")
            counts["rejected"] += 1
    for text in engine_labels.get("common", []):
        counts["approved"] += bool(phrase_id(text, "approved"))
    for code, texts in engine_labels.get("domains", {}).items():
        for text in texts:
            pid = phrase_id(text, "approved")
            if pid:
                counts["approved"] += 1
                sense(pid, text, code, text, "")
    for text, senses in engine_labels.get("senses", {}).items():
        pid = phrase_id(text, "approved")
        if pid:
            counts["approved"] += 1
            for code, name, definition in senses:
                sense(pid, text, code, name, definition)
    return counts


def build_profiles(db) -> int:
    totals = db.one("SELECT count(*) AS total FROM source_documents")["total"]
    rows = db.all(
        "SELECT p.id, p.canonical_text, p.frequency, "
        "(SELECT count(*) FROM phrase_concepts pc WHERE pc.phrase_id = p.id) AS concepts, "
        "(SELECT count(*) FROM phrase_concepts pc JOIN concepts c ON c.id = pc.concept_id "
        " WHERE pc.phrase_id = p.id AND c.status = 'VERIFIED') AS verified "
        "FROM phrases p WHERE p.status <> 'rejected' AND p.frequency > 0")
    spread = {item["text"]: item["categories"] for item in mine(documents(db))}
    most = max((r["frequency"] for r in rows), default=1)
    version = db.one("SELECT COALESCE(max(profile_version), 0) + 1 AS v FROM phrase_profiles")["v"]
    for row in rows:
        values = scores(row["frequency"], totals, spread.get(row["canonical_text"], {}), row["concepts"],
                        row["verified"], most)
        columns = list(values)
        db.execute(
            f"INSERT INTO phrase_profiles (phrase_id, {', '.join(columns)}, labels, profile_version) "
            f"VALUES (%s, {', '.join(['%s'] * len(columns))}, %s, %s) ON CONFLICT (phrase_id) DO UPDATE SET "
            + ", ".join(f"{c} = EXCLUDED.{c}" for c in [*columns, "labels", "profile_version"]),
            (row["id"], *values.values(), labels(values, row["concepts"]), version))
    return len(rows)


def grade(db) -> dict:
    entities = db.all("SELECT name, type, status FROM entities WHERE status <> 'candidate'")
    return Checker(entities, reference_names()).run(documents(db))


def release(db, note: str, metrics: dict) -> int:
    """A snapshot of the verified knowledge an evaluation was made with."""
    version = db.one("INSERT INTO knowledge_releases (note, metrics) VALUES (%s, %s::jsonb) RETURNING version",
                     (note, json.dumps(metrics, ensure_ascii=False)))["version"]
    for kind, query in (
            ("phrase", "SELECT id::text AS i FROM phrases WHERE status = 'approved'"),
            ("concept", "SELECT id::text AS i FROM concepts WHERE status = 'VERIFIED'"),
            ("entity", "SELECT type || ':' || name AS i FROM entities WHERE status = 'approved'")):
        db.execute(f"INSERT INTO knowledge_release_items SELECT %s, %s, i FROM ({query}) q", (version, kind))
    return version


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=("fill", "harvest", "export", "annotate", "profile", "evaluate"))
    parser.add_argument("file", nargs="?")
    parser.add_argument("--limit", type=int, default=300)
    parser.add_argument("--reviewer", default="MODEL", choices=("MODEL", "HUMAN"))
    parser.add_argument("--note", default="evaluation")
    args = parser.parse_args()
    db = Database(load_settings().database_url)
    db.migrate()
    if args.command == "fill":
        docs = documents(db)
        result = {"documents": len(docs), "reference_names": fill_reference(db), "phrases": fill_phrases(db, docs),
                  **fill_embeddings(db)}
    elif args.command == "harvest":
        result = harvest_entities(db, documents(db))
    elif args.command == "export":
        rows = export_tasks(db, args.limit)
        Path(args.file).write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
        result = {"exported": len(rows)}
    elif args.command == "annotate":
        result = annotate(db, json.loads(Path(args.file).read_text(encoding="utf-8")), args.reviewer)
    elif args.command == "profile":
        result = {"profiles": build_profiles(db)}
    else:
        result = grade(db)
        previous = db.one("SELECT version, metrics FROM knowledge_releases ORDER BY version DESC LIMIT 1")
        result["release"] = release(db, args.note, result)
        result["previous_release"] = previous and previous["version"]
        report = Path(__file__).resolve().parents[2] / "reports"
        report.mkdir(exist_ok=True)
        (report / f"story-api-release-{result['release']}.json").write_text(
            json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=1))
    db.close()


if __name__ == "__main__":
    main()
