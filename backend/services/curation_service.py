"""Curation of long-form (~30 min) stories by a person or Claude.

Read side: a compact cluster catalog and each cluster's facts, small enough
for Claude to browse. Write side: a curated story = central question +
ordered chapters (each drawing on several clusters) + scenes written for
those chapters. `estimate` tells the curator how far the scenes are from the
target duration and where the material is thin.

Everything stays inside this service: no vimo-ai, no LLM call, no video. The
scenes are the deliverable for now.

Grounding rule (same as the rest of the pipeline): a scene is either
"fact_grounded" -- it must cite facts of the story's clusters -- or
"general_knowledge" (background the facts don't state), which is capped as a
share of the narration so the video can't be padded with it.
"""

from datetime import datetime, timedelta, timezone

from pipeline.scripting.duration_validator import ScriptDurationValidator

DEFAULT_TARGET_SECONDS = 1800
MAX_GENERAL_KNOWLEDGE_RATIO = 0.15
GROUNDING_MODES = ("fact_grounded", "general_knowledge")
MAX_CATALOG_LIMIT = 200
MAX_SINCE_DAYS = 365


class CuratedStoryNotFound(LookupError):
    pass


class CurationError(ValueError):
    """Invalid chapters/scenes; the message says what to fix."""


def _words(text):
    return len((text or "").split())


def _seconds(words):
    return round(words / ScriptDurationValidator.WORDS_PER_SECOND, 1)


def _sheet_facts(sheet):
    """Confirmed facts first, then single-source ones, each tagged."""
    facts = []
    for field, status in (("confirmed_facts", "confirmed"), ("single_source_facts", "single_source")):
        for fact in (sheet or {}).get(field) or []:
            facts.append({**fact, "status": fact.get("status") or status})
    return facts


def _fact_text(fact):
    return fact.get("sentence") or fact.get("value") or ""


def _format_cursor(cluster):
    return f"{cluster['last_activity_at'].isoformat()}|{cluster['cluster_id']}"


def _parse_cursor(token):
    if not token:
        return None
    try:
        when, cluster_id = token.rsplit("|", 1)
        return datetime.fromisoformat(when), cluster_id
    except ValueError as exc:
        raise CurationError("after must be the next_after value of the previous page") from exc


class CurationService:
    def __init__(self, clusters, fact_sheets, publications, stories):
        self.clusters = clusters
        self.fact_sheets = fact_sheets
        self.publications = publications
        self.stories = stories

    # -- read side ----------------------------------------------------------

    def catalog(
        self,
        *,
        q=None,
        category_id=None,
        since_days=30,
        status=None,
        min_articles=0,
        min_facts=0,
        exclude_published=False,
        sort="recent",
        limit=50,
        after=None,
    ):
        """sort="recent" pages through every cluster: `limit` is how many
        clusters are scanned per page (filters may return fewer), and
        `next_after` is the cursor for the next page (None when done).
        sort="articles" has no cursor: it over-fetches and returns the top
        `limit` matches."""
        since_days = max(1, min(int(since_days), MAX_SINCE_DAYS))
        limit = max(1, min(int(limit), MAX_CATALOG_LIMIT))
        since = datetime.now(timezone.utc) - timedelta(days=since_days)
        paged = sort == "recent"
        # Without a cursor, over-fetch so post-filters (facts/published) can
        # still fill `limit`.
        fetch = limit if paged else (limit * 3 if (min_facts or exclude_published) else limit)
        rows = self.clusters.search(
            since=since,
            title=q,
            category_id=category_id,
            statuses=[status] if status else None,
            min_articles=min_articles,
            sort=sort,
            limit=fetch,
            after=_parse_cursor(after) if paged else None,
        )
        next_after = _format_cursor(rows[-1]) if paged and len(rows) == fetch else None
        ids = [c["cluster_id"] for c in rows]
        summaries = self.fact_sheets.summaries_for_clusters(ids)
        published = self.publications.published_cluster_ids(ids)
        items = []
        for cluster in rows:
            summary = summaries.get(cluster["cluster_id"]) or {}
            fact_count = summary.get("fact_count", 0)
            if fact_count < min_facts:
                continue
            if exclude_published and cluster["cluster_id"] in published:
                continue
            items.append(
                {
                    "cluster_id": cluster["cluster_id"],
                    "title": cluster.get("canonical_title"),
                    "category_id": cluster.get("category_id"),
                    "status": cluster.get("status"),
                    "is_group": bool(cluster.get("is_group")),
                    "article_count": cluster.get("article_count", 0),
                    "source_count": cluster.get("source_count", 0),
                    "keywords": (cluster.get("keywords") or [])[:8],
                    "entities": cluster.get("entities") or {},
                    "last_activity_at": cluster.get("last_activity_at"),
                    "fact_count": fact_count,
                    "fact_seconds": _seconds(summary.get("fact_words", 0)),
                    "published": cluster["cluster_id"] in published,
                    "possible_followup_of": [
                        f.get("cluster_id") for f in cluster.get("possible_followup_of") or []
                    ],
                }
            )
            if len(items) >= limit:
                break
        return {
            "items": items,
            "count": len(items),
            "scanned": len(rows),
            "since_days": since_days,
            "next_after": next_after,
        }

    def cluster_facts(self, cluster_id):
        cluster = self.clusters.get(cluster_id)
        if not cluster:
            raise CuratedStoryNotFound(f"cluster {cluster_id} not found")
        sheet = self.fact_sheets.get_latest(cluster_id)
        facts = [
            {
                "fact_id": f.get("fact_id"),
                "fact_key": f.get("fact_key"),
                "text": _fact_text(f),
                "status": f.get("status"),
                "event_time": f.get("event_time"),
                "priority": (f.get("priority") or {}).get("level"),
                "independent_source_count": f.get("independent_source_count"),
                # Absent on sheets built before facts carried entities.
                "entities": f.get("entities") or [],
            }
            for f in _sheet_facts(sheet)
        ]
        return {
            "cluster_id": cluster_id,
            "title": cluster.get("canonical_title"),
            "category_id": cluster.get("category_id"),
            "fact_sheet_revision": (sheet or {}).get("revision"),
            "facts": facts,
            "timeline": [
                {k: t.get(k) for k in ("date", "event_time", "description", "fact_id")}
                for t in (sheet or {}).get("timeline") or []
            ],
            "conflicting_facts": (sheet or {}).get("conflicting_facts") or [],
            "unknowns": (sheet or {}).get("unknowns") or [],
            "possible_followup_of": cluster.get("possible_followup_of") or [],
        }

    # -- write side ---------------------------------------------------------

    def create(self, *, title, central_question, target_seconds=None, notes=None, created_by=None, chapters=None):
        if not (title or "").strip() or not (central_question or "").strip():
            raise CurationError("title and central_question are required")
        story = self.stories.create(
            {
                "title": title.strip(),
                "central_question": central_question.strip(),
                "target_seconds": int(target_seconds or DEFAULT_TARGET_SECONDS),
                "notes": notes,
                "created_by": created_by or "claude",
            }
        )
        if chapters:
            story = self.set_chapters(story["curated_id"], chapters)
        return story

    def get(self, curated_id):
        story = self.stories.get(curated_id)
        if not story:
            raise CuratedStoryNotFound(curated_id)
        return story

    def list(self, status=None, limit=50):
        return self.stories.list(status=status, limit=max(1, min(int(limit), 200)))

    def update_meta(self, curated_id, changes):
        self.get(curated_id)
        allowed = {k: v for k, v in changes.items() if k in ("title", "central_question", "target_seconds", "notes", "status") and v is not None}
        if "status" in allowed and allowed["status"] not in ("draft", "ready", "archived"):
            raise CurationError("status must be draft, ready or archived")
        return self.stories.update(curated_id, allowed)

    def delete(self, curated_id):
        if not self.stories.delete(curated_id):
            raise CuratedStoryNotFound(curated_id)

    def set_chapters(self, curated_id, chapters):
        story = self.get(curated_id)
        normalized, seen = [], set()
        all_cluster_ids = {cid for ch in chapters for cid in ch.get("cluster_ids") or []}
        known = self.clusters.get_many(all_cluster_ids)
        missing = sorted(all_cluster_ids - set(known))
        if missing:
            raise CurationError(f"unknown cluster_ids: {', '.join(missing)}")
        for index, chapter in enumerate(chapters, start=1):
            chapter_id = chapter.get("chapter_id") or f"ch_{index:02d}"
            if chapter_id in seen:
                raise CurationError(f"duplicate chapter_id {chapter_id}")
            seen.add(chapter_id)
            if not (chapter.get("title") or "").strip():
                raise CurationError(f"chapter {chapter_id}: title is required")
            normalized.append(
                {
                    "chapter_id": chapter_id,
                    "title": chapter["title"].strip(),
                    "question": (chapter.get("question") or "").strip() or None,
                    "cluster_ids": list(dict.fromkeys(chapter.get("cluster_ids") or [])),
                    "target_seconds": chapter.get("target_seconds"),
                    "notes": chapter.get("notes"),
                }
            )
        orphan = [s["scene_id"] for s in story.get("scenes") or [] if s["chapter_id"] not in seen]
        if orphan:
            raise CurationError(
                f"scenes {', '.join(orphan)} belong to removed chapters; update scenes first"
            )
        return self.stories.update(curated_id, {"chapters": normalized})

    def set_scenes(self, curated_id, scenes):
        """Replaces all scenes. fact_refs are resolved against the latest fact
        sheet of the chapter's clusters and snapshotted (text + fact_key), so a
        later fact-sheet revision can't silently change what a scene cites."""
        story = self.get(curated_id)
        chapters = {c["chapter_id"]: c for c in story.get("chapters") or []}
        if not chapters:
            raise CurationError("define chapters before scenes")
        cluster_ids = {cid for c in chapters.values() for cid in c["cluster_ids"]}
        facts = self._facts_by_cluster(cluster_ids)
        normalized, seen = [], set()
        for index, scene in enumerate(scenes, start=1):
            scene_id = scene.get("scene_id") or f"scene_{index:02d}"
            if scene_id in seen:
                raise CurationError(f"duplicate scene_id {scene_id}")
            seen.add(scene_id)
            chapter = chapters.get(scene.get("chapter_id"))
            if not chapter:
                raise CurationError(f"{scene_id}: unknown chapter_id {scene.get('chapter_id')}")
            mode = scene.get("grounding_mode") or "fact_grounded"
            if mode not in GROUNDING_MODES:
                raise CurationError(f"{scene_id}: grounding_mode must be one of {GROUNDING_MODES}")
            if not (scene.get("narration") or "").strip():
                raise CurationError(f"{scene_id}: narration is required")
            refs = []
            for ref in scene.get("fact_refs") or []:
                cid, fid = ref.get("cluster_id"), ref.get("fact_id")
                if cid not in chapter["cluster_ids"]:
                    raise CurationError(f"{scene_id}: cluster {cid} is not in chapter {chapter['chapter_id']}")
                fact = facts.get(cid, {}).get(fid)
                if not fact:
                    raise CurationError(f"{scene_id}: fact {fid} not found in cluster {cid}")
                refs.append({"cluster_id": cid, "fact_id": fid, "fact_key": fact.get("fact_key"), "text": _fact_text(fact)})
            if mode == "fact_grounded" and not refs:
                raise CurationError(f"{scene_id}: a fact_grounded scene must cite at least one fact")
            normalized.append(
                {
                    "scene_id": scene_id,
                    "chapter_id": chapter["chapter_id"],
                    "headline": (scene.get("headline") or "").strip(),
                    "narration": scene["narration"].strip(),
                    "grounding_mode": mode,
                    "fact_refs": refs,
                    "visual_hint": scene.get("visual_hint"),
                }
            )
        return self.stories.update(curated_id, {"scenes": normalized})

    # -- estimate -----------------------------------------------------------

    def estimate(self, curated_id):
        story = self.get(curated_id)
        chapters = story.get("chapters") or []
        scenes = story.get("scenes") or []
        target = story.get("target_seconds") or DEFAULT_TARGET_SECONDS
        facts = self._facts_by_cluster({cid for c in chapters for cid in c["cluster_ids"]})
        current_keys = {
            (cid, f.get("fact_key") or fid) for cid, by_id in facts.items() for fid, f in by_id.items()
        }

        ref_uses = {}
        for scene in scenes:
            for ref in scene["fact_refs"]:
                key = (ref["cluster_id"], ref.get("fact_key") or ref["fact_id"])
                ref_uses.setdefault(key, []).append(scene["scene_id"])

        default_chapter_target = round(target / len(chapters), 1) if chapters else 0
        chapter_rows = []
        for chapter in chapters:
            chapter_facts = {
                (cid, f.get("fact_key") or fid): f
                for cid in chapter["cluster_ids"]
                for fid, f in facts.get(cid, {}).items()
            }
            chapter_scenes = [s for s in scenes if s["chapter_id"] == chapter["chapter_id"]]
            used = {k for k in chapter_facts if k in ref_uses}
            narration = _seconds(sum(_words(s["narration"]) for s in chapter_scenes))
            chapter_target = chapter.get("target_seconds") or default_chapter_target
            chapter_rows.append(
                {
                    "chapter_id": chapter["chapter_id"],
                    "title": chapter["title"],
                    "cluster_count": len(chapter["cluster_ids"]),
                    "available_facts": len(chapter_facts),
                    "available_fact_seconds": _seconds(sum(_words(_fact_text(f)) for f in chapter_facts.values())),
                    "used_facts": len(used),
                    "unused_facts": len(chapter_facts) - len(used),
                    "scene_count": len(chapter_scenes),
                    "narration_seconds": narration,
                    "target_seconds": chapter_target,
                    "gap_seconds": round(chapter_target - narration, 1),
                }
            )

        total = _seconds(sum(_words(s["narration"]) for s in scenes))
        general = _seconds(sum(_words(s["narration"]) for s in scenes if s["grounding_mode"] == "general_knowledge"))
        ratio = round(general / total, 3) if total else 0.0
        duplicates = {f"{k[0]}:{k[1]}": v for k, v in ref_uses.items() if len(v) > 1}
        stale = sorted({f"{k[0]}:{k[1]}" for k in ref_uses if k not in current_keys})

        warnings = []
        if ratio > MAX_GENERAL_KNOWLEDGE_RATIO:
            warnings.append(
                f"general_knowledge is {ratio:.0%} of narration (max {MAX_GENERAL_KNOWLEDGE_RATIO:.0%}): add facts, not background"
            )
        if duplicates:
            warnings.append(f"{len(duplicates)} facts are the main point of more than one scene")
        if stale:
            warnings.append(f"{len(stale)} cited facts are no longer in the latest fact sheet")
        for row in chapter_rows:
            if row["available_fact_seconds"] < row["target_seconds"] * 0.6:
                warnings.append(
                    f"{row['chapter_id']}: facts cover ~{row['available_fact_seconds']:.0f}s for a {row['target_seconds']:.0f}s target; add clusters"
                )
        return {
            "curated_id": curated_id,
            "revision": story.get("revision"),
            "target_seconds": target,
            "narration_seconds": total,
            "gap_seconds": round(target - total, 1),
            "general_knowledge_seconds": general,
            "general_knowledge_ratio": ratio,
            "words_per_second": ScriptDurationValidator.WORDS_PER_SECOND,
            "chapters": chapter_rows,
            "duplicate_fact_refs": duplicates,
            "stale_fact_refs": stale,
            "warnings": warnings,
        }

    def _facts_by_cluster(self, cluster_ids):
        sheets = self.fact_sheets.latest_for_clusters(cluster_ids)
        return {
            cid: {f.get("fact_id"): f for f in _sheet_facts(sheet)}
            for cid, sheet in sheets.items()
        }
