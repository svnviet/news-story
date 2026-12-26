"""Veto for every step that treats two similar sentences as one fact.

"Công an tỉnh Cà Mau giữ vững an ninh trật tự" and "Công an tỉnh Hưng Yên giữ
vững an ninh trật tự" share nearly all their words, so token overlap alone
drops one of them -- and with it a whole province's fact. When both sentences
name a province and neither set of provinces contains the other, they are
about different places and must both survive.

One-sided mentions never veto: a shorter paraphrase often leaves the place out.
Pure string matching on the province list; case-sensitive, because lower-case
"hòa bình" is the word peace.
"""

import re
import unicodedata

from settings.constants import VN_PROVINCES

# Spellings seen in the press that VN_PROVINCES does not list, by province.
_ALIASES = {
    "TP.HCM": ("TPHCM", "TP. HCM", "TP Hồ Chí Minh", "TP. Hồ Chí Minh",
               "TP.Hồ Chí Minh", "TP HCM", "Thành phố Hồ Chí Minh",
               "thành phố Hồ Chí Minh"),
    "Đắk Lắk": ("Đắc Lắc", "Đăk Lăk", "Đắk Lăk"),
    "Đắk Nông": ("Đắc Nông", "Đăk Nông"),
    "Huế": ("Thừa Thiên Huế", "Thừa Thiên - Huế", "Thừa Thiên-Huế"),
    "Bà Rịa - Vũng Tàu": ("Bà Rịa-Vũng Tàu", "Bà Rịa – Vũng Tàu", "Vũng Tàu"),
}
# Bare "Hồ Chí Minh" is usually the person, a road or a mausoleum.
_NOT_A_PLACE_ALONE = {"Hồ Chí Minh"}


_NEW_TONE = {"oá": "óa", "oà": "òa"}
_OLD_TONE = re.compile(r"o[áà](?!\w)")


def _canonical_text(text: str) -> str:
    text = unicodedata.normalize("NFC", text or "")
    # Old and new tone placement: Thanh Hoá = Thanh Hóa, Hoà Bình = Hòa Bình.
    # Only at the end of a syllable: "đoàn", "khoán" are spelled one way.
    return _OLD_TONE.sub(lambda match: _NEW_TONE[match.group()], text)


def _surfaces() -> dict[str, str]:
    alias_of = {alias: name for name, aliases in _ALIASES.items() for alias in aliases}
    surfaces = dict(alias_of)
    for province in VN_PROVINCES:
        if province not in _NOT_A_PLACE_ALONE:
            surfaces.setdefault(province, alias_of.get(province, province))
    return {_canonical_text(surface): name for surface, name in surfaces.items()}


_SURFACE_TO_PROVINCE = _surfaces()
_PROVINCE = re.compile(
    r"(?<!\w)(?<!Thái )(?:"  # "Thái Bình Dương" holds no Bình Dương
    + "|".join(
        re.escape(surface)
        for surface in sorted(_SURFACE_TO_PROVINCE, key=len, reverse=True)
    )
    + r")(?!\w)(?! Dương\b)"  # ... and is no Thái Bình either
)


def provinces_in(text: str) -> frozenset[str]:
    return frozenset(
        _SURFACE_TO_PROVINCE[match.group()]
        for match in _PROVINCE.finditer(_canonical_text(text))
    )


def canonical_place(text: str) -> str:
    """`text` with every province written one way: TPHCM -> TP.HCM."""
    return _PROVINCE.sub(
        lambda match: _SURFACE_TO_PROVINCE[match.group()], _canonical_text(text)
    )


def places_conflict(a: str, b: str) -> bool:
    """True when both texts name provinces and neither set contains the other."""
    places_a, places_b = provinces_in(a), provinces_in(b)
    if not places_a or not places_b:
        return False
    return not (places_a <= places_b or places_b <= places_a)
