"""Which of a seed's tokens actually identify ONE case.

The related finder used to treat any low-frequency token as a case signal.
Frequency is not identity: for a seed with no named person ("Lùi xe đầu kéo
gây tai nạn chết người ...") the rare tokens were "chết", "tai", "nạn",
"xế", so every other traffic death in the window was merged in, and the
dossier mixed the facts of different cases (seen on real data, review of
2026-12-19).

A token identifies the case only when it is a NAME or a NUMBER of the seed
-- a capitalised, non-sentence-initial word of its title, a person or
organisation entity, or a token with a digit -- that is also rare in the
window and is not a generic institution / legal / traffic word. A seed with
no such token cannot be matched safely, so it is filed alone."""

import re

# Capitalised words that still say nothing about which case this is
# (institutions, administrative units, generic legal / traffic / crime
# vocabulary). Casefolded syllables, as in candidate_tokens.
GENERIC_TOKENS = frozenset(
    """
    công an tòa án viện bệnh bộ sở ủy ban tỉnh thành phố quận huyện xã phường
    thị trấn việt nam nhà nước chính phủ quốc hội đảng đoàn hội cục vụ tổng
    cảnh sát giao thông hình sự dân kinh tế điều tra kiểm sát nhân tối cao
    trung ương cơ quan đơn vị công ty tập doanh nghiệp ngân hàng trường học
    sinh viên giáo giám đốc chủ tịch phó trưởng cựu bị can cáo đối tượng nghi
    phạm tội án phạt tù chung thân tử hình ma túy trái phép xe tải khách máy
    bay đường quốc lộ cao tốc tài xế lái tai nạn người dân nạn nhân thiệt hại
    đào tạo dục thể thao nông nghiệp tiền tỷ tỉ triệu đồng năm tháng ngày giờ theo về của và cho với các một
    những này đó khi sau trước trong ngoài tại trên dưới
    """.split()
)

_WORD = re.compile(r"[\w][\w.\-]*", re.UNICODE)


def _name_tokens(title: str) -> set[str]:
    """Casefolded syllables of capitalised words that do not start a sentence."""
    names, at_start = set(), True
    for word in (title or "").split():
        bare = word.strip("\"“”‘’'()[],;:.!?-–")
        if bare and not at_start and bare[0].isupper():
            names.add(bare.casefold())
        at_start = word[-1:] in ".!?"
    return names


def _entity_tokens(cluster: dict) -> set[str]:
    entities = cluster.get("entities") or {}
    found = set()
    for key in ("people",):
        for value in entities.get(key) or []:
            text = value.get("name") if isinstance(value, dict) else value
            found |= {w.casefold() for w in _WORD.findall(str(text or ""))}
    return found


def identifying_tokens(seed: dict, rare: set[str]) -> set[str]:
    """The seed's tokens that name this case: (title names + entity names +
    digit tokens) that are rare in the window and not generic."""
    candidates = _name_tokens(seed.get("canonical_title") or "") | _entity_tokens(seed)
    candidates |= {t for t in rare if any(ch.isdigit() for ch in t)}
    # Single letters / initials ("l.v.h") are noise, not names.
    return {
        t
        for t in candidates & rare
        if t not in GENERIC_TOKENS and len(t.strip(".")) > 1
    }


def normalize(text: str) -> str:
    """Casefolded word run: punctuation and quotes dropped ("Khánh ‘Sky’" ->
    "khánh sky"), so a phrase can be searched in a title."""
    return " ".join(_WORD_RUN.findall((text or "").casefold()))


_WORD_RUN = re.compile(r"\w+", re.UNICODE)


def identity_phrases(seed: dict, identifying: set[str]) -> list[str]:
    """Multi-syllable names of the seed ("thanh nhàn", "vua quạt", "hồ văn
    khoa"): runs of consecutive capitalised, non-generic title words, plus
    full person names from entities. A candidate is the same case only when
    its title contains a whole phrase -- single syllables ("quang", "đào")
    are shared by thousands of unrelated clusters. A phrase must carry at
    least one identifying (rare) token."""
    phrases, run, at_start = [], [], True

    def flush():
        if len(run) >= 2:
            phrases.append(" ".join(run))
        run.clear()

    for word in (seed.get("canonical_title") or "").split():
        bare = word.strip("\"“”‘’'()[],;:.!?-–")
        folded = bare.casefold()
        if bare and not at_start and bare[0].isupper() and folded not in GENERIC_TOKENS:
            run.append(folded)
        else:
            flush()
        if word[-1:] in ".!?,;:":
            flush()
        at_start = word[-1:] in ".!?"
    flush()
    for value in (seed.get("entities") or {}).get("people") or []:
        text = value.get("name") if isinstance(value, dict) else value
        phrase = normalize(str(text or ""))
        if len(phrase.split()) >= 2:
            phrases.append(phrase)
    return list(
        dict.fromkeys(p for p in phrases if any(t in identifying for t in p.split()))
    )
