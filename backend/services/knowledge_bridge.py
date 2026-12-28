"""story-api reads knowledge from KIE and writes what it meets back to it. What
KIE does not know is left to story-api's own rules and models.

KIE is optional: without ``KIE_URL``, or when it fails, the local dictionary
alone is used and extraction goes on.
"""

import logging

from clients.kie_client import KieClient
from pipeline.entity import observer, vocabulary
from settings.config import KIE_API_KEY, KIE_URL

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
    vocabulary.configure(lambda: reviewed_from(dictionary, kie))
    observer.configure(lambda records: observe_to(dictionary, kie, records))
