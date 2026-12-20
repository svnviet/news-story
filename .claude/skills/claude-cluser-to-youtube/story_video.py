"""Small story-api client for the claude-cluser-to-youtube skill (stdlib only).

Run python with -X utf8. Token comes from backend/.env (STORY_API_TOKEN);
the shell env var can be stale. Never print the token.

Each function is one step of the workflow, so Claude can call them one by
one and look at the result in between. CLI:
    python -X utf8 story_video.py find "triển lãm quốc phòng" [days]
    python -X utf8 story_video.py item <accented title words>
    python -X utf8 story_video.py channel [@channel-id]
Keep one command short: a long wait loop in one call got killed on low memory,
poll with a few short calls instead.
"""

import json
import sys
import time
import unicodedata
import urllib.parse
import urllib.request
from pathlib import Path

BASE = "http://127.0.0.1:8003"
ENV_FILE = Path(__file__).resolve().parents[3] / "backend" / ".env"
DEFAULT_CHANNEL = "@tin-360-pr"  # the Tin360 channel (see /youtube-channels)
VIDEO_TERMINAL = {"VIDEO_READY", "VIDEO_FAILED", "PUBLISHED", "UPLOAD_FAILED"}


def _token():
    for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
        if line.startswith("STORY_API_TOKEN="):
            return line.split("=", 1)[1].strip().strip("\"'")
    raise RuntimeError("STORY_API_TOKEN not found in backend/.env")


def call(method, path, body=None, **params):
    url = BASE + path
    if params:
        url += "?" + urllib.parse.urlencode(params)
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("X-Story-Api-Token", _token())
    if data is not None:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            raw = resp.read()
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"{method} {path} -> {exc.code}: {exc.read()[:300]!r}")
    return json.loads(raw) if raw else None


def unaccent(text):
    text = unicodedata.normalize("NFD", text or "").replace("đ", "d").replace("Đ", "D")
    return "".join(c for c in text if unicodedata.category(c) != "Mn").lower()


# ---- 1. find ---------------------------------------------------------------

def scan_clusters(since_days=2, max_pages=10):
    """All recent clusters, paged. The endpoint's `q` filter is unreliable
    (returned 0 for words that exist), so filter client-side."""
    items, after = [], None
    for _ in range(max_pages):
        params = dict(since_days=since_days, sort="recent", limit=100)
        if after:
            params["after"] = after
        res = call("GET", "/story-intelligence/curation/clusters", **params)
        items += res["items"]
        after = res.get("next_after")
        if not after:
            break
    return items


def find_clusters(terms, since_days=2, exclude_published=True):
    """Clusters whose title/keywords contain any of `terms` (accent- and
    case-insensitive), most sources/articles first."""
    wanted = [unaccent(t) for t in ([terms] if isinstance(terms, str) else terms)]
    found = []
    for c in scan_clusters(since_days):
        if exclude_published and c.get("published"):
            continue
        text = unaccent(c.get("title", "") + " " + " ".join(c.get("keywords") or []))
        if any(w in text for w in wanted):
            found.append(c)
    return sorted(found, key=lambda c: (c.get("source_count", 0), c.get("article_count", 0)), reverse=True)


def find_items(text, limit=20):
    """Raw articles by ACCENTED title text, with the cluster each is in
    (cluster_id None = in no cluster yet). Unaccented text finds nothing."""
    res = call("GET", "/story-intelligence/source-items/search", q=text)
    res = res if isinstance(res, list) else res.get("items", res)
    return [
        {"title": i.get("title_raw"), "published_at": i.get("published_at"),
         "url": i.get("canonical_url"), "cluster_id": i.get("current_cluster_id")}
        for i in res[:limit]
    ]


# ---- 2. merge via cluster groups ---------------------------------------------

def list_proposed_groups():
    """Groups the grouping worker already proposed (status=proposed)."""
    return call("GET", "/story-intelligence/cluster-groups", status="proposed")


def group_clusters(seed_id, member_ids, group_type="topic_series", wait=180):
    """Merge clusters the supported way: a cluster group (UI:
    /news-story/cluster-groups). propose(seed) -> add members -> approve,
    which materializes a synthetic cluster with the members' merged fact
    sheet and returns its id; use that id from here on. A member with no
    fact sheet yet makes approve 409, so request one and wait first. The
    matcher may add members of its own (see `members`); there is no
    remove-member route, deselect their facts later.
    """
    g = call("POST", "/story-intelligence/cluster-groups",
             {"seed_cluster_id": seed_id, "group_type": group_type})
    gid = g["group_id"]
    if member_ids:
        call("POST", f"/story-intelligence/cluster-groups/{gid}/members", {"cluster_ids": member_ids})
    detail = call("GET", f"/story-intelligence/cluster-groups/{gid}")
    for m in detail["members"]:
        if not facts(m["cluster_id"])["facts"]:
            call("POST", f"/story-clusters/{m['cluster_id']}/fact-sheet")
    end = time.time() + wait
    while time.time() < end and not all(facts(m["cluster_id"])["facts"] for m in detail["members"]):
        time.sleep(10)
    approved = call("POST", f"/story-intelligence/cluster-groups/{gid}/approve")
    return {"group_id": gid, "cluster_id": approved["materialized_cluster_id"],
            "members": [m["cluster_id"] for m in detail["members"]]}


def add_to_group(group_id, cluster_ids):
    """Grow a proposed or already materialized group (same materialized id).
    Clusters already in another active group are silently dropped."""
    return call("POST", f"/story-intelligence/cluster-groups/{group_id}/members", {"cluster_ids": cluster_ids})


# ---- 3-5. facts, video, SEO, thumbnail -----------------------------------------

def facts(cluster_id):
    return call("GET", f"/story-intelligence/curation/clusters/{cluster_id}/facts")


def preview(cluster_id, fact_ids=None, template_id="short-news"):
    body = {"template_id": template_id}
    if fact_ids:
        body["selected_fact_ids"] = fact_ids
    return call("POST", f"/story-intelligence/clusters/{cluster_id}/video/preview", body)


def create(cluster_id, fact_ids=None, template_id="short-news"):
    body = {"template_id": template_id}
    if fact_ids:
        body["selected_fact_ids"] = fact_ids
    return call("POST", f"/story-intelligence/clusters/{cluster_id}/video/create", body)


def video(cluster_id):
    return call("GET", f"/story-intelligence/clusters/{cluster_id}/video")


def wait_status(cluster_id, want, every=15, timeout=300):
    """Poll GET .../video until status is in `want` or any terminal status.
    Keep `timeout` under ~5 min per call and call again."""
    end = time.time() + timeout
    while time.time() < end:
        job = video(cluster_id)
        if job.get("status") in want or job.get("status") in VIDEO_TERMINAL:
            return job
        time.sleep(every)
    raise TimeoutError(f"{cluster_id}: still {job.get('status')} after {timeout}s")


def script(cluster_id):
    return call("GET", f"/story-intelligence/clusters/{cluster_id}/video/script")


def approve_script(cluster_id):
    return call("POST", f"/story-intelligence/clusters/{cluster_id}/video/approve-script")


def set_seo(cluster_id, title, description=None, tags=None):
    assert len(title) <= 70, "title must be <= 70 chars"
    body = {"title": title}
    if description:
        body["description"] = description
    if tags:
        body["tags"] = tags
    res = call("PUT", f"/story-intelligence/clusters/{cluster_id}/video/seo", body)
    if (res.get("effective") or {}).get("title") != title:
        raise RuntimeError(f"SEO title not applied: {res}")
    return res


def image_candidates(cluster_id):
    """[{url, description}, ...] to pick a thumbnail background from."""
    return call("GET", f"/story-intelligence/clusters/{cluster_id}/video/images/candidates")["cluster_images"]


def set_thumbnail(cluster_id, text, background_image_url):
    """Replace vimo-ai's default thumbnail. On a published video this also
    pushes it to YouTube (result youtube.thumbnail_status == SET)."""
    return call("PUT", f"/story-intelligence/clusters/{cluster_id}/video/thumbnail",
                {"text": text, "background_image_url": background_image_url})


# ---- 6. upload -----------------------------------------------------------------

def channel(channel_id=DEFAULT_CHANNEL):
    chans = call("GET", "/story-intelligence/youtube-channels")
    chans = chans.get("items", chans) if isinstance(chans, dict) else chans
    hits = [c for c in chans if c.get("channel_id") == channel_id]
    if len(hits) != 1:
        raise RuntimeError(f"expected channel {channel_id}, got {len(hits)}: {chans}")
    return hits[0]


def recent_channel_uploads(channel_id=DEFAULT_CHANNEL):
    """Today's auto-publish slots on the channel, newest first: check the
    gap to the last published one before a manual upload (>= 2 h)."""
    slots = call("GET", "/story-intelligence/auto-publish/slots")
    return [s for s in slots if s.get("channel_id") == channel_id]


def upload(cluster_id, channel_id=DEFAULT_CHANNEL):
    """Outward-facing: only after the user confirmed title/channel/public."""
    return call("POST", f"/story-intelligence/clusters/{cluster_id}/video/upload-youtube",
                {"channel_id": channel_id, "platform": "youtube"})


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "find" and len(sys.argv) > 2:
        for c in find_clusters(sys.argv[2], int(sys.argv[3]) if len(sys.argv) > 3 else 2):
            print(c["cluster_id"], c.get("article_count"), c.get("source_count"),
                  c.get("fact_count"), c.get("title"))
    elif cmd == "item":
        for i in find_items(" ".join(sys.argv[2:])):
            print(i["cluster_id"], str(i["published_at"])[:30], i["title"])
    elif cmd == "channel":
        print(json.dumps(channel(*sys.argv[2:3]), ensure_ascii=False, indent=2))
    else:
        sys.exit("use: find <terms> [days] | item <accented title text> | channel [@id]")
