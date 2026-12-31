import re

from domain.source_item import EntitySet
from pipeline.entity.vocabulary import get_vocabulary
from settings.constants import (
    ORGANIZATION_KEYWORDS,
    PERSON_TITLE_PREFIXES,
    VN_PROVINCES,
)

from .institution_names import is_institution_after_title, name_start_after_place


class EntityExtractor:
    _person_trailing_noise = {"sáng", "chiều", "tối", "đêm", "ngày", "hôm"}
    _invalid_person_names = {
        "trung",
        "trung ương",
        "thành",
        "tỉnh",
        "thành phố",
        "rịa",  # the place Bà Rịa, not a Mrs Rịa
    }
    _date = re.compile(
        r"\b(?:\d{1,2}[/-]\d{1,2}(?:[/-]\d{2,4})?|\d{1,2}\s+tháng\s+\d{1,2})\b", re.I
    )
    _number = re.compile(
        r"\b\d+(?:[.,]\d+)?(?:\s*(?:%|triệu|tỷ|nghìn|ngàn|đồng|VND|USD))?\b", re.I
    )
    _document_prefixes = (
        "Nghị quyết",
        "Nghị định",
        "Quyết định",
        "Đề án",
        "Thông tư",
        "Chỉ thị",
    )
    _document = re.compile(
        rf"\b(?:{'|'.join(_document_prefixes)})\s+(?:số\s+)?[\wĐ]*\d[\wĐ./-]*",
        re.I,
    )
    # Common lowercase linking syllables inside official Vietnamese org names
    # (e.g. "Bộ Nội vụ", "Ủy ban Thường vụ Quốc hội") that the capitalized-word
    # continuation pattern below would otherwise cut off.
    _org_connectors = ("vụ", "hội", "chính", "quyền", "tra", "hành", "chấp")

    def extract(self, text: str) -> EntitySet:
        people, person_honorifics = self._people_with_honorifics(text)
        organizations = self._remove_contained(
            self._after_prefix(text, ORGANIZATION_KEYWORDS, include_prefix=True)
        )
        locations = [
            place
            for place in VN_PROVINCES
            if re.search(rf"(?<!\w){re.escape(place)}(?!\w)", text, re.I)
        ]
        person_names = {name.casefold() for name in people}
        locations = [
            location
            for location in locations
            if location.casefold() not in person_names
        ]
        names = get_vocabulary().apply(
            text,
            {
                "PERSON": self._unique(people),
                "ORGANIZATION": self._unique(organizations),
                "LOCATION": self._unique(locations),
            },
        )
        return EntitySet(
            people=names["PERSON"],
            person_honorifics=person_honorifics,
            organizations=names["ORGANIZATION"],
            locations=names["LOCATION"],
            numbers=self._unique(self._number.findall(text)),
            dates=self._unique(self._date.findall(text)),
            documents=self._unique(
                match.strip(" ,.;:") for match in self._document.findall(text)
            ),
        )

    def _people_with_honorifics(self, text: str) -> tuple[list[str], dict[str, str]]:
        people: list[str] = []
        honorifics: dict[str, str] = {}
        for prefix in sorted(PERSON_TITLE_PREFIXES, key=len, reverse=True):
            # Word chars only (no ".") so a run of capitalized words can't bleed
            # across a sentence-ending period into the next sentence's capital.
            # Spaces only, never a line break: a title and its summary are different sentences.
            pattern = rf"\b{re.escape(prefix)}[^\S\n]+((?:[A-ZĐ][\wÀ-ỹ-]*[^\S\n]*){{1,6}})"
            for match in re.finditer(pattern, text):
                if is_institution_after_title(text, match.start(1)):
                    continue
                name_start = min(
                    name_start_after_place(text, match.start(1)), match.end(1)
                )
                parts = text[name_start : match.end(1)].strip(" ,.;:").split()
                while parts and parts[-1].casefold() in self._person_trailing_noise:
                    parts.pop()
                name = " ".join(parts)
                if (
                    not name
                    or name.casefold() in self._invalid_person_names
                    or (
                        prefix.casefold() == "bí thư"
                        and name.casefold()
                        in {province.casefold() for province in VN_PROVINCES}
                    )
                ):
                    continue
                people.append(name)
                # The longest matching title wins, e.g. "Phó Thủ tướng"
                # instead of a shorter nested title.
                honorifics.setdefault(name.casefold(), prefix)
        return self._unique(people), honorifics

    @classmethod
    def _after_prefix(
        cls, text: str, prefixes: tuple[str, ...], include_prefix: bool = False
    ) -> list[str]:
        # Continuation word is either a capitalized token, or one of a small set of
        # lowercase linking syllables that Vietnamese official names commonly use
        # (see _org_connectors). The whole tail is optional so a bare keyword like
        # "Chính phủ" / "Quốc hội" is still captured when nothing capitalized follows it.
        connectors = "|".join(re.escape(word) for word in cls._org_connectors)
        continuation = rf"(?:[A-ZĐ][\wÀ-ỹ-]*|{connectors})\b"
        result = []
        for prefix in sorted(prefixes, key=len, reverse=True):
            pattern = rf"\b({re.escape(prefix)}(?:[^\S\n]+{continuation}){{0,6}})"
            for match in re.findall(pattern, text):
                value = match.strip(" ,.;:")
                result.append(value if include_prefix else value[len(prefix) :].strip())
        return result

    @staticmethod
    def _unique(values: list[str]) -> list[str]:
        return list(dict.fromkeys(value.strip() for value in values if value.strip()))

    @classmethod
    def _remove_contained(cls, values: list[str]) -> list[str]:
        unique = cls._unique(values)
        return [
            value
            for value in unique
            if not any(
                value.casefold() != other.casefold()
                and other.casefold().startswith(value.casefold())
                for other in unique
            )
        ]
