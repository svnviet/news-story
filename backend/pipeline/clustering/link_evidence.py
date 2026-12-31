"""Do two articles tell one story? (docs/clustering-plan.md)

Linked when they share at least two fact sentences or two names that are not common; an article joins
a cluster when at least ``LINK_SHARE`` of the members compared are linked to it. Title likeness and
category only rank candidates. Which names are common is data, loaded through ``configure``.
"""

import hashlib
import logging
import re
import time
from dataclasses import dataclass

from pipeline.facts.fact_similarity import canonical_names, same_wording
from settings.config import LINK_MIN_NAMES, LINK_MIN_SENTENCES, LINK_SHARE

logger = logging.getLogger(__name__)

_TTL_SECONDS = 600
_loader = None
_common: frozenset[str] | None = None  # never loaded: names are no evidence
_expires = 0.0


def configure(loader) -> None:
    """``loader()`` returns the names too common to say anything about one story."""
    global _loader, _common, _expires
    _loader, _common, _expires = loader, None, 0.0


def common_names() -> frozenset[str] | None:
    global _common, _expires
    if _loader and time.monotonic() >= _expires:
        try:
            _common = frozenset(_loader())
        except Exception as exc:
            logger.warning("common names not loaded, keeping the last ones: %s", type(exc).__name__)
        _expires = time.monotonic() + _TTL_SECONDS
    return _common


@dataclass(frozen=True)
class ArticleKeys:
    names: frozenset
    sentences: tuple  # one set of words per long sentence


def words(sentence: str) -> frozenset:
    return frozenset(re.findall(r"\w+", canonical_names(sentence).lower()))


def article_keys(item, normalizer) -> ArticleKeys:
    text = f"{item.title_raw}. {item.summary_raw or ''}. {(item.content_text or '')[:3000]}"
    entities = normalizer.normalize(text).entities
    common = common_names()
    names = frozenset() if common is None else frozenset(entities.people + entities.organizations) - common
    long = [s for s in re.split(r"(?<=[.!?])\s+|\n", text) if len(s) > 60][:25]
    return ArticleKeys(names, tuple(words(s) for s in long))


def link(left: ArticleKeys, right: ArticleKeys) -> list[str]:
    """Why the two are linked; empty when they are not."""
    reasons = []
    if sum(any(same_wording(a, b) for b in right.sentences) for a in left.sentences) >= LINK_MIN_SENTENCES:
        reasons.append("SHARED_SENTENCES")
    if len(left.names & right.names) >= LINK_MIN_NAMES:
        reasons.append("SHARED_NAMES")
    return reasons


def enough(linked: int, compared: int) -> bool:
    return compared > 0 and linked / compared >= LINK_SHARE


def search_keys(keys: ArticleKeys) -> list[str]:
    """What an article or cluster is found by (``candidate_keys``)."""
    hashed = {hashlib.sha1(" ".join(sorted(s)).encode()).hexdigest()[:16] for s in keys.sentences}
    return sorted({f"n:{name}" for name in keys.names} | {f"s:{h}" for h in hashed})
