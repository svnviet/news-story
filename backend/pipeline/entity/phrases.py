"""Read the whole phrase, not its first or last word.

"Chủ tịch Hà Nội" is an office holder, not the city; "Công an TP.HCM" and "Sở
Giáo dục và Đào tạo Đồng Nai" are bodies, not a place and not "Sở Giáo". This
provider proposes those complete phrases with the top score, so that overlap
resolution drops the partial readings of the other providers. The place inside
a phrase stays a nested mention, no longer a place of the event.

Everything is table driven: a phrase it misses is fixed by adding words to
settings/entity_lexicon.py.
"""

import re

from settings import entity_lexicon as lex
from settings.constants import VN_PROVINCES, VN_SURNAMES

from .candidates import RawCandidate
from .word_segments import word_end

PHRASE_SOURCE = "phrase"
PHRASE_SCORE = 1.0

_UPPER = "".join(
    chr(code) for code in range(0x41, 0x1F00) if chr(code).isupper() and (code < 0x250 or code >= 0x1E00)
)
_WORD = r"[^\W\d_]"
CAPITALISED = rf"[{_UPPER}](?:{_WORD}|['’\-.](?={_WORD}))*"


def alternatives(words) -> str:
    return "|".join(re.escape(word) for word in sorted(set(words), key=len, reverse=True))


def _any_case_start(words):
    """Both "Phó Chủ tịch" and "phó chủ tịch", "Phó chủ tịch"."""
    forms = set()
    for word in words:
        lowered = word if word.isupper() else word.lower()
        forms |= {word, lowered, lowered[0].upper() + lowered[1:]}
    return forms


_HCM = (
    "TP.HCM", "TP HCM", "TP. HCM", "TPHCM", "TP.Hồ Chí Minh", "TP Hồ Chí Minh",
    "TP. Hồ Chí Minh", "Thành phố Hồ Chí Minh", "thành phố Hồ Chí Minh",
)
_PROVINCES = [name for name in VN_PROVINCES if name != "Hồ Chí Minh"] + list(_HCM)
_CLEAR_COUNTRIES = [c for c in lex.COUNTRIES if c not in lex.AMBIGUOUS_COUNTRIES]
_ADMIN = r"(?:tỉnh|thành phố|Thành phố|TP\.?|T\.P\.?)"
_LOCAL_HEAD = r"(?:phường|xã|thị trấn|thị xã|huyện|quận|đặc khu|P\.|Q\.)"
_END = r"(?![\w-])"

_PROVINCE_PLACE = rf"(?:{_ADMIN}\s?)?(?:{alternatives(_PROVINCES)}){_END}"
_LOCAL_PLACE = (
    rf"{_LOCAL_HEAD}\s?(?:{CAPITALISED}(?:\s(?!(?:{alternatives(_PROVINCES)}){_END}){CAPITALISED}){{0,2}}|\d{{1,2}}){_END}"
    rf"(?:\s?[,(]\s?{_PROVINCE_PLACE}\)?)?"
)
_PLACE = (
    rf"(?:{_LOCAL_PLACE}|{_PROVINCE_PLACE}|(?:{alternatives(_CLEAR_COUNTRIES)}){_END}"
    rf"|(?:{alternatives(lex.FOREIGN_CITIES)}){_END}|tỉnh{_END}|thành phố{_END}|TP{_END})"
)
_STATE_PLACE = rf"(?:{_PLACE}|(?:{alternatives(lex.AMBIGUOUS_COUNTRIES)}){_END})"

_BODY_UNIT = r"(?:Tổng cục|Bộ|Sở|Cục|Vụ|Phòng|Ban|Chi cục|Thanh tra Sở)"
_POLICE_TAIL = rf"(?:\s?[,(]?\s?(?:Bộ Công an|Công an\s{_PLACE}|công an\s{_PLACE})\)?)"
_BODY = (
    # Longest reading first: "Quốc hội Mỹ" before the bare "Quốc hội".
    rf"(?:(?:{alternatives(set(lex.PLACED_BODIES) | set(lex.LOWERCASE_BODIES))})\s{_STATE_PLACE}"
    rf"|{_BODY_UNIT}\s(?:{alternatives(lex.BODY_FIELDS)}){_END}{_POLICE_TAIL}?(?:\s{_STATE_PLACE})?"
    rf"|(?:{alternatives(lex.FIXED_BODIES)}){_END}{_POLICE_TAIL}?)"
)
_BODY_RE = re.compile(rf"(?<![\w-]){_BODY}")

_TITLE_FORMS = _any_case_start(lex.OFFICE_TITLES)
_STATE_FORMS = _any_case_start(lex.STATE_TITLES)
_FORMER = (
    rf"(?:(?:{alternatives(_any_case_start(lex.RELATIONS))})\s)?"
    r"(?:(?:[Cc]ựu|[Nn]guyên|[Qq]uyền|[Cc]ố)\s)?"
)
_OFFICE_RE = re.compile(
    rf"(?<![\w-])(?<!Ban ){_FORMER}(?:"  # "Ban Giám đốc" is a board
    rf"(?:{alternatives(_STATE_FORMS)})\s(?P<state>(?:(?:{alternatives(lex.BODY_FIELDS)})\s)?{_STATE_PLACE})"
    # "Bộ trưởng Công an", "Thứ trưởng Tài chính"
    rf"|(?:Bộ trưởng|Thứ trưởng|bộ trưởng|thứ trưởng)\s(?:{alternatives(lex.BODY_FIELDS)}){_END}"
    rf"|(?:{alternatives(_TITLE_FORMS)})\s(?:(?:Thường trực|thường trực)\s)?(?P<body>{_BODY}|(?:UBND|HĐND|TAND|VKSND|HĐQT){_END})"
    rf"|(?:{alternatives(_TITLE_FORMS)})\s(?P<place>{_PLACE}))"
)
_NAME_AFTER = re.compile(rf"\s(?P<name>{CAPITALISED}(?:\s{CAPITALISED}){{1,4}}){_END}")
_TITLED_NAME = re.compile(
    rf"(?<![\w.-])(?P<title>(?:{alternatives(lex.TITLE_ACRONYMS)})(?:\s(?:{alternatives(lex.KNOWN_ORGS)}){_END})?)(?:\.\s?|,\s|\s)"
    rf"(?P<name>{CAPITALISED}(?:\s{CAPITALISED}){{1,4}}){_END}"
)
_FULL_NAME = re.compile(rf"{CAPITALISED}\s{CAPITALISED}\s{CAPITALISED}{_END}")
_NOT_A_NAME_START = re.compile(rf"(?:TP|{alternatives(lex.NON_ENTITY_ACRONYMS)}){_END}")
_NAMED_HEAD_RE = re.compile(rf"(?<![\w-])(?:{alternatives(lex.NAMED_BODIES)}){_END}")
_ANY_HEAD = re.compile(
    rf"(?:{alternatives(set(lex.NAMED_BODIES) | set(lex.PLACED_BODIES) | set(lex.FIXED_BODIES))}|{_BODY_UNIT}){_END}"
)
_CAPITAL_BEFORE = re.compile(rf"(?:^|\s)(?P<word>[{_UPPER}]{_WORD}+)\s$")
_NAME_ENDING = re.compile(rf"\s(?:{alternatives(lex.NAME_ENDINGS)}){_END}")
_NAME_TOKEN = re.compile(r"\s(?P<token>[^\s,.;:!?()\"“”]+(?:\.HCM)?)")
_MAX_NAME_TOKENS = 14
_KNOWN_ORG_RE = re.compile(
    # "KH-CN", "GD-ĐT" alone are a field ("vốn KH-CN"), a body only after Bộ/Sở.
    rf"(?<![\w-])(?:{alternatives((set(lex.KNOWN_ORGS) | set(lex.ORG_ACRONYMS)) - set(lex.BODY_FIELDS))}){_END}"
)
_NATIONAL_PLACE_RE = re.compile(
    rf"(?<![\w-])(?:{alternatives([*_CLEAR_COUNTRIES, *lex.FOREIGN_CITIES, *lex.DOMESTIC_PLACES])}){_END}"
)
_LOCAL_PLACE_RE = re.compile(
    rf"(?<![\w-]){_LOCAL_HEAD}\s(?:{CAPITALISED}(?:\s(?!(?:{alternatives(_PROVINCES)}){_END}){CAPITALISED}){{0,2}}|\d{{1,2}}){_END}"
)
_NOT_BODY_RE = re.compile(rf"(?:{alternatives(lex.NOT_BODY_NAMES)}){_END}")
_ENDS_WITH_PROVINCE = re.compile(rf"(?:{alternatives(_PROVINCES)})$")
# "ca sĩ Shayne Ward", "bị cáo Bùi Thanh Bình": proposed even when the model
# sees nothing there.
_CUE_NAME = re.compile(
    rf"(?<![\w-])(?P<cue>{alternatives(_any_case_start(lex.PERSON_CUES))})\s"
    rf"(?P<name>{CAPITALISED}(?:\s{CAPITALISED}){{0,4}}){_END}"
)
_NEXT_LOWER = re.compile(rf"\s(?P<next>{_WORD}+)")
_MID_NAME = re.compile(rf"(?<![\w-])(?P<surname>{CAPITALISED})\s(?:{CAPITALISED}\s)?$")
_ARTIST_BEFORE = re.compile(r"(?:ca sĩ|diễn viên|nghệ sĩ|rapper|NSƯT|NSND|người mẫu|MC)\s$", re.I)
_KINSHIP = {"anh", "chị", "em", "ông", "bà", "bác", "cô", "chú", "bầu"}
_PLACE_NAMES = set(_PROVINCES) | set(lex.COUNTRIES) | set(lex.FOREIGN_CITIES) | set(lex.DOMESTIC_PLACES)
_STARTS_PLACE = re.compile(rf"(?:{alternatives(_PLACE_NAMES - set(lex.AMBIGUOUS_COUNTRIES))}){_END}")
_FIRST_CAP = re.compile(rf"[{_UPPER}]")
# "TPHCM Lê Quốc Phong": the place inside a phrase must not eat the name.
_STARTS_TITLE = re.compile(rf"(?:{alternatives(_TITLE_FORMS)}){_END}")


def follows_a_name(text: str, start: int) -> bool:
    """A capitalised word stands right before ("Vương |Sở Nhiên"), other than
    one that merely opens the sentence ("Theo |Cục Văn thư")."""
    before = _CAPITAL_BEFORE.search(text[max(0, start - 20) : start])
    return bool(before and before.group("word") not in lex.CLAUSE_OPENERS)


def is_inside_a_name(text: str, start: int) -> bool:
    """The kinship word at ``start`` is a syllable of a name: "Cao |Anh Tuấn",
    "ca sĩ |Anh Tú"."""
    before = text[max(0, start - 24) : start]
    middle = _MID_NAME.search(before)
    return bool(
        middle and middle.group("surname") in VN_SURNAMES - {"Ông"}
    ) or bool(_ARTIST_BEFORE.search(before))


def is_office_phrase(text: str) -> bool:
    match = _OFFICE_RE.match(text)
    return bool(match and match.end() == len(text))


def _starts_full_name(text: str, start: int) -> bool:
    name = _FULL_NAME.match(text, start)
    return bool(name and name.group().split()[0] in VN_SURNAMES)


class PhraseProvider:
    def find(self, evidence) -> list[RawCandidate]:
        text = evidence.text
        return (
            self._offices(text)
            + self._bodies(text)
            + self._named_bodies(text)
            + self._titled_names(text)
            + self._cue_names(text)
            + self._known(text)
        )

    @staticmethod
    def _make(text, start, end, entity_type, role=None):
        while end > start and (text[end - 1] in " ,(" ):
            end -= 1
        # An opening bracket taken without its closing one is cut back.
        if text[start:end].count("(") != text[start:end].count(")"):
            end = start + text[start:end].rindex("(") if "(" in text[start:end] else end - 1
            while text[end - 1].isspace():
                end -= 1
        return RawCandidate(
            text=text[start:end], start=start, end=end, entity_type=entity_type,
            source=PHRASE_SOURCE, score=PHRASE_SCORE, role_span=role,
        )

    @classmethod
    def _offices(cls, text):
        """Title + place or body. With a name behind it the phrase is that
        person's role; alone it stands for the person."""
        found = []
        for match in _OFFICE_RE.finditer(text):
            start, end = match.start(), match.end()
            name = _NAME_AFTER.match(text, end)
            if name and not (
                _STARTS_TITLE.match(name.group("name"))
                or _NOT_A_NAME_START.match(name.group("name"))
                or _NAMED_HEAD_RE.match(name.group("name"))
            ):
                role = (text[start:end], start, end)
                found.append(cls._make(text, name.start("name"), name.end("name"), "PERSON", role))
            else:
                found.append(cls._make(text, start, end, "PERSON"))
        return found

    @classmethod
    def _bodies(cls, text):
        found = []
        for match in _BODY_RE.finditer(text):
            body = cls._make(text, match.start(), match.end(), "ORGANIZATION")
            found.append(body)
            # "UBND tỉnh Sơn La Nguyễn Đình Việt": the office holder follows.
            if _starts_full_name(text, body.end + 1):
                name = _FULL_NAME.match(text, body.end + 1)
                found.append(cls._make(text, name.start(), name.end(), "PERSON"))
        return found

    @classmethod
    def _named_bodies(cls, text):
        found = []
        for match in _NAMED_HEAD_RE.finditer(text):
            # "Nguyễn Phước Trường", "Lê Hội": a given name, not a school.
            if " " not in match.group() and follows_a_name(text, match.start()):
                continue
            if _NOT_BODY_RE.match(text, match.start()):
                continue
            cursor = end = match.end()
            for _ in range(_MAX_NAME_TOKENS):
                token = _NAME_TOKEN.match(text, cursor)
                if not token:
                    break
                word = token.group("token")
                if _FIRST_CAP.match(word):
                    if word in lex.CLAUSE_OPENERS or _STARTS_TITLE.match(
                        text, token.start("token")
                    ):
                        break
                    # "Bộ KH-CN Lê Xuân Định"
                    if match.group() in ("Bộ", "Sở", "Cục", "Tổng cục") and _starts_full_name(
                        text, token.start("token")
                    ):
                        break
                    # "UBND tỉnh Sơn La Nguyễn Đình Việt": the holder's name.
                    if word in VN_SURNAMES and _ENDS_WITH_PROVINCE.search(text[match.start() : end]):
                        break
                    end = token.end()
                    tail = _NAME_TOKEN.match(text, end)
                    if tail and tail.group("token") in lex.NAME_COMPOUNDS.get(word, "").split():
                        end = tail.end()
                    else:
                        end = word_end(text, token.start("token"), end)
                    cursor = end
                    continue
                if word not in lex.NAME_INNER_WORDS:
                    break
                # "Hội Nông dân và Hội Phụ nữ": the next body is its own entity.
                if word in ("và", "&", "-") and (
                    _ANY_HEAD.match(text, token.end() + 1)
                    or _starts_full_name(text, token.end() + 1)
                ):
                    break
                cursor = token.end()
            if end > match.end():
                ending = _NAME_ENDING.match(text, end)
                end = ending.end() if ending else end
                found.append(cls._make(text, match.start(), end, "ORGANIZATION"))
        return found

    @classmethod
    def _titled_names(cls, text):
        return [
            cls._make(
                text, m.start("name"), m.end("name"), "PERSON",
                (m.group("title"), m.start("title"), m.end("title")),
            )
            for m in _TITLED_NAME.finditer(text)
            if not _STARTS_TITLE.match(m.group("name"))
        ]

    @classmethod
    def _cue_names(cls, text):
        found = []
        for match in _CUE_NAME.finditer(text):
            cue, name = match.group("cue"), match.group("name")
            words = name.split()
            if cue.lower() in _KINSHIP and cue[0].isupper() and is_inside_a_name(text, match.start()):
                continue
            # "tuyển thủ Pháp Lassana Diarra": nationality, then the name.
            skip = 0
            if cue.lower() not in _KINSHIP and len(words) >= 3 and words[0] in lex.AMBIGUOUS_COUNTRIES:
                skip = len(words[0]) + 1
                words, name = words[1:], name[skip:]
            following = _NEXT_LOWER.match(text, match.end())
            if words == ["Công"] and following and following.group("next") == "an":
                continue
            if (
                words[0] in lex.NOT_NAME_WORDS
                or _STARTS_PLACE.match(name)
                or f"{cue} {words[0]}" in _PLACE_NAMES | {"Bà Rịa", "Bà Triệu"}
                or _STARTS_TITLE.match(name)
                or _NOT_A_NAME_START.match(name)
                or _ANY_HEAD.match(name)
                or _KNOWN_ORG_RE.match(name)
                or name in lex.AMBIGUOUS_COUNTRIES and cue.lower() not in _KINSHIP
                # "đại sứ Văn hóa": the first syllable of an ordinary word.
                or cue.lower() not in _KINSHIP and following and following.group("next") in lex.NAME_COMPOUNDS.get(words[-1], "").split()
            ):
                continue
            candidate = cls._make(text, match.start("name") + skip, match.end("name"), "PERSON")
            candidate.source, candidate.score = "person_cue", 0.93
            found.append(candidate)
        return found

    @classmethod
    def _known(cls, text):
        orgs = [cls._make(text, m.start(), m.end(), "ORGANIZATION") for m in _KNOWN_ORG_RE.finditer(text)]
        places = [cls._make(text, m.start(), m.end(), "LOCATION") for m in _NATIONAL_PLACE_RE.finditer(text)]
        local = [cls._make(text, m.start(), m.end(), "LOCATION") for m in _LOCAL_PLACE_RE.finditer(text)]
        return orgs + places + local
