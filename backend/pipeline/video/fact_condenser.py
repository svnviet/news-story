"""Condense StoryPlan facts before they go to vimo-ai: fewer, fuller scenes.

vimo-ai writes one scene per fact, so a ``timeline_*`` fact that merely
repeats another fact (or a metric restated at several dates) becomes a filler
scene ("Nhìn lại...", "Chuyển sang mốc thời gian tiếp theo..."). This module
only merges or drops facts that already exist -- it never invents one, and the
statement of the surviving fact keeps every number it had.

1. Rule (no tokens): strip the "(ngày ...)" suffix ScriptPlanner appends to a
   timeline fact; if another fact already states the same thing, drop the
   timeline fact and attach its date to that fact.
2. Rule: a remaining timeline milestone is folded into the most related
   fact's statement instead of standing alone. No related fact -> untouched.
3. Optional ``metric_grouper`` (LLM, injected): same metric at several dates
   -> keep the newest, absorb the older ones. Its output is only trusted after
   ``_validated_groups`` below.
"""

import re
from itertools import combinations

from pipeline.facts.place_guard import places_conflict

from .fact_dedupe import drop_subsumed_facts

_DATE_SUFFIX = re.compile(r"\s*\(ngày\s+([^)]+)\)\s*$")
_TOKEN = re.compile(r"\w+", re.UNICODE)
_CERTAINTY_RANK = {"confirmed": 2, "probable": 1, "uncertain": 0}
_MIN_CONTAINMENT_TOKENS = 3
_MIN_RELATED_SHARED_TOKENS = 2
_MIN_RELATED_OVERLAP = 0.25


def _tokens(text):
    return _TOKEN.findall(text.lower())


def _normalized(text):
    return " ".join(_tokens(text))


def _is_timeline(fact):
    return fact["fact_id"].startswith("timeline_")


def _split_date(statement):
    """(description, date) -- date is "" when the suffix is absent."""
    match = _DATE_SUFFIX.search(statement)
    if not match:
        return statement.strip(), ""
    return statement[: match.start()].strip(), match.group(1).strip()


def _with_date(statement, date):
    if not date or _normalized(date) in _normalized(statement):
        return statement
    return f"{statement.rstrip().rstrip('.')} (ngày {date})."


def _lower_certainty(a, b):
    return a if _CERTAINTY_RANK.get(a, 0) <= _CERTAINTY_RANK.get(b, 0) else b


def _absorb(target, extra, statement):
    target["statement"] = statement
    target["source_ids"] = list(dict.fromkeys(target["source_ids"] + extra["source_ids"]))
    target["certainty"] = _lower_certainty(target["certainty"], extra["certainty"])


def _same_content(a, b):
    na, nb = _normalized(a), _normalized(b)
    if min(len(na.split()), len(nb.split())) < _MIN_CONTAINMENT_TOKENS:
        return na == nb
    return na in nb or nb in na


def _relatedness(description, statement):
    wanted = {t for t in _tokens(description) if len(t) > 1 or t.isdigit()}
    if not wanted:
        return 0.0, 0
    shared = wanted & set(_tokens(statement))
    return len(shared) / len(wanted), len(shared)


def _condense_timeline(facts, merged_into):
    by_id = {fact["fact_id"]: fact for fact in facts}
    base_ids = [fact["fact_id"] for fact in facts if not _is_timeline(fact)]
    dropped = set()
    for fact in facts:
        if not _is_timeline(fact):
            continue
        description, date = _split_date(fact["statement"])
        duplicate = next(
            (
                by_id[base_id]
                for base_id in base_ids
                if _same_content(description, by_id[base_id]["statement"])
            ),
            None,
        )
        if duplicate is not None:
            # The timeline wording is the fuller one when it contains the base.
            statement = duplicate["statement"]
            if len(_normalized(description)) > len(_normalized(statement)):
                statement = description
            _absorb(duplicate, fact, _with_date(statement, date))
            merged_into[fact["fact_id"]] = duplicate["fact_id"]
            dropped.add(fact["fact_id"])
            continue
        best_id, best_score = None, 0.0
        for base_id in base_ids:
            if places_conflict(description, by_id[base_id]["statement"]):
                continue  # never glue one province's milestone onto another's fact
            score, shared = _relatedness(description, by_id[base_id]["statement"])
            if shared >= _MIN_RELATED_SHARED_TOKENS and score > best_score:
                best_id, best_score = base_id, score
        if best_id is not None and best_score >= _MIN_RELATED_OVERLAP:
            target = by_id[best_id]
            milestone = _with_date(description, date)
            _absorb(
                target, fact, f"{target['statement'].rstrip().rstrip('.')}. {milestone}"
            )
            merged_into[fact["fact_id"]] = best_id
            dropped.add(fact["fact_id"])
    return [fact for fact in facts if fact["fact_id"] not in dropped]


def _validated_groups(groups, facts):
    """Keep only groups that cannot lose or invent content (step 4)."""
    by_id = {fact["fact_id"]: fact for fact in facts}
    used = set()
    valid = []
    for group in groups or []:
        keep = group.get("keep")
        absorb = list(group.get("absorb") or [])
        ids = [keep, *absorb]
        if (
            keep not in by_id
            or not absorb
            or len(set(ids)) != len(ids)
            or any(fact_id not in by_id for fact_id in absorb)
            or used & set(ids)
        ):
            continue
        used.update(ids)
        valid.append({"keep": keep, "absorb": absorb, "as_of": group.get("as_of") or ""})
    return valid


def _apply_metric_groups(facts, groups, merged_into):
    by_id = {fact["fact_id"]: fact for fact in facts}
    dropped = set()
    for group in _validated_groups(groups, facts):
        target = by_id[group["keep"]]
        # The kept statement is only ever extended, so its figures survive.
        for fact_id in group["absorb"]:
            _absorb(target, by_id[fact_id], target["statement"])
            merged_into[fact_id] = group["keep"]
            dropped.add(fact_id)
        if group["as_of"] and _normalized(group["as_of"]) not in _normalized(
            target["statement"]
        ):
            target["statement"] = (
                f"{target['statement'].rstrip().rstrip('.')} (tính đến {group['as_of']})."
            )
    return [fact for fact in facts if fact["fact_id"] not in dropped]


# --- Deterministic "same metric at several dates" grouping -----------------
# Wrongly merging loses information; missing a merge only leaves one extra
# scene. So every gate below errs towards not merging.

_DATE = re.compile(
    r"(?:ngày|đến|hết)\s+(\d{1,2})\s*[/.\-]\s*(\d{1,2})(?:\s*[/.\-]\s*(\d{4}))?"
    r"|(\d{1,2})\s*/\s*(\d{1,2})(?:\s*/\s*(\d{4}))?",
    re.IGNORECASE,
)
_QUANTITY = re.compile(r"(\d+(?:[.,]\d+)*)\s*(%|[^\W\d_]+)(?:\s+([^\W\d_]+))?")
_CHANGE_WORDS = re.compile(
    r"\b(tăng|giảm|gấp|so với|từ \d+ lên|tăng từ|giảm từ)\b", re.IGNORECASE
)
_MIN_FRAME_SIMILARITY = 0.7


def _parse_number(text):
    if re.fullmatch(r"\d{1,3}(?:\.\d{3})+", text):
        return float(text.replace(".", ""))
    try:
        return float(text.replace(",", "."))
    except ValueError:
        return None


def _dates(statement):
    found = []
    for m in _DATE.finditer(statement):
        day, month, year = (m.group(1), m.group(2), m.group(3)) if m.group(1) else (
            m.group(4), m.group(5), m.group(6)
        )
        if 1 <= int(day) <= 31 and 1 <= int(month) <= 12:
            found.append((int(year) if year else 0, int(month), int(day)))
    return found


def _latest_date(statement):
    dates = _dates(statement)
    return max(dates) if dates else None


def _is_later(a, b):
    """True only when ``a`` is provably later than ``b``."""
    if a[0] and b[0]:
        return a > b
    return a[1:] > b[1:]


def _quantities(statement):
    """{(unit, next_word): [values]} -- dates masked out first."""
    masked = _DATE.sub(" ", statement)
    found = {}
    for m in _QUANTITY.finditer(masked):
        value = _parse_number(m.group(1))
        if value is not None:
            found.setdefault((m.group(2).lower(), (m.group(3) or "").lower()), []).append(value)
    return found


def _by_unit(quantities):
    """Sum path matches on unit alone ("bộ"): the sum equality is the proof."""
    merged = {}
    for (unit, _), values in quantities.items():
        merged.setdefault(unit, []).extend(values)
    return merged


def _frame(statement):
    masked = _NUM_OR_DATE.sub(" # ", statement.lower())
    return set(_TOKEN.findall(masked))


_NUM_OR_DATE = re.compile(_DATE.pattern + r"|\d+(?:[.,]\d+)*", re.IGNORECASE)


def _similar_frame(a, b):
    fa, fb = _frame(a), _frame(b)
    return bool(fa | fb) and len(fa & fb) / len(fa | fb) >= _MIN_FRAME_SIMILARITY


# A figure in these units is a clock time / date / age / duration, never a count
# that can be summed or restated ("4h" + "5h" is not "9h").
_TIME_UNITS = {"h", "giờ", "phút", "giây", "ngày", "tháng", "năm", "tuần", "quý", "tuổi", "kỳ"}
_CAPITALISED = re.compile(r"(?<=[^\W\d_] )[A-ZĐ][^\W\d_]+|(?<=[,;(\"“”] )[A-ZĐ][^\W\d_]+")


def _quantity_digits(statement, units):
    """Digit tokens that belong to a quantity in ``units`` (the figure that is
    allowed to disappear because the kept fact states the total/newest)."""
    masked = _DATE.sub(" ", statement)
    out = set()
    for m in _QUANTITY.finditer(masked):
        if m.group(2).lower() in units:
            out.update(re.findall(r"\d+", m.group(1)))
    return out


_BATCH_LABEL = re.compile(r"\b(?:đợt|lần|giai đoạn)\s+\d+", re.IGNORECASE)


def _loose_digits(statement):
    """Digit tokens, minus dates and the "đợt 2" label of a part of a total."""
    return set(re.findall(r"\d+", _BATCH_LABEL.sub(" ", _DATE.sub(" ", statement))))


def _lossless_absorb(keep, other, units):
    """True when dropping ``other`` in favour of ``keep`` loses nothing but the
    figure in ``units``: no other number (clock time, amount, age, article...)
    and no proper name that ``keep`` lacks."""
    other_stmt = other["statement"]
    other_digits = _loose_digits(other_stmt)
    keep_digits = _loose_digits(keep["statement"])
    if other_digits - keep_digits - _quantity_digits(other_stmt, units):
        return False
    keep_tokens = set(_tokens(keep["statement"]))
    for name in _CAPITALISED.findall(other_stmt):
        if name.lower() not in keep_tokens:
            return False
    return True


def deterministic_metric_groups(facts):
    """Groups ``{keep, absorb, as_of}`` of one metric reported at several
    dates. Two high-confidence patterns only:

    * cumulative: the newest fact's figure equals the sum of >= 2 other facts
      with the same unit/noun (731 + 160 = 891);
    * restated: same sentence frame and unit/noun, both dated, different
      dates -> keep the later one.
    Anything with change wording ("tăng từ", "so với") is left alone.
    """
    info = []
    for fact in facts:
        if _is_timeline(fact):
            continue
        info.append(
            (fact, _quantities(fact["statement"]), _latest_date(fact["statement"]))
        )
    used = set()
    groups = []

    # Cumulative sum.
    for fact, quantities, _date in info:
        if fact["fact_id"] in used or _CHANGE_WORDS.search(fact["statement"]):
            continue
        for key, values in _by_unit(quantities).items():
            if len(values) != 1:
                continue
            parts = [
                other
                for other, oq, _ in info
                if other["fact_id"] not in used
                and other is not fact
                and len(_by_unit(oq).get(key, [])) == 1
                and _by_unit(oq)[key][0] < values[0]
                and not _CHANGE_WORDS.search(other["statement"])
            ]
            parts = _subset_summing_to(parts, key, values[0], info)
            if key in _TIME_UNITS:
                parts = None
            if parts and not all(_lossless_absorb(fact, p, {key}) for p in parts):
                parts = None
            if parts:
                ids = [p["fact_id"] for p in parts]
                used.update(ids + [fact["fact_id"]])
                groups.append({"keep": fact["fact_id"], "absorb": ids, "as_of": ""})
                break

    # Restated at a later date.
    dated = [
        (fact, q, d) for fact, q, d in info if d is not None and fact["fact_id"] not in used
    ]
    for i, (fact, quantities, date) in enumerate(dated):
        if fact["fact_id"] in used or _CHANGE_WORDS.search(fact["statement"]):
            continue
        absorbed = []
        for other, oq, odate in dated:
            if (
                other is fact
                or other["fact_id"] in used
                or _CHANGE_WORDS.search(other["statement"])
                or not _is_later(date, odate)
                or not _similar_frame(fact["statement"], other["statement"])
            ):
                continue
            shared = [
                k
                for k, v in quantities.items()
                if len(v) == 1 and len(oq.get(k, [])) == 1
            ]
            if shared and not any(k[0] in _TIME_UNITS for k in shared):
                if _lossless_absorb(fact, other, {k[0] for k in shared}):
                    absorbed.append(other["fact_id"])
        if absorbed:
            used.update(absorbed + [fact["fact_id"]])
            groups.append({"keep": fact["fact_id"], "absorb": absorbed, "as_of": ""})
    return groups


def _subset_summing_to(parts, key, target, info):
    ids = {p["fact_id"] for p in parts}
    values = {p["fact_id"]: _by_unit(q)[key][0] for p, q, _ in info if p["fact_id"] in ids}
    ordered = [p for p in parts if p["fact_id"] in values]
    if not 2 <= len(ordered) <= 6:
        return None
    for size in range(2, len(ordered) + 1):
        for combo in combinations(ordered, size):
            if abs(sum(values[p["fact_id"]] for p in combo) - target) < 1e-9:
                return list(combo)
    return None


def condense_facts(facts, metric_grouper=deterministic_metric_groups, subsume=True):
    """Return (facts, merged_into). ``merged_into`` maps every removed
    fact_id to the surviving fact_id that now carries it.

    ``subsume`` also drops a fact that a longer fact already says in full
    (fact_dedupe.py). It never rewrites a surviving statement."""
    facts = [dict(fact, source_ids=list(fact["source_ids"])) for fact in facts]
    merged_into = {}
    facts = _condense_timeline(facts, merged_into)
    if metric_grouper is not None and len(facts) > 1:
        facts = _apply_metric_groups(facts, metric_grouper(facts), merged_into)
    if subsume and len(facts) > 1:
        facts = drop_subsumed_facts(facts, merged_into, _absorb)
    return facts, merged_into
