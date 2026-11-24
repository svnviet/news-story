"""Group football articles about the same event, across languages. Pure.

An edge joins two articles when their time, event type and entities agree:
within WINDOW_HOURS, compatible event types, enough shared entity weight, and
no contradicting score. Same-language titles that also look alike (TF-IDF) get
a lower entity bar. Edges are applied strongest first and a group never grows
past MAX_GROUP_SIZE, so one popular club cannot swallow its whole week.
Every join keeps its reasons (like gov_join_reasons) so a person can audit it.
"""

from dataclasses import dataclass, field
from datetime import datetime, timedelta

from football.entities import ArticleSignals

WINDOW_HOURS = 48
MIN_SHARED_WEIGHT = 1.5  # e.g. two teams, or a team and two people
MIN_SHARED_TEAM_WEIGHT = 1.0  # a person alone is a topic (a coach talks about everything), not an event
MIN_SHARED_WEIGHT_SIMILAR_TITLE = 1.0
TITLE_SIMILARITY = 0.5
MAX_GROUP_SIZE = 15
GROUP_CORE_SHARE = 0.4  # an entity is part of a group's core when this share of its members has it
MIN_CORE_WEIGHT = 1.5  # two groups only merge when their cores overlap by this much


@dataclass
class Article:
    article_id: str
    language: str
    source_id: str
    published_at: datetime
    title: str
    signals: ArticleSignals
    title_tokens: frozenset = frozenset()


@dataclass
class Group:
    members: list[Article]
    reasons: list[str] = field(default_factory=list)

    @property
    def languages(self) -> list[str]:
        return sorted({a.language for a in self.members})

    @property
    def sources(self) -> list[str]:
        return sorted({a.source_id for a in self.members})


def _compatible(a: str, b: str) -> bool:
    return a == b or "other" in (a, b)


def _shared_weight(a: Article, b: Article) -> tuple[float, float, list[str]]:
    """(total weight, team weight, shared keys)."""
    shared = set(a.signals.entities) & set(b.signals.entities)
    # An entity in both titles is stronger evidence than one only in the lead.
    total = team = 0.0
    for key in shared:
        entity = a.signals.entities[key]
        in_titles = key in a.signals.title_entities and key in b.signals.title_entities
        value = entity.weight * (1.0 if in_titles else 0.75)
        total += value
        if entity.type == "team":
            team += value
    return total, team, sorted(shared)


def _scores_conflict(a: Article, b: Article) -> bool:
    return bool(a.signals.scores and b.signals.scores and not (a.signals.scores & b.signals.scores))


def _similar_titles(a: Article, b: Article) -> float:
    if a.language != b.language or not a.title_tokens or not b.title_tokens:
        return 0.0
    return len(a.title_tokens & b.title_tokens) / len(a.title_tokens | b.title_tokens)


class _Groups:
    def __init__(self, articles):
        self.parent = {a.article_id: a.article_id for a in articles}
        self.size = {a.article_id: 1 for a in articles}
        self.reasons: dict[str, list[str]] = {a.article_id: [] for a in articles}
        # entity key -> number of members having it, per group root; stops chains of weak links
        self.profile = {a.article_id: {k: 1 for k in a.signals.entities} for a in articles}
        self.weights = {k: e.weight for a in articles for k, e in a.signals.entities.items()}

    def _core_overlap(self, ra, rb) -> float:
        total = 0.0
        for key, count_a in self.profile[ra].items():
            if count_a / self.size[ra] >= GROUP_CORE_SHARE and self.profile[rb].get(key, 0) / self.size[rb] >= GROUP_CORE_SHARE:
                total += self.weights[key]
        return total

    def find(self, x):
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def union(self, a, b, reason) -> bool:
        ra, rb = self.find(a), self.find(b)
        if ra == rb:
            return True
        if self.size[ra] + self.size[rb] > MAX_GROUP_SIZE:
            return False
        if (self.size[ra] > 1 or self.size[rb] > 1) and self._core_overlap(ra, rb) < MIN_CORE_WEIGHT:
            return False
        if self.size[ra] < self.size[rb]:
            ra, rb = rb, ra
        self.parent[rb] = ra
        self.size[ra] += self.size[rb]
        for key, count in self.profile.pop(rb).items():
            self.profile[ra][key] = self.profile[ra].get(key, 0) + count
        self.reasons[ra] += self.reasons.pop(rb) + [reason]
        return True


def group_articles(articles: list[Article]) -> list[Group]:
    by_entity: dict[str, list[int]] = {}
    for index, article in enumerate(articles):
        for key, entity in article.signals.entities.items():
            if entity.type != "competition":  # a league is not an event
                by_entity.setdefault(key, []).append(index)

    window = timedelta(hours=WINDOW_HOURS)
    candidates: set[tuple[int, int]] = set()
    for indexes in by_entity.values():
        if len(indexes) > 400:  # a hub entity ("Real Madrid") pairs through its rarer co-entities instead
            continue
        for i, left in enumerate(indexes):
            for right in indexes[i + 1:]:
                candidates.add((min(left, right), max(left, right)))

    edges = []
    for i, j in candidates:
        a, b = articles[i], articles[j]
        if abs(a.published_at - b.published_at) > window:
            continue
        if not _compatible(a.signals.event_type, b.signals.event_type) or _scores_conflict(a, b):
            continue
        weight, team_weight, shared = _shared_weight(a, b)
        similarity = _similar_titles(a, b)
        agreeing_number = bool(a.signals.scores & b.signals.scores or a.signals.fees & b.signals.fees)
        both_unspecific = a.signals.event_type == b.signals.event_type == "other"
        person_weight = sum(
            a.signals.entities[k].weight for k in shared if a.signals.entities[k].type == "person"
        )
        # Two "other" articles about the same club are a topic, not an event:
        # they also need a shared person, score or fee to be the same story.
        if (weight >= MIN_SHARED_WEIGHT and team_weight >= MIN_SHARED_TEAM_WEIGHT
                and (not both_unspecific or person_weight > 0 or agreeing_number)):
            reason = "shared_entities"
        elif weight >= MIN_SHARED_WEIGHT_SIMILAR_TITLE and similarity >= TITLE_SIMILARITY:
            reason = "similar_title"
        else:
            continue
        # an event type that matches exactly, and an agreeing score or fee, make the edge stronger
        bonus = (0.5 if a.signals.event_type == b.signals.event_type != "other" else 0.0)
        bonus += 0.5 if a.signals.scores & b.signals.scores else 0.0
        bonus += 0.5 if a.signals.fees & b.signals.fees else 0.0
        edges.append((weight + bonus + similarity, i, j, f"{reason}:{','.join(shared[:4])}"))

    edges.sort(key=lambda e: -e[0])
    groups = _Groups(articles)
    for _score, i, j, reason in edges:
        groups.union(articles[i].article_id, articles[j].article_id, reason)

    members: dict[str, list[Article]] = {}
    for article in articles:
        members.setdefault(groups.find(article.article_id), []).append(article)
    out = []
    for root, group_members in members.items():
        group_members.sort(key=lambda a: a.published_at)
        out.append(Group(group_members, groups.reasons.get(root, [])))
    return out
