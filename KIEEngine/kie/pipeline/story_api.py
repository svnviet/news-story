"""Pull clusters and facts from story-api's read-only export into ``source_documents``.

    STORY_API_URL=http://127.0.0.1:8003 STORY_API_TOKEN=... python -m kie.pipeline.story_api --days 7
"""

import argparse
import json
import os
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

from psycopg.types.json import Jsonb

from ..config import load_settings
from ..database import Database

PATH = "/story-intelligence/export/clusters"


class StoryApiClient:
    def __init__(self, base_url: str, token: str, timeout: int = 90):
        self.base_url, self.token, self.timeout = base_url.rstrip("/"), token, timeout

    def page(self, **params) -> dict:
        url = f"{self.base_url}{PATH}?{urllib.parse.urlencode(params)}"
        request = urllib.request.Request(
            url, headers={"X-Story-Api-Token": self.token, "User-Agent": "kie-engine"})
        for attempt in range(4):
            try:
                with urllib.request.urlopen(request, timeout=self.timeout) as response:
                    return json.load(response)
            except (TimeoutError, urllib.error.URLError) as exc:
                if attempt == 3 or getattr(exc, "code", 500) < 500:
                    raise
                time.sleep(5 * 2 ** attempt)


def sync(client, db, days: int, max_pages: int = 1000) -> dict:
    """Resume from the stored cursor; a returned cluster replaces what was held."""
    state = db.one("SELECT cursor FROM sync_state WHERE name = 'story-api'")
    params = {"limit": 100}
    if state:
        params["after"] = state["cursor"]
    else:
        params["updated_since"] = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")
    pages = clusters = 0
    while pages < max_pages:
        data = client.page(**params)
        with db.transaction() as connection, connection.cursor() as cursor:
            cursor.executemany(
                """
                INSERT INTO source_documents (cluster_id, title, category, entities, facts, article_count, updated_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (cluster_id) DO UPDATE SET title = EXCLUDED.title, category = EXCLUDED.category,
                    entities = EXCLUDED.entities, facts = EXCLUDED.facts, article_count = EXCLUDED.article_count,
                    updated_at = EXCLUDED.updated_at, fetched_at = now()
                """,
                [(i["cluster_id"], i.get("title") or "", i.get("category_id"), Jsonb(i.get("entities") or {}),
                  Jsonb(i.get("facts") or []), i.get("article_count") or 0, i.get("updated_at"))
                 for i in data["items"]])
            if data.get("next_after"):
                cursor.execute("INSERT INTO sync_state VALUES ('story-api', %s) ON CONFLICT (name) "
                               "DO UPDATE SET cursor = EXCLUDED.cursor", (data["next_after"],))
                params = {"limit": 100, "after": data["next_after"]}
        pages, clusters = pages + 1, clusters + len(data["items"])
        if not data.get("has_more"):
            break
    return {"pages": pages, "clusters": clusters, "has_more": bool(data.get("has_more"))}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--days", type=int, default=7)
    parser.add_argument("--max-pages", type=int, default=1000)
    args = parser.parse_args()
    db = Database(load_settings().database_url)
    db.migrate()
    client = StoryApiClient(os.environ.get("STORY_API_URL", "http://127.0.0.1:8003"), os.environ["STORY_API_TOKEN"])
    print(json.dumps(sync(client, db, args.days, args.max_pages)))
    db.close()


if __name__ == "__main__":
    main()
