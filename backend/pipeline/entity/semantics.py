import re
from enum import StrEnum

from .phrases import is_office_phrase


class EntitySubtype(StrEnum):
    GOVERNMENT_BODY = "GOVERNMENT_BODY"
    COMPANY = "COMPANY"
    UNIVERSITY = "UNIVERSITY"
    # "Chủ tịch Hà Nội": a person meant by the office, not by name.
    OFFICE_HOLDER = "OFFICE_HOLDER"


class EntitySemanticResolver:
    """Assign conservative subtypes without changing the base entity type."""

    _organization_patterns = (
        (
            EntitySubtype.GOVERNMENT_BODY,
            re.compile(
                r"^(?:Bộ(?:\s+Tư lệnh)?|Cục|Tổng cục|Sở|UBND|HĐND|"
                r"Ủy ban nhân dân|Hội đồng nhân dân|Công an)(?:\s|$)",
                re.IGNORECASE,
            ),
        ),
        (
            EntitySubtype.UNIVERSITY,
            re.compile(
                r"^(?:Trường\s+Đại học|Đại học|Học viện)(?:\s|$)", re.IGNORECASE
            ),
        ),
        (
            EntitySubtype.COMPANY,
            re.compile(r"^(?:Công ty|Tập đoàn)(?:\s|$)", re.IGNORECASE),
        ),
    )

    def resolve_subtype(self, text: str, entity_type: str | None) -> str | None:
        if entity_type == "PERSON" and is_office_phrase(text):
            return EntitySubtype.OFFICE_HOLDER.value
        if entity_type != "ORGANIZATION":
            return None
        for subtype, pattern in self._organization_patterns:
            if pattern.search(text.strip()):
                return subtype.value
        return None
