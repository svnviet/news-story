"""Drop a StoryPlan fact that another fact already says in full.

The earlier "merge by shared time" rewrote statements (cut the date out, glued
ideas under a label) and could garble text, join two events that merely shared
a date, or drop a negation. This module never rewrites anything: fact B is
dropped in favour of fact A only when A contains B entirely --

* B occurs in A as one unbroken run of words, and A adds only a leading time
  mention ("Ngày 12/5/2026,") and/or a short trailing "tại/ở/do/khiến ..."
  phrase -- never words inside B, never a hedge such as "tin đồn" or "cáo
  buộc" around it;
* every number and date of B occurs in A;
* A adds no polarity word (không, chưa, vô, tăng, giảm, đã, sẽ ...) that B
  lacks, so a statement is never swapped for its opposite;
* A is longer than B (equal text keeps the first one).

The surviving statement is A's, untouched; source ids are merged and the
certainty is the lower of the two.
"""

import re

_TOKEN = re.compile(r"\w+", re.UNICODE)
_DIGITS = re.compile(r"\d+")
_MIN_TOKENS = 4

# Words whose presence or absence changes the meaning of a statement.
_POLARITY = frozenset(
    "không chưa chẳng chả vô phủ nhận đã sẽ đang tăng giảm cao thấp thắng thua "
    "trắng án tội bị được gần hơn khoảng ước tối thiểu tối đa chỉ một phần toàn bộ "
    "bác miễn hủy hoãn rút từ chối phản đối loại trừ trừ ngoại nhưng tuy nếu rồi sau".split()
)

def _tokens(text):
    return _TOKEN.findall(text.lower())


# What A may put in front of B: a time mention. After B: a short place/cause
# phrase. Any other wrapper ("tin đồn", "cáo buộc", "theo lời khai"...) could
# turn B into a hedged or disputed claim, and no word list can name them all,
# so everything not listed here blocks the drop.
_LEAD_OK = frozenset(
    "ngày tháng năm lúc vào sáng trưa chiều tối đêm hôm qua nay khuya rạng sáng "
    "đầu cuối giữa quý tuần".split()
)
_TAIL_START = frozenset("tại ở do khiến".split())
_MAX_TAIL = 6


def _extras_ok(big, small):
    """``small`` occurs in ``big`` as one unbroken run and what ``big`` adds
    around it is harmless: a leading time mention, a short trailing place or
    cause phrase. Never words inside the run ("gần 5 tỷ" is not "5 tỷ")."""
    n = len(small)
    for i in range(len(big) - n + 1):
        if big[i : i + n] != small:
            continue
        lead, tail = big[:i], big[i + n :]
        if any(not (t in _LEAD_OK or t.isdigit()) for t in lead):
            continue
        if tail and (tail[0] not in _TAIL_START or len(tail) > _MAX_TAIL):
            continue
        return True
    return False


def _covers(big, small, big_first):
    """True when the token list ``big`` says everything ``small`` says. Equal
    texts count only when ``big`` comes first."""
    if len(small) < _MIN_TOKENS or len(big) < len(small):
        return False
    if big == small:
        return big_first
    big_set = set(big)
    if any(t not in big_set for t in small):
        return False
    if _POLARITY & big_set != _POLARITY & set(small):
        return False
    if set(_DIGITS.findall(" ".join(small))) - set(_DIGITS.findall(" ".join(big))):
        return False
    return _extras_ok(big, small)


def drop_subsumed_facts(facts, merged_into, absorb):
    """Return ``facts`` without the ones another fact covers; record each
    removal in ``merged_into``. ``absorb(target, extra, statement)`` merges
    source ids and certainty."""
    tokens = {fact["fact_id"]: _tokens(fact["statement"]) for fact in facts}
    # Longest first, so a fact is judged against the fullest statements.
    order = sorted(range(len(facts)), key=lambda i: -len(tokens[facts[i]["fact_id"]]))
    dropped = set()
    for i in order:
        small = facts[i]
        small_tokens = tokens[small["fact_id"]]
        for j in order:
            big = facts[j]
            if big["fact_id"] in dropped or big is small:
                continue
            if _covers(tokens[big["fact_id"]], small_tokens, j < i):
                absorb(big, small, big["statement"])
                merged_into[small["fact_id"]] = big["fact_id"]
                dropped.add(small["fact_id"])
                break
    return [fact for fact in facts if fact["fact_id"] not in dropped]
