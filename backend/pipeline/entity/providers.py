import re
import unicodedata

from domain.evidence import EvidenceUnit
from pipeline.entity import context_rules
from pipeline.geocoding.geo_resolver import GeoResolver
from settings import entity_lexicon as lex
from settings.constants import (
    ORGANIZATION_CONNECTORS,
    ORGANIZATION_KEYWORDS,
    PERSON_NAME_TRAILING_NOISE,
    PERSON_NAME_TRAILING_PHRASES,
    PERSON_ROLE_CONTINUATIONS,
    PERSON_ROLE_PREFIX_MODIFIERS,
    PERSON_TITLE_PREFIXES,
    VN_PROVINCES,
    VN_SURNAMES,
)
from underthesea import ner

from .candidates import RawCandidate
from .phrases import alternatives, is_inside_a_name

_BIRTH_NAME_WINDOW = 80  # characters read back from a birth year

# Candidate providers only ever *propose* spans -- they never decide the final
# type or merge a role into a name. That decision is made later by boundary/
# type resolution (entity/pipeline.py), using agreement across providers.
# None of these providers touch preprocessing/entity_extractor.py; they are a
# parallel, independent, offset-aware implementation (design report layer A-C).


class DictionaryProvider:
    """Locations only for now: the domestic VN_PROVINCES gazetteer (already
    curated, just replayed here with offsets) fused with GeoResolver's
    international/ISO coverage. There is no curated organization-name
    gazetteer yet -- PatternProvider/NerProvider are the org sources today.
    """

    def __init__(self, geo_resolver: GeoResolver | None = None):
        self.geo_resolver = geo_resolver or GeoResolver(db=None)

    def find(self, evidence: EvidenceUnit) -> list[RawCandidate]:
        text = evidence.text
        candidates = []
        for province in VN_PROVINCES:
            for match in re.finditer(
                rf"(?<!\w){re.escape(province)}(?!\w)", text, re.I
            ):
                candidates.append(
                    RawCandidate(
                        text=match.group(),
                        start=match.start(),
                        end=match.end(),
                        entity_type="LOCATION",
                        source="dictionary",
                        score=0.85,
                    )
                )
        for location in self.geo_resolver.find_mentions(text):
            aliases = dict.fromkeys(
                filter(
                    None,
                    [
                        location.get("canonical_name"),
                        location.get("matched_alias"),
                        *location.get("matched_aliases", []),
                        *location.get("aliases", []),
                    ],
                )
            )
            # Curated project aliases are authoritative full surfaces. Give
            # them parity with high-confidence contextual rules so overlap
            # resolution prefers the longer approved form (for example
            # "Thành phố Hồ Chí Minh") over its contained short alias.
            score = 0.99 if location.get("source") == "project_aliases" else 0.88
            for alias in aliases:
                for match in re.finditer(rf"(?<!\w){re.escape(alias)}(?!\w)", text):
                    if not context_rules.is_country(match.group().casefold(), text, match.start()):
                        continue
                    candidates.append(
                        RawCandidate(
                            text=match.group(),
                            start=match.start(),
                            end=match.end(),
                            entity_type="LOCATION",
                            source="dictionary",
                            score=score,
                            geo=location,
                        )
                    )
        return self._dedup(candidates)

    @staticmethod
    def _dedup(candidates: list[RawCandidate]) -> list[RawCandidate]:
        best: dict[tuple[int, int], RawCandidate] = {}
        for candidate in candidates:
            key = (candidate.start, candidate.end)
            if key not in best or candidate.score > best[key].score:
                best[key] = candidate
        return list(best.values())


class PatternProvider:
    """Offset-aware replay of the PERSON_TITLE_PREFIXES / ORGANIZATION_KEYWORDS
    rules, kept deliberately separate from preprocessing/entity_extractor.py:
    the role/title is captured as its own span (role_span) instead of being
    absorbed into the person's name, and the organization continuation adds
    "và" to the allowed connectors so two capitalized org fragments joined by
    "và" (e.g. "Bo Tai chinh va Ngan hang Nha nuoc") are not cut at "và".

    All the hand-tuned word/phrase lists this class depends on
    (PERSON_TITLE_PREFIXES, PERSON_ROLE_CONTINUATIONS, PERSON_NAME_TRAILING_NOISE,
    ORGANIZATION_KEYWORDS, ORGANIZATION_CONNECTORS) live in story_intelligence/constants.py.
    A new truncation/false-positive case like this one is almost always fixable by adding
    one entry to the relevant list there, not by touching this regex.

    This is a narrow fix, not general Vietnamese noun-phrase boundary
    detection: a compound name/title with an *unlisted* lowercase interior
    syllable still truncates, because that syllable is neither capitalized nor
    in the relevant connector/continuation list. POS-tagging was evaluated as
    a fix and rejected for now: underthesea's generic tagger mislabels
    "Phat trien" as a verb in "Bo Nong nghiep va Phat trien Nong thon", which
    would truncate the same way. Full compound ministry/agency names need a
    curated org gazetteer (dictionary provider), not a smarter regex.
    """

    # Longest-first so a multi-word continuation ("Quốc hội") is preferred over any
    # single-word prefix of it before falling back to the empty (no continuation) case.
    _role_continuation_alt = "|".join(
        re.escape(word)
        for word in sorted(PERSON_ROLE_CONTINUATIONS, key=len, reverse=True)
    )
    _role_prefix_modifier_alt = "|".join(
        re.escape(word)
        for word in sorted(PERSON_ROLE_PREFIX_MODIFIERS, key=len, reverse=True)
    )
    # Longest (most words) first, so e.g. a 3-word trailing phrase is tried before any
    # 2-word phrase that happens to be its suffix.
    _trailing_phrases = sorted(
        (tuple(phrase.casefold().split()) for phrase in PERSON_NAME_TRAILING_PHRASES),
        key=len,
        reverse=True,
    )

    # A birth year or an age right after a capitalised run marks a person:
    # "Phạm Hồng Phong (SN 1979", "Nguyễn Đăng Đức SN 2002", "Lê Văn A (35 tuổi".
    # Crime reports introduce almost everyone this way, while the NER model
    # often types the same name LOCATION. Two words minimum: a lone "Đức" or
    # "Phong" is left to the other providers.
    _birth_marker = re.compile(
        r"(?:\s{0,3}[(,]\s{0,3}|\s{1,3})"
        r"(?:(?:SN|sinh\s{1,3}năm)\s{0,3}:?\s{0,3}(?P<year>19\d{2}|20[0-2]\d)"
        r"|\d{1,2}\s{1,3}tuổi)(?!\w)"
    )
    _place_names = set(VN_PROVINCES) | set(lex.COUNTRIES) | set(lex.FOREIGN_CITIES)
    _place_context = re.compile(
        r"(?:người|công dân|quốc tịch|gốc|tỉnh|xã|phường|huyện|quận|thôn|tại|ở)\s+$", re.I
    )
    _name_words_before = re.compile(r"(?:(?<![\w-])[^\W\d_]+ ?){1,5}$")

    def find(self, evidence: EvidenceUnit) -> list[RawCandidate]:
        return (
            self._people(evidence.text)
            + self._people_with_birth(evidence.text)
            + self._organizations(evidence.text)
        )

    @classmethod
    def _people_with_birth(cls, text: str) -> list[RawCandidate]:
        candidates = []
        titles = alternatives(
            set(PERSON_TITLE_PREFIXES)
            | set(lex.TITLE_ACRONYMS)
            | set(VN_PROVINCES)
            | set(lex.COUNTRIES) - set(lex.AMBIGUOUS_COUNTRIES)
            | set(lex.NOT_NAME_WORDS) - VN_SURNAMES
        )
        for marker in cls._birth_marker.finditer(text):
            end = marker.start()
            window_start = max(0, end - _BIRTH_NAME_WINDOW)
            before = cls._name_words_before.search(text[window_start:end])
            if not before:
                continue
            # "Lễ Giáng sinh năm 2026", "lễ Phục sinh năm 2025": a holiday.
            if marker.group("year") and before.group().split()[-1] in ("Giáng", "Phục"):
                continue
            # Keep the capitalised words nearest the marker. Case is tested per
            # word: a regex range over Vietnamese letters mixes both cases.
            start = end
            for word in reversed(list(re.finditer(r"\S+", before.group()))):
                if not word.group()[0].isupper():
                    break
                start = window_start + before.start() + word.start()
            # "Hà Nội Bà Sương", "Theo NSND Trịnh Kim Chi": places, titles and
            # opening words in front are not part of the name.
            while True:
                lead = re.match(rf"(?:{titles})\s+", text[start:end])
                if not lead:
                    break
                start += lead.end()
            name = text[start:end]
            if len(name.split()) < 2 or name in cls._place_names:
                continue
            # "một người Ấn Độ, 35 tuổi": a nationality or a place, not a name.
            if cls._place_context.search(text[max(0, start - 20) : start]):
                continue
            candidates.append(
                RawCandidate(
                    text=text[start:end],
                    start=start,
                    end=end,
                    entity_type="PERSON",
                    source="person_birth_pattern",
                    score=1.0,
                )
            )
        return candidates

    @classmethod
    def _strip_trailing_noise(cls, words: list) -> list:
        """Drop trailing words swept in from the next clause/sentence (see
        PERSON_NAME_TRAILING_PHRASES / PERSON_NAME_TRAILING_NOISE for why phrases and
        single words are kept as separate, differently-risky lists)."""
        while words:
            tail = [word.group().casefold() for word in words]
            phrase_match = next(
                (
                    phrase
                    for phrase in cls._trailing_phrases
                    if len(phrase) <= len(tail) and tail[-len(phrase) :] == list(phrase)
                ),
                None,
            )
            if phrase_match:
                del words[len(words) - len(phrase_match) :]
                continue
            if words[-1].group().casefold() in PERSON_NAME_TRAILING_NOISE:
                words.pop()
                continue
            break
        return words

    def _people(self, text: str) -> list[RawCandidate]:
        candidates = []
        # Chained (zero or more): "Quốc hội" then "Lào" both absorb into the role in
        # sequence for "Chủ tịch Quốc hội Lào ...". Atomic ((?>...)) so that when a title +
        # continuation is used anaphorically with no name after it (e.g. "Chủ tịch Quốc hội
        # dẫn đầu đoàn..." referring back to someone already named earlier), the regex
        # engine can't backtrack into consuming *less* of the continuation just to salvage a
        # match -- without this, backtracking would "succeed" by treating the continuation's
        # own capitalized head word ("Quốc") as the person's name, reproducing the original
        # truncation bug in a different sentence shape (verified: Python 3.11+ required).
        continuation = (
            rf"(?>(?:\s+(?:{self._role_continuation_alt}))*)"
            if PERSON_ROLE_CONTINUATIONS
            else ""
        )
        # Leading modifier ("cố ...") sits before the prefix and is still part of the role.
        modifier = (
            rf"(?:(?:{self._role_prefix_modifier_alt})\s+)?"
            if PERSON_ROLE_PREFIX_MODIFIERS
            else ""
        )
        for prefix in sorted(PERSON_TITLE_PREFIXES, key=len, reverse=True):
            # modifier/continuation let the ROLE span absorb a known leading modifier
            # ("cố") and/or compound-title tail (e.g. "Quốc hội" in "Chủ tịch Quốc hội
            # Trần Thanh Mẫn") before the name capture starts, so the name regex's
            # capitalized-word-run requirement doesn't stop at a lowercase interior word
            # and mistake its capitalized head ("Quốc") for the person's name. See
            # PERSON_ROLE_CONTINUATIONS / PERSON_ROLE_PREFIX_MODIFIERS.
            pattern = rf"\b({modifier}{re.escape(prefix)}{continuation})\s+((?:[A-ZĐ][\wÀ-ỹ-]*\s*){{1,6}})"
            for match in re.finditer(pattern, text):
                role_start, role_end = match.start(1), match.end(1)
                if prefix in ("Anh", "Bà", "Ông", "Bác", "Chị") and is_inside_a_name(
                    text, role_start
                ):
                    continue
                name_start, name_end = match.start(2), match.end(2)
                words = self._strip_trailing_noise(
                    list(re.finditer(r"\S+", text[name_start:name_end]))
                )
                if not words:
                    continue
                start, end = name_start + words[0].start(), name_start + words[-1].end()
                candidates.append(
                    RawCandidate(
                        text=text[start:end],
                        start=start,
                        end=end,
                        entity_type="PERSON",
                        source="person_pattern",
                        score=0.70,
                        role_span=(text[role_start:role_end], role_start, role_end),
                    )
                )
        return candidates

    def _organizations(self, text: str) -> list[RawCandidate]:
        candidates = []
        connectors = "|".join(re.escape(word) for word in ORGANIZATION_CONNECTORS)
        provinces = "|".join(
            re.escape(name) for name in sorted(VN_PROVINCES, key=len, reverse=True)
        )
        # "UBND tỉnh Thanh Hóa Nguyễn Văn Thi" / "UBND tỉnh Đỗ Minh Tuấn": the
        # office holder's name follows with no punctuation. End the span after
        # the province, or after "tỉnh" when a full name comes next.
        swallowed_name = re.compile(
            rf"(?P<keep>^.*?\btỉnh\s+(?:{provinces}))(?:\s+[^\W\d_]+){{2,}}$"
            rf"|(?P<bare>^.*?\btỉnh)(?!\s+(?:{provinces})(?!\w))(?:\s+[^\W\d_]+){{3,}}$"
        )
        continuation = rf"(?:[A-ZĐ][\wÀ-ỹ-]*|{connectors})\b"
        for prefix in sorted(ORGANIZATION_KEYWORDS, key=len, reverse=True):
            pattern = rf"\b({re.escape(prefix)}(?:\s+{continuation}){{0,10}})"
            for match in re.finditer(pattern, text):
                start = match.start(1)
                stripped = match.group(1).rstrip(" ,.;:")
                holder = swallowed_name.match(stripped)
                if holder:
                    stripped = holder.group("keep") or holder.group("bare")
                end = start + len(stripped)
                candidates.append(
                    RawCandidate(
                        text=text[start:end],
                        start=start,
                        end=end,
                        entity_type="ORGANIZATION",
                        source="org_pattern",
                        score=0.70,
                    )
                )
        return candidates


_NER_TYPE_MAP = {"PER": "PERSON", "ORG": "ORGANIZATION", "LOC": "LOCATION"}


class NerProvider:
    """underthesea NER per EvidenceUnit. Lowest trust of the three providers
    (score 0.55) -- it is a secondary signal for boundary/type resolution to
    arbitrate with, not an authority on its own.
    """

    def find(self, evidence: EvidenceUnit) -> list[RawCandidate]:
        text = evidence.text
        normalized_text, offset_map = self._normalized_text_with_offsets(text)
        try:
            tagged = ner(normalized_text)
        except Exception:
            return []
        candidates: list[RawCandidate] = []
        cursor = 0
        group_start = group_end = None
        group_type = None

        def emit():
            nonlocal group_start, group_end, group_type
            if group_start is not None and group_type in _NER_TYPE_MAP:
                start = offset_map[group_start][0]
                end = offset_map[group_end - 1][1]
                candidates.append(
                    RawCandidate(
                        text=text[start:end],
                        start=start,
                        end=end,
                        entity_type=_NER_TYPE_MAP[group_type],
                        source="ner",
                        score=0.55,
                    )
                )
            group_start = group_end = group_type = None

        for token, _pos, _chunk, label in tagged:
            token = unicodedata.normalize("NFC", token)
            found = normalized_text.find(token, cursor)
            if found == -1:
                emit()
                continue
            token_start, token_end = found, found + len(token)
            cursor = token_end
            if label == "O":
                emit()
                continue
            label_type = label.split("-", 1)[1]
            if label.startswith("B-") or label_type != group_type:
                emit()
                group_start = token_start
            group_end, group_type = token_end, label_type
        emit()
        return candidates

    @staticmethod
    def _normalized_text_with_offsets(text: str):
        """Normalize grapheme clusters while retaining source-text offsets."""
        parts = []
        offset_map = []
        index = 0
        while index < len(text):
            end = index + 1
            while end < len(text) and unicodedata.combining(text[end]):
                end += 1
            normalized = unicodedata.normalize("NFC", text[index:end])
            parts.append(normalized)
            offset_map.extend((index, end) for _ in normalized)
            index = end
        return "".join(parts), offset_map
