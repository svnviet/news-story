#!/usr/bin/env bash
# Take people's entity labels to story-api's dictionary (production Mongo).
#   ./apply_feedback.sh            show what would be applied, change nothing
#   ./apply_feedback.sh --apply    apply it
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
file="$here/feedback/labels.json"
mkdir -p "$here/feedback"
key="$(sed -n 's/^LEARNING_API_KEY=//p' "$here/.env")"
curl -fsS -H "X-Learning-Key: $key" http://127.0.0.1:8020/api/feedback -o "$file"
python3 -c 'import json,sys
rows = json.load(open(sys.argv[1], encoding="utf-8"))
print(len(rows), "labels in", sys.argv[1])
for r in rows: print(" ", r["status"], r["type"], r["name"], ("-> " + r["canonical"]) if r["canonical"] else "")' "$file"
if [ "${1:-}" = "--apply" ]; then
  cd "$here/../backend" && .venv/bin/python entity_vocab.py review-apply "$file" --reviewer human
else
  echo "Nothing applied. Run again with --apply."
fi
