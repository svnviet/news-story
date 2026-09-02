"""Title normalization helpers used only for event matching.

Raw/display titles are deliberately left untouched.  This module creates a
stable, accent-insensitive representation for lexical and vector comparison.
"""

import re
import unicodedata

EDITORIAL_PREFIX_RE = re.compile(
    r"^\s*(?:n[oó]ng|m[oớ]i|tin\s+(?:n[oó]ng|m[oớ]i)|c[aậ]p\s+nh[aậ]t|"
    r"breaking(?:\s+news)?|video|ảnh|infographic)\s*[:\-–—|]+\s*",
    re.IGNORECASE,
)


def strip_accents(text: str) -> str:
    value = "".join(
        char
        for char in unicodedata.normalize("NFD", text)
        if unicodedata.category(char) != "Mn"
    )
    return value.replace("đ", "d").replace("Đ", "D")


def normalize_title_for_match(text: str | None) -> str:
    """Return a conservative title representation suitable for matching.

    Removing accents is safe here because the original title and extracted
    entities remain available for display and for additional scoring signals.
    """

    value = unicodedata.normalize("NFC", text or "")
    # Publishers often stack more than one label, e.g. "NÓNG - Cập nhật: ...".
    previous = None
    while value != previous:
        previous = value
        value = EDITORIAL_PREFIX_RE.sub("", value)
    value = strip_accents(value).casefold()
    value = re.sub(r"https?://\S+", " ", value)
    value = re.sub(r"[^a-z0-9%]+", " ", value)
    return re.sub(r"\s+", " ", value).strip()
