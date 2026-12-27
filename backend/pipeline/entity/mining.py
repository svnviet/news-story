"""Find names the corpus repeats and the dictionary does not know yet.

A phrase is proposed when it is seen in many articles and no single next word
almost always follows it: "Bộ Khoa" is always followed by "học", so it is a
piece; "Bộ Khoa học và Công nghệ" is followed by anything, so it is a name.
"""

import re
from collections import Counter, defaultdict

from settings.constants import ORGANIZATION_KEYWORDS, VN_PROVINCES, VN_SURNAMES
from settings.entity_lexicon import COUNTRIES
from settings.entity_seed import GENERIC_ORGANIZATIONS

from .vocabulary import words

_SEGMENT = re.compile(r"[,;:!?()\[\]\"“”‘’|…\n]+|\.(?=\s|$)|\s[-–—]\s")
_MAX_WORDS = 9
_EXTENSION_SHARE = 0.85
_CONNECTORS = {"và", "của", "các", "về", "cho", "tại", "ở", "với", "theo", "là", "để"}
_FORMS_OF_ADDRESS = {"Ông", "Bà", "Anh", "Chị"}
_SURNAMES = VN_SURNAMES - _FORMS_OF_ADDRESS
_HEADS = sorted({tuple(head.split()) for head in ORGANIZATION_KEYWORDS}, key=len)


def _is_person(phrase: tuple) -> bool:
    """Not a club, a title or a country read as a name."""
    name = " ".join(phrase)
    return not (
        name.startswith(("Phó ", "Hà Nội "))
        or phrase[-1] == "FC"
        or any(name.startswith(place + " ") for place in (*COUNTRIES, *VN_PROVINCES))
    )


class TermMiner:
    def __init__(self):
        self.organizations: Counter = Counter()
        self.people: Counter = Counter()
        self.examples: dict = defaultdict(list)

    def add(self, text: str) -> None:
        """Count every phrase of one article once."""
        organizations, people = {}, {}
        for segment in _SEGMENT.split(text or ""):
            tokens = words(segment)
            for i, token in enumerate(tokens):
                for head in _HEADS:
                    if tuple(tokens[i : i + len(head)]) != head:
                        continue
                    for size in range(len(head), min(_MAX_WORDS, len(tokens) - i) + 1):
                        organizations[tuple(tokens[i : i + size])] = segment
                if token in _SURNAMES:
                    size = 1
                    while i + size < len(tokens) and size < 5 and tokens[i + size][0].isupper():
                        size += 1
                    # Skip a tail of an earlier capitalised run.
                    if size >= 3 and (i == 0 or tokens[i - 1] in _FORMS_OF_ADDRESS or not tokens[i - 1][0].isupper()):
                        people[tuple(tokens[i : i + size])] = segment
        for counter, found, kind in (
            (self.organizations, organizations, "ORGANIZATION"),
            (self.people, people, "PERSON"),
        ):
            for phrase, segment in found.items():
                counter[phrase] += 1
                key = (kind, phrase)
                if len(self.examples[key]) < 3:
                    self.examples[key].append(segment.strip()[:200])

    def candidates(self, min_count: int = 8) -> list[dict]:
        longest_next: Counter = Counter()
        for phrase, count in self.organizations.items():
            prefix = phrase[:-1]
            longest_next[prefix] = max(longest_next[prefix], count)
        heads = set(_HEADS)
        result = []
        people = [
            phrase for phrase, count in self.people.items()
            if count >= min_count and _is_person(phrase)
        ]
        for phrase, count in self.organizations.items():
            if (
                count < min_count
                or phrase in heads
                or " ".join(phrase) in GENERIC_ORGANIZATIONS
                # A body followed by its head's name: "Chính phủ Lê Minh Hưng".
                or any(phrase[-len(p):] == p and len(phrase) > len(p) for p in people)
                or len(phrase) < 2
                or phrase[-1] in _CONNECTORS
                or longest_next[phrase] >= _EXTENSION_SHARE * count
                # A name has a capital somewhere after its head, or is short.
                or (len(phrase) > 4 and not any(w[0].isupper() for w in phrase[1:]))
            ):
                continue
            result.append(self._record("ORGANIZATION", phrase, count))
        for phrase in people:
            result.append(self._record("PERSON", phrase, self.people[phrase]))
        return sorted(result, key=lambda record: -record["count"])

    def _record(self, kind, phrase, count) -> dict:
        return {
            "name": " ".join(phrase),
            "type": kind,
            "count": count,
            "examples": self.examples[(kind, phrase)],
        }
