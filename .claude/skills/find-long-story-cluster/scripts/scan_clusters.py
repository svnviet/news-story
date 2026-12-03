"""Pages through the whole cluster catalog (newest first) via the curation API
and writes every row to <out_dir>/all_clusters.jsonl.

usage: STORY_API_TOKEN=... python scan_clusters.py <out_dir> [since_days=365] [base_url]
Never print or log the token. ~200k clusters take ~12 minutes (200 per page)."""
import json
import os
import sys
import time
import urllib.parse
import urllib.request

out_dir = sys.argv[1]
since_days = int(sys.argv[2]) if len(sys.argv) > 2 else 365
base = (sys.argv[3] if len(sys.argv) > 3 else "http://127.0.0.1:8003") + "/story-intelligence/curation/clusters"
headers = {"X-Story-Api-Token": os.environ["STORY_API_TOKEN"]}

after, pages, total, started = None, 0, 0, time.time()
with open(os.path.join(out_dir, "all_clusters.jsonl"), "w", encoding="utf-8") as out:
    while True:
        params = {"since_days": since_days, "limit": 200}
        if after:
            params["after"] = after
        url = base + "?" + urllib.parse.urlencode(params)
        page = json.load(urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=120))
        pages += 1
        for row in page["items"]:
            out.write(json.dumps(row, ensure_ascii=False) + "\n")
        total += page["scanned"]
        if pages % 50 == 1:
            print(f"page {pages} scanned={total}", flush=True)
        after = page["next_after"]
        if not after:
            break
print(f"DONE pages={pages} clusters={total} elapsed={time.time() - started:.1f}s")
