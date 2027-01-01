"""story-api reads knowledge from KIE and writes what it meets back to it. What
KIE does not know is left to story-api's own rules and models.

KIE is optional: without ``KIE_URL``, or when it fails, the local dictionary
alone is used and extraction goes on.
"""

import logging

from clients.kie_client import KieClient
from pipeline.clustering import link_evidence
from pipeline.entity import mention_patterns, mention_sink, observer, vocabulary, words
from settings.config import KIE_API_KEY, KIE_URL, LINK_COMMON_SEEN

logger = logging.getLogger(__name__)


def reviewed_from(dictionary, kie) -> list[dict]:
    """The local reviewed names, with KIE's verdict winning where both know one."""
    merged = {(r["type"], r["name"]): r for r in dictionary.reviewed()}
    try:
        merged.update({(r["type"], r["name"]): r for r in kie.reviewed_entities()})
    except Exception as exc:
        logger.warning("KIE not read: %s", type(exc).__name__)
    return list(merged.values())


def observe_to(dictionary, kie, records: list[dict]) -> None:
    dictionary.observe(records)
    try:
        kie.observe_entities(records)
    except Exception as exc:
        logger.warning("KIE not written: %s", type(exc).__name__)


def connect(dictionary, url: str = KIE_URL, api_key: str = KIE_API_KEY) -> None:
    """Configure the extractor's vocabulary and observer."""
    if not (url and api_key):
        vocabulary.configure(dictionary.reviewed)
        observer.configure(dictionary.observe)
        return
    kie = KieClient(url, api_key)
    mention_sink.configure(kie.save_mentions)
    link_evidence.configure(lambda: kie.common_names(LINK_COMMON_SEEN))
    mention_sink.configure_assertions(kie.save_assertions)
    mention_patterns.configure(kie.mention_patterns)
    words.configure(kie.words)
    vocabulary.configure(lambda: reviewed_from(dictionary, kie))
    observer.configure(lambda records: observe_to(dictionary, kie, records))


_down_until = 0.0


def context_verdicts(items: list[dict], kie=None) -> dict:
    """``{(type, name): [verdict, ...]}`` for names KIE holds context rules for. Empty when KIE
    is down: the caller then keeps story-api's own decision. After a failure KIE is not asked
    again for a minute, so a dead KIE costs one timeout, not one per article."""
    global _down_until
    import time

    if not items or time.monotonic() < _down_until:
        return {}
    kie = kie or _default_kie()
    if kie is None:
        return {}
    try:
        rows = [row for start in range(0, len(items), 200)  # most KIE takes at once
                for row in kie.decide_batch(items[start:start + 200])]
    except Exception as exc:
        _down_until = time.monotonic() + 60
        logger.warning("KIE context rules not read, using story-api's own rules: %s", type(exc).__name__)
        return {}
    found: dict = {}
    for r in rows:  # a name asked about in several parts of one text has several rows
        found.setdefault((r["type"], r["name"]), []).extend(v["verdict"] for v in r["verdicts"])
    return found


def _default_kie():
    return KieClient(KIE_URL, KIE_API_KEY, timeout=1.0) if KIE_URL and KIE_API_KEY else None
