#!/usr/bin/env python3
"""Where a name is written, and context rules for it. Run from news-story/KIEEngine:

    .venv/bin/python ~/.claude/skills/kie-review/occurrences.py show "Trần Mai" [limit]
    .venv/bin/python ~/.claude/skills/kie-review/occurrences.py decide "Trần Mai" PERSON "a sentence"
    .venv/bin/python ~/.claude/skills/kie-review/occurrences.py rule "Trần Mai" PERSON FALSE "ảnh" "" "reason"
"""
import json
import re
import sys
import urllib.request
from pathlib import Path

import psycopg

env = dict(line.split("=", 1) for line in Path(".env").read_text().splitlines()
           if "=" in line and not line.startswith("#"))


def get(key):
    return env[key].strip().strip("\"'")


def api(path, body):
    request = urllib.request.Request(
        "http://127.0.0.1:8010" + path, data=json.dumps(body).encode(),
        headers={"X-API-Key": get("KIE_API_KEY"), "Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=60) as response:
        return json.load(response)


def show(name, limit=30):
    pattern = re.compile(rf"(?<!\w){re.escape(name)}(?!\w)", re.IGNORECASE)
    with psycopg.connect(get("KIE_DATABASE_URL")) as db:
        texts = [t for row in db.execute("SELECT examples FROM entities WHERE name = %s", (name,)) for t in row[0]]
        texts += [r[0] for r in db.execute(
            "SELECT f->>'text' FROM source_documents d CROSS JOIN LATERAL jsonb_array_elements(d.facts) f "
            "WHERE f->>'text' ILIKE %s LIMIT %s", (f"%{name}%", limit * 5))]
    seen = set()
    for text in texts:
        match = pattern.search(text)
        if not match:
            continue
        piece = text[max(0, match.start() - 90):match.end() + 90].replace("\n", " ")
        if piece not in seen:
            seen.add(piece)
            print(len(seen), piece)
        if len(seen) >= limit:
            break
    print("occurrences shown:", len(seen))


command, args = sys.argv[1], sys.argv[2:]
if command == "show":
    show(args[0], int(args[1]) if len(args) > 1 else 30)
elif command == "decide":
    print(api("/v1/entity-rules/decide", {"name": args[0], "type": args[1], "text": args[2]}))
elif command == "rule":
    name, kind, judgment, left, right, reason = args
    print(api("/v1/entity-rules", {"name": name, "type": kind, "judgment": judgment, "left": left, "right": right,
                                   "reason": reason, "reviewer": "claude-session", "reviewer_type": "MODEL"}))
else:
    sys.exit(__doc__)
