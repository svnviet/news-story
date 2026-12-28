#!/usr/bin/env python3
"""A model session reviews KIE through the running Learning Engine. Labels are MODEL labels.

    review_cli.py queue [--kind entity|phrase] [--limit 50]     # not yet looked at
    review_cli.py label decisions.json                          # [{kind, key, type, judgment, canonical}]
    review_cli.py facts [--limit 20] [--all]                    # unread facts (default: no names found)
    review_cli.py annotate facts.json                           # [{cluster_id, fact_id, entities:[{name,type}]}]
    review_cli.py compare
"""

import argparse
import json
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

REVIEWER = "claude-session"


def call(path: str, body=None):
    env = dict(line.split("=", 1) for line in
               (Path(__file__).with_name(".env")).read_text().splitlines() if "=" in line)
    request = urllib.request.Request(
        "http://127.0.0.1:8020" + path, data=None if body is None else json.dumps(body).encode(),
        headers={"X-Learning-Key": env["LEARNING_API_KEY"], "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=900) as response:
            return json.load(response)
    except urllib.error.HTTPError as exc:
        return {"error": exc.read().decode(errors="replace")[:200]}


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=("queue", "label", "facts", "annotate", "compare"))
    parser.add_argument("file", nargs="?")
    parser.add_argument("--kind", default="entity", choices=("entity", "phrase"))
    parser.add_argument("--limit", type=int, default=50)
    parser.add_argument("--all", action="store_true")
    args = parser.parse_args()
    if args.command == "queue":
        rows = call(f"/api/queue?kind={args.kind}&limit={args.limit}&fresh=true")
        for r in rows:
            example = (r.get("examples") or [""])[0][:160]
            print(json.dumps([r["key"], r.get("type", ""), r["frequency"], example], ensure_ascii=False))
    elif args.command == "facts":
        for r in call(f"/api/facts?limit={args.limit}&unnamed={str(not args.all).lower()}"):
            print(json.dumps(r, ensure_ascii=False))
    elif args.command == "compare":
        print(json.dumps(call("/api/comparison", {})["figures"], ensure_ascii=False))
    else:
        rows = json.loads(Path(args.file).read_text(encoding="utf-8"))
        path = "/api/labels" if args.command == "label" else "/api/facts"
        done, errors = [], []
        for row in rows:
            result = call(path, {**row, "reviewer": REVIEWER, "reviewer_type": "MODEL"})
            (errors if "error" in result else done).append(result if "error" not in result else {**row, **result})
        summary = {"applied": len(done), "refused": len(errors)}
        if args.command == "annotate":
            summary["names"] = sum(d["names"] for d in done)
            summary["new_names"] = sum(d["new"] for d in done)
            summary["kept_earlier_verdict"] = [n for d in done for n in d["kept_earlier_verdict"]]
        print(json.dumps(summary, ensure_ascii=False))
        for error in errors[:5]:
            print(error["error"])


if __name__ == "__main__":
    main()
