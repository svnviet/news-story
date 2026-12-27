"""Attach the people, organizations and places a fact names to the fact itself.

Article-level `entity_mentions` cannot serve this: they stop at the first 1500
characters of the body, and a stored fact keeps no evidence_id to join on. So
the entity pipeline runs on the fact's own sentence, which covers the whole
article and needs no join.

Each fact gets ``entities``, in order of appearance:

* ``type``  PERSON | ORGANIZATION | LOCATION
* ``text``  the surface in the sentence
* ``name``  the shared name within the sheet: "Phong" -> "Phạm Hồng Phong",
            "UBND TPHCM" -> "Ủy ban nhân dân TP.HCM"
* ``role``  the office stated with a person's name, when there is one
* ``place`` the place inside the phrase: "Chủ tịch Hà Nội" is one PERSON with
            place "Hà Nội", not a mention of the city

Guesses only the NER model makes, with nothing in the sentence to support
them, are left out. The sentence itself is never changed. Linking stays inside
one sheet and refuses to guess: a short name is expanded only when exactly one
full name in the sheet ends with it.
"""

import logging
import re
import threading
import unicodedata
from collections import Counter, OrderedDict, defaultdict
from dataclasses import dataclass

from domain.evidence import EvidenceUnit
from settings.constants import VN_SURNAMES
from settings.entity_lexicon import KNOWN_ORGS, ORG_ACRONYMS

from .place_guard import canonical_place
from pipeline.entity.vocabulary import TYPES, get_vocabulary

logger = logging.getLogger(__name__)

# Facts are ranked; past this many the tail is left without entities so one
# huge cluster cannot stall the worker (~25 ms of NER per sentence).
MAX_FACTS_PER_SHEET = 300
_CACHE_SIZE = 20_000
_TYPES = ("PERSON", "ORGANIZATION", "LOCATION")
# Providers that read the grammar around a name rather than guess from the word.
_PERSON_EVIDENCE = {"person_birth_pattern", "person_pattern", "person_cue", "phrase"}
# Initials ("N.V.T", "T") anonymise a person: never expanded, never a full name.
_INITIALS = re.compile(r"^(?:\w\.)+\w?$|^\w$")
_ACRONYM = re.compile(
    r"(?<![\w&-])(?:"
    + "|".join(re.escape(a) for a in sorted(ORG_ACRONYMS, key=len, reverse=True))
    + r")(?![\w&-])"
)
_FORMS_OF_ADDRESS = {"ông", "bà", "anh", "chị", "bác"}  # not an office
_PROVINCE_WORD = re.compile(r"\btỉnh (?=\w)")


@dataclass(frozen=True)
class _Mention:
    type: str
    text: str
    sources: frozenset
    verified: bool = True
    office: bool = False
    role: str | None = None
    place: str | None = None


def organization_name(text: str) -> str:
    """One spelling per body: acronyms written out, province names unified."""
    full = _ACRONYM.sub(lambda match: ORG_ACRONYMS[match.group()], text)
    full = full.replace("Ủy ban Nhân dân", "Ủy ban nhân dân").replace("Uỷ ban", "Ủy ban")
    return _PROVINCE_WORD.sub("", canonical_place(full))


class _People:
    """The full names of one sheet, and the short forms they explain."""

    def __init__(self, names: set[str], sheet_text: str):
        self.names = names
        self._text = sheet_text

    def __contains__(self, name: str) -> bool:
        return name in self.names

    def full_name(self, text: str) -> str:
        """The one full name ``text`` can stand for, or ``text`` itself."""
        if text in self.names or _INITIALS.match(text):
            return text
        candidates = {
            name for name in self.names if name.endswith(f" {text}")
        } | self._written_names(text)
        # "Thu Hà" and "Đỗ Thu Hà" are one person; two unrelated names are two.
        longest = max(candidates, key=len, default=None)
        if longest is None or not all(longest.endswith(name) for name in candidates):
            return text
        known = [name for name in candidates if name in self.names]
        return max(known, key=len) if known else text

    def _written_names(self, last: str) -> set[str]:
        """Every "Surname (Middle) last" in the sheet, extracted or not, so an
        unnoticed namesake still blocks the link."""
        found = set()
        for match in re.finditer(rf"(?:\w+ ){{1,3}}{re.escape(last)}(?!\w)", self._text):
            words = match.group().split()
            for index in range(len(words) - 1):
                tail = words[index:]
                if tail[0] in VN_SURNAMES - {"Ông"} and all(w[0].isupper() for w in tail):
                    found.add(" ".join(tail))
                    break
        return found


class FactEntityAnnotator:
    def __init__(self, pipeline=None, max_facts: int = MAX_FACTS_PER_SHEET):
        self._pipeline = pipeline
        self.max_facts = max_facts
        # sentence -> mentions. Revisions of a sheet repeat most sentences.
        self._cache: OrderedDict[str, tuple] = OrderedDict()
        self._lock = threading.Lock()

    def annotate(self, facts: list[dict]) -> None:
        """Set ``entities`` on the first ``max_facts`` facts, in place. A
        failure leaves the facts without the field instead of losing the sheet."""
        batch = facts[: self.max_facts]
        try:
            sentences = [
                unicodedata.normalize("NFC", fact.get("sentence") or "") for fact in batch
            ]
            mentions = [self._mentions(sentence) for sentence in sentences]
            people = _People(self._known_people(mentions), " \n ".join(sentences))
            holders = self._office_holders(mentions, people)
            entities = [
                self._with_vocabulary(sentence, self._entities(found, people, holders))
                for sentence, found in zip(sentences, mentions)
            ]
        except Exception:
            logger.exception("fact entity extraction failed; sheet kept without entities")
            return
        for fact, found in zip(batch, entities):
            fact["entities"] = found

    @staticmethod
    def _with_vocabulary(sentence: str, entities: list[dict]) -> list[dict]:
        """Drop what the reviewed dictionary rejects, add the terms it knows."""
        names = {kind: [] for kind in TYPES}
        for entity in entities:
            names.setdefault(entity["type"], []).append(entity["name"])
        vocabulary = get_vocabulary()
        by_name = {(e["type"], e["name"]): e for e in entities}
        result = []
        for kind, values in vocabulary.apply(sentence, names).items():
            for name in values:
                result.append(
                    by_name.get((kind, name)) or {"type": kind, "text": name, "name": name}
                )
        return result

    # -- extraction ---------------------------------------------------------

    @property
    def pipeline(self):
        if self._pipeline is None:
            from pipeline.entity import EntityPipeline

            self._pipeline = EntityPipeline()
        return self._pipeline

    def _mentions(self, sentence: str) -> tuple:
        if not sentence.strip():
            return ()
        with self._lock:
            if sentence in self._cache:
                self._cache.move_to_end(sentence)
                return self._cache[sentence]
        found = self._extract(sentence)
        with self._lock:
            self._cache[sentence] = found
            if len(self._cache) > _CACHE_SIZE:
                self._cache.popitem(last=False)
        return found

    def _extract(self, sentence: str) -> tuple:
        unit = EvidenceUnit(
            evidence_id="fact",
            source_item_id="fact",
            section="body",
            paragraph_index=0,
            sentence_index=0,
            text=sentence,
            start_offset=0,
            end_offset=len(sentence),
            content_hash="",
            extractor_version="fact-entities",
        )
        raw = [m for m in self.pipeline.extract(unit) if m.entity_type in _TYPES]
        inner_places = [
            m
            for m in raw
            if m.entity_type == "LOCATION"
            and m.semantic_scope != "standalone"
        ]
        found = []
        for mention in raw:
            if any(mention is place for place in inner_places):
                continue
            role = mention.role_mentions[0] if mention.role_mentions else None
            spans = [(mention.start, mention.end)]
            if role:
                spans.append((role.start, role.end))
            place = next(
                (
                    p.text
                    for p in inner_places
                    if p.validation_status == "valid"
                    and mention.text not in KNOWN_ORGS  # "New York Times"
                    and any(start <= p.start and p.end <= end for start, end in spans)
                ),
                None,
            )
            found.append(
                _Mention(
                    type=mention.entity_type,
                    text=mention.text,
                    sources=frozenset(mention.candidate_sources),
                    verified=mention.validation_status == "valid",
                    office=mention.entity_subtype == "OFFICE_HOLDER",
                    role=role.text
                    if role and role.text.casefold() not in _FORMS_OF_ADDRESS
                    else None,
                    place=canonical_place(place) if place else None,
                )
            )
        return tuple(found)

    # -- linking inside one sheet -------------------------------------------

    @staticmethod
    def _known_people(all_mentions) -> set[str]:
        """Full names (two words or more) the sheet shows to be people: read as
        a person from the grammar at least once, or starting with a surname
        ("Riêng Minh" is no full name) and tagged so at least as often as not."""
        votes = defaultdict(Counter)
        proven, seen_valid = set(), set()
        for mention in (m for found in all_mentions for m in found):
            if len(mention.text.split()) < 2 or mention.office:
                continue
            votes[mention.text][mention.type] += 1
            if mention.type == "PERSON" and mention.verified:
                seen_valid.add(mention.text)
            if mention.type == "PERSON" and mention.sources & _PERSON_EVIDENCE:
                proven.add(mention.text)
        return proven | {
            text
            for text, count in votes.items()
            if count["PERSON"] >= max(1, count["LOCATION"] + count["ORGANIZATION"])
            and text.split()[0] in VN_SURNAMES
            and text in seen_valid
        }

    @staticmethod
    def _office_holders(all_mentions, people: "_People") -> dict[str, str]:
        """office phrase -> the one person the sheet names in that office."""
        holders = defaultdict(set)
        for mention in (m for found in all_mentions for m in found):
            if mention.type == "PERSON" and mention.role and mention.text in people:
                holders[mention.role.casefold()].add(mention.text)
        return {
            office: names.pop() for office, names in holders.items() if len(names) == 1
        }

    @classmethod
    def _entities(cls, found, people: "_People", holders: dict[str, str]) -> list[dict]:
        entities: dict[tuple, dict] = {}
        for mention in found:
            entity_type, verified = mention.type, mention.verified
            # The NER model types the same name PERSON in one sentence and
            # LOCATION in the next; a gazetteer hit is never overruled.
            if mention.text in people and "dictionary" not in mention.sources:
                entity_type = "PERSON"
            if entity_type == "PERSON":
                if mention.office:
                    name = holders.get(mention.text.casefold(), mention.text)
                else:
                    name = people.full_name(mention.text)
                verified = verified or name in people
            elif entity_type == "ORGANIZATION":
                name = organization_name(mention.text)
            else:
                name = canonical_place(mention.text)
            if not verified:
                continue
            entity = entities.setdefault(
                (entity_type, name),
                {"type": entity_type, "text": mention.text, "name": name},
            )
            for key, value in (("role", mention.role), ("place", mention.place)):
                if value and key not in entity:
                    entity[key] = value
        return list(entities.values())
