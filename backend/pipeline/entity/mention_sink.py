"""Where an article's mentions and assertions are sent. Never allowed to break extraction.

After a failure nothing of that kind is sent for a minute, so a dead receiver costs one timeout,
not one per article; ``send_mentions.py`` sends what was missed. Without ``configure`` nothing is
sent. The two are apart so that a receiver that does not take assertions still gets mentions.
"""

import logging
import time

logger = logging.getLogger(__name__)


class _Sink:
    def __init__(self, what: str):
        self.what, self.writer, self.down_until = what, None, 0.0

    def configure(self, writer) -> None:
        self.writer, self.down_until = writer, 0.0

    def record(self, document: str, version: str, rows: list[dict]) -> bool:
        if self.writer is None or time.monotonic() < self.down_until:
            return False
        try:
            self.writer(document, version, rows)
        except Exception as exc:
            self.down_until = time.monotonic() + 60
            logger.warning("%s not stored: %s", self.what, type(exc).__name__)
            return False
        return True


_mentions, _assertions = _Sink("mentions"), _Sink("assertions")
# ``writer(document, version, rows)``
configure, record = _mentions.configure, _mentions.record
configure_assertions, record_assertions = _assertions.configure, _assertions.record
