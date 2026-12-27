"""Names the extractors found that the dictionary has not reviewed yet.

Buffered and written in batches; never allowed to break or slow extraction
noticeably. Without ``configure`` (tests, tools) nothing is recorded.
"""

import logging
import threading
import time

logger = logging.getLogger(__name__)

_FLUSH_SIZE = 200
_FLUSH_SECONDS = 60
_lock = threading.Lock()
_writer = None
_buffer: dict[tuple[str, str], dict] = {}
_flushed_at = time.monotonic()


def configure(writer) -> None:
    """``writer(records)`` stores ``{type, name, seen, sources, examples}``."""
    global _writer
    with _lock:
        _writer = writer
        _buffer.clear()


def observe(entities: list[dict], text: str, known: dict) -> None:
    """``entities`` of one article: ``{type, canonical, methods}``."""
    if _writer is None:
        return
    with _lock:
        for entity in entities:
            name, kind = entity["canonical"], entity["type"]
            if name in known or len(name) > 120:
                continue
            record = _buffer.setdefault(
                (kind, name), {"type": kind, "name": name, "seen": 0, "sources": set(), "examples": []}
            )
            record["seen"] += 1
            record["sources"].update(entity.get("methods") or [])
            example = _sentence_with(text, name)
            if example and len(record["examples"]) < 3 and example not in record["examples"]:
                record["examples"].append(example)
        due = len(_buffer) >= _FLUSH_SIZE or time.monotonic() - _flushed_at >= _FLUSH_SECONDS
    if due:
        flush()


def flush() -> None:
    global _flushed_at
    with _lock:
        records, writer = list(_buffer.values()), _writer
        _buffer.clear()
        _flushed_at = time.monotonic()
    if not records or writer is None:
        return
    try:
        writer([{**record, "sources": sorted(record["sources"])} for record in records])
    except Exception:
        logger.exception("new entity names not stored")


def _sentence_with(text: str, name: str) -> str:
    at = text.find(name)
    if at < 0:
        return ""
    start = max(text.rfind("\n", 0, at), text.rfind(". ", 0, at)) + 1
    end = min(filter(lambda i: i > at, (text.find("\n", at), text.find(". ", at), len(text))))
    return text[max(start, at - 120) : min(end, at + 120)].strip()
