"""Read-only dry run of football clustering over the crawler's collections.

    python -m football.dry_run [days]

Writes nothing. Prints coverage and group statistics plus a sample of groups,
the numbers section 12 of docs/global-football-clusters-spec.md asks for.
"""

import html
import re
import sys
from collections import Counter
from datetime import datetime, timedelta, timezone

from football.clustering import Article, group_articles
from football.entities import EntityExtractor, build_common_words, fold

_TOKEN = re.compile(r"[^\W\d_]{4,}")


def load_articles(db, days: int | None = None, extractor: EntityExtractor | None = None) -> list[Article]:
    query: dict = {"item_type": "article"}
    if days:
        query["published_at"] = {"$gte": datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=days)}
    items = list(db.football_items.find(query, {"title": 1, "language": 1, "source_id": 1, "published_at": 1}))
    texts: dict[str, str] = {}
    for start in range(0, len(items), 500):
        ids = [i["_id"] for i in items[start:start + 500]]
        for snap in db.football_item_snapshots.find({"item_id": {"$in": ids}}, {"item_id": 1, "text_content": 1}):
            texts[str(snap["item_id"])] = snap.get("text_content") or ""
    extractor = extractor or EntityExtractor(
        common_words=build_common_words([i.get("title") for i in items] + list(texts.values()))
    )
    articles = []
    for item in items:
        if not item.get("published_at") or not item.get("title"):
            continue
        title = html.unescape(item["title"])
        signals = extractor.extract(title, texts.get(str(item["_id"]), ""))
        articles.append(Article(
            str(item["_id"]), item.get("language") or "?", item["source_id"], item["published_at"], title, signals,
            frozenset(_TOKEN.findall(fold(title))),
        ))
    return articles


def summarize(articles: list[Article], groups) -> dict:
    sizes = Counter(min(len(g.members), 6) for g in groups)
    multi_source = [g for g in groups if len(g.sources) >= 2]
    multi_lang = [g for g in groups if len(g.languages) >= 2]
    with_one = sum(1 for a in articles if a.signals.entities)
    with_two = sum(1 for a in articles if len(a.signals.entities) >= 2)
    strong = sum(1 for a in articles if sum(1 for e in a.signals.entities.values() if e.type == "team") >= 1)
    return {
        "articles": len(articles),
        "entity_coverage": {
            "ge1_entity": round(with_one / max(1, len(articles)), 3),
            "ge2_entities": round(with_two / max(1, len(articles)), 3),
            "ge1_team": round(strong / max(1, len(articles)), 3),
        },
        "event_types": dict(Counter(a.signals.event_type for a in articles)),
        "groups": len(groups),
        "group_sizes": dict(sorted(sizes.items())),
        "groups_ge2_sources": len(multi_source),
        "groups_ge2_languages": len(multi_lang),
        "articles_in_multi_source_groups": sum(len(g.members) for g in multi_source),
        "largest_group": max((len(g.members) for g in groups), default=0),
    }


def main(days: int | None = None) -> None:
    from settings import db as settings_db

    db = settings_db.get_db("core")
    articles = load_articles(db, days)
    groups = group_articles(articles)
    stats = summarize(articles, groups)
    for key, value in stats.items():
        print(f"{key}: {value}")
    print("\n-- sample of groups with >= 2 languages (reasons first)")
    shown = 0
    for group in sorted(groups, key=lambda g: (-len(g.languages), -len(g.members))):
        if len(group.languages) < 2:
            continue
        print(f"\n[{len(group.members)} articles | {','.join(group.languages)} | {len(group.sources)} sources] {group.reasons[:2]}")
        for article in group.members[:6]:
            print(f"   {article.language} {article.source_id:<16} {article.published_at:%m-%d %H:%M} {article.signals.event_type:<8} {article.title[:90]}")
        shown += 1
        if shown >= 12:
            break


if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else None)
