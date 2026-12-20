"""Quality gate for the facts a case dossier pulls from its clusters' fact
sheets, run BEFORE consolidation.

Why it exists: the fact extractor (pipeline/facts/local_fact_extractor.py)
deliberately does no semantic parsing -- every sentence of an article's
title, summary and lead becomes a "fact". So fact sheets carry cut sentences
("Khi phát hiện kho hàng giả, B."), markup lines (">>> Mời độc giả xem
thêm", "PV: ..."), headlines, and "related news" teasers from other stories.
Inside one cluster those are noise; a dossier merges ~20 clusters, so it
multiplies them. This gate drops them for the dossier only (the fact sheets
themselves are untouched) and records why in `dropped`.

Two kinds of check:
* structural -- looks only at the sentence (cheap, no false positives on
  topic);
* topical -- a sentence must share a case-specific token with the case."""

import re

MIN_WORDS = 6

_MARKUP_PREFIXES = (">>>", "pv:", "- ", "• ", "(", "ảnh:", "nguồn:", "video:")
_BOILERPLATE = ("mời độc giả", "xem thêm", "ảnh cắt từ", "bấm vào", "đọc thêm", " | ")
# Sentence ends at a single capital initial ("... nhân vật B.").
_ENDS_AT_INITIAL = re.compile(r"(?<![\wÀ-ỹ])[A-ZĐ]\.\s*$")
_TERMINAL = (".", "!", "?", "”", '"', "’", "'", ")", "…", ";")

_WORD = re.compile(r"\w+")


def structural_problem(sentence: str) -> str | None:
    """Reason the sentence is not a usable standalone fact, else None."""
    text = sentence.strip()
    low = text.casefold()
    if len(text.split()) < MIN_WORDS:
        return "too_short"
    if low.startswith(_MARKUP_PREFIXES):
        return "markup"
    if any(marker in low for marker in _BOILERPLATE):
        return "boilerplate"
    if text[0].islower():
        return "fragment"
    if _ENDS_AT_INITIAL.search(text):
        return "cut_at_initial"
    if not text.endswith(_TERMINAL):
        # Headlines carry no closing punctuation; a lead-in ends with ':'.
        return "headline_or_lead_in"
    return None


class TopicGate:
    """A sentence is on topic when it carries at least one of the case's
    distinctive tokens (see LegalCaseRelatedFinder: the seed's rare tokens --
    names and case terms). Compared with accents kept: stripping them makes
    "tổ" (team) collide with "tố" (as in khởi tố), which let a traffic-police
    teaser pass. The cost is that a nameless true sentence ("khoảng 40 người
    tham gia") is dropped here; every such claim in practice also appears
    with a name in another cluster, and consolidation keeps that wording."""

    def __init__(self, case_tokens: set[str]):
        self.case_tokens = {t.casefold() for t in case_tokens}

    def is_on_topic(self, sentence: str) -> bool:
        return bool(set(_WORD.findall(sentence.casefold())) & self.case_tokens)
