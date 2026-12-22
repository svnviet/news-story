"""Merge StoryPlan facts that share the same time mention AND the same topic.

vimo-ai writes one scene per fact, so five facts that all say "đầu năm 2019"
become five scenes that each repeat the date. This rule (no tokens, no LLM, no
rewriting) puts the facts of one moment + one subject into a single fact::

    "Đầu năm 2019: <ý 1>. <ý 2>. <ý 3>."

The time mention is stated once (the label); each idea is the original
statement with only its time phrase cut out. Nothing else is touched, so every
number and name survives (vimo-ai rejects a number that is not in a fact); a
group whose result would lose a number is not merged.

General for any category -- no title, name or case is hard-coded:

* time: regex for "[đầu|giữa|cuối] năm YYYY", "năm YYYY", "tháng M/YYYY",
  "ngày d/m/yyyy", "ngày d tháng m"... normalised to (year, lo, hi, rank).
  Same moment = same interval; the only nesting allowed is a part of a year
  ("đầu năm 2019") inside the year ("năm 2019"). A day never merges with its
  year/month.
* topic: a shared proper-noun phrase / quoted title / rare number / rare word
  pair. A shared year alone never merges, and a phrase that is in a large
  share of the plan's facts (the case's own protagonist) is not "specific".
* limits: at most ``MAX_IDEAS`` ideas and ``MAX_WORDS`` words per group.
"""

import re
from collections import Counter

MAX_IDEAS = 4
MAX_WORDS = 90
_MIN_LINK_WEIGHT = 2
_STRONG_LINK_WEIGHT = 4

_FLAGS = re.IGNORECASE | re.UNICODE
_YEAR = r"((?:19|20)\d{2})"
_SEP = r"\s*[/\-.]\s*"

_ROMAN = {"i": 1, "ii": 2, "iii": 3, "iv": 4}
_RANGE_SEP = r"\s*(?:-|–|—|(?:đến|tới)(?:\s+hết)?)\s*"
_DAY_SEP = r"\s*[/.]\s*"

# (name, regex) in priority order; matched spans are masked for later ones.
_TIME_PATTERNS = [
    # "từ ngày 8/12 đến 10/12", "8–9/12", "tuần 14-18/12": a span of days
    ("range_full", re.compile(
        r"(?<![\w/.,\-])((?:tuần(?:\s+từ)?|từ(?:\s+ngày)?|ngày)\s+)?(\d{1,2})" + _DAY_SEP
        + r"(\d{1,2})(?:" + _DAY_SEP + _YEAR + r")?" + _RANGE_SEP + r"(?:ngày\s+)?(\d{1,2})"
        + _DAY_SEP + r"(\d{1,2})(?:" + _DAY_SEP + _YEAR + r")?(?![\d/])", _FLAGS)),
    ("range_short", re.compile(
        r"(?<![\w/.,\-])((?:tuần(?:\s+từ)?|từ(?:\s+ngày)?|ngày)\s+)?(\d{1,2})" + _RANGE_SEP
        + r"(?:ngày\s+)?(\d{1,2})" + _DAY_SEP + r"(\d{1,2})(?:" + _DAY_SEP + _YEAR + r")?(?![\d/])",
        _FLAGS)),
    ("day_full", re.compile(
        r"(?:ngày\s+)?(\d{1,2})" + _SEP + r"(\d{1,2})" + _SEP + _YEAR + r"(?!\d)", _FLAGS)),
    ("day_words_year", re.compile(
        r"ngày\s+(\d{1,2})\s+tháng\s+(\d{1,2})\s+năm\s+" + _YEAR, _FLAGS)),
    ("day_words", re.compile(r"ngày\s+(\d{1,2})\s+tháng\s+(\d{1,2})(?!\d)", _FLAGS)),
    ("day_short", re.compile(r"ngày\s+(\d{1,2})" + _SEP + r"(\d{1,2})(?![\d/\-.]*\d)", _FLAGS)),
    ("month_year", re.compile(
        r"(đầu|giữa|cuối)?\s*tháng\s+(\d{1,2})(?:\s*(?:/|-|\.)\s*|\s+năm\s+)" + _YEAR, _FLAGS)),
    ("month", re.compile(r"(đầu|giữa|cuối)?\s*tháng\s+(\d{1,2})(?!\d)", _FLAGS)),
    ("quarter", re.compile(
        r"quý\s*([1-4]|IV|III|II|I)(?:\s*(?:/|-)\s*|\s+năm\s+)" + _YEAR + r"(?!\d)", _FLAGS)),
    ("quarter_bare", re.compile(r"quý\s*([1-4]|IV|III|II|I)(?![\w/])", _FLAGS)),
    ("year_part", re.compile(
        r"(nửa\s+đầu|nửa\s+cuối|đầu|giữa|cuối)\s+năm\s+" + _YEAR, _FLAGS)),
    ("year", re.compile(r"năm\s+" + _YEAR, _FLAGS)),
    # "Sáng 21/12", "vào 12/12": a day/month with no word "ngày"; only after a
    # word that introduces a date, so fractions and decree numbers stay out
    ("bare_day", re.compile(r"(?<![\w/.,\-])(\d{1,2})\s*/\s*(\d{1,2})(?![\d/\w])", _FLAGS)),
]
_BARE_CONTEXT = re.compile(
    r"(?:^|[,;:(“\"]\s*|\b(?:từ|vào|đến|tới|hết|trước|sau|ngày|hồi|lúc|khoảng|hôm|phiên|buổi|trận|rạng sáng|sáng"
    r"|trưa|chiều|tối|đêm)\s+)$", _FLAGS)
# "cùng ngày", "hôm sau"...: the day is only said by reference to another fact
_ANAPHORA = re.compile(
    r"\bcùng (?:ngày|lúc|thời điểm|đêm)\b|\b(?:ngày )?hôm (?:sau|trước|đó|qua)\b"
    r"|\bngày (?:kế tiếp|tiếp theo|hôm đó)\b|\bmột (?:ngày|tuần|tháng) sau\b", _FLAGS)
_PART_MONTHS = {"đầu": (1, 4), "giữa": (5, 8), "cuối": (9, 12),
                "nửa đầu": (1, 6), "nửa cuối": (7, 12)}
_PART_DAYS = {"đầu": (1, 10), "giữa": (11, 20), "cuối": (21, 31)}
# Words glued in front of a time phrase that go away with it.
_LEAD_WORDS = re.compile(
    r"(?:(?:từ|vào|khoảng|hồi|trong|lúc|ở|tới|đến|cuối cùng|xấp xỉ|ước tính)\s+)+$", _FLAGS)
_DANGLING = re.compile(
    r"(?:\bsinh|\bso với|\bvới|\bvà|\bcủa|\bhơn|\bkém|\bcho|\bcách|\bsau|\btrước|\bhết"
    r"|\btừ năm|\bđến năm|\bkể từ|\briêng|\bchỉ|\bmỗi|\bcả)\s*$",
    _FLAGS,
)
_TIMED_VERB = re.compile(
    r"(?:\btổ chức|\bdiễn ra|\bxảy ra|\bkhai mạc|\bbế mạc|\bra mắt|\bcông bố|\bban hành|\bbắt đầu"
    r"|\bkết thúc|\bkhởi công|\bkhánh thành|\btiến hành|\bkhai trương|\bhọp)\s*$", _FLAGS)
_CONNECTOR_HEAD = re.compile(
    r"^\s*(?:(?:cũng|cùng|và|nhưng|tuy nhiên|đồng thời|sau đó|trước đó|ngoài ra|tiếp theo|còn|thì|rồi)"
    r"\s*,?\s*)+$",
    _FLAGS,
)
# A date that is the baseline of a comparison cannot be lifted out of its sentence.
_COMPARATIVE = re.compile(
    r"\bso với\b|\bcùng kỳ\b|\bso sánh\b|\b(?:tăng|giảm)\s+từ\b"
    r"|\btừ\b(?:[^,.;]|[,.]\d){0,80}\b(?:xuống|lên)\b",
    re.IGNORECASE,
)
_DAYPART = re.compile(
    r"(rạng sáng|sáng sớm|sáng|trưa|chiều|tối|đêm)\s+(?:ngày\s+)?$", re.IGNORECASE)
# "phiên 17/12", "trận ngày 3/5": the noun belongs to the date phrase
_DAY_NOUN = re.compile(r"(phiên giao dịch|phiên|buổi|trận)\s+(?:ngày\s+)?$", re.IGNORECASE)
_CLOCK = re.compile(r"\b\d{1,2}h\d{0,2}\b|\b\d{1,2}\s*giờ\s*\d{0,2}(?!\s*\d*\s*phút)", re.IGNORECASE)
_LEAD_CONNECTOR = re.compile(
    r"^(?:tuy nhiên|đáng chú ý|ngoài ra|bên cạnh đó|đồng thời|hơn nữa|mặt khác|nhờ đó|do đó"
    r"|vì vậy|cũng|còn|và)\s*,?\s+", re.IGNORECASE)
_HEDGES = {"khoảng", "xấp xỉ", "ước tính"}
_TOKEN = re.compile(r"\w+", re.UNICODE)
_INITIAL = re.compile(r"(?:^|[.!?:;])\s*[“\"‘'(]?$")
_QUOTED = re.compile(r"[“\"‘]([^”\"’“]{2,60})[”\"’]")
_CONNECTORS = {"và", "của"}
_NUMBER = re.compile(r"\d+(?:[.,]\d+)*")


def _norm(text):
    return " ".join(_TOKEN.findall(text.lower()))


# ---------------------------------------------------------------- time -----

def _month_ord(month, day):
    return month * 32 + day


def _interval(name, groups):
    """-> (year, lo, hi, rank). rank: 0 day, 1 month/part-month, 2 part-year, 3 year."""
    g = [x.lower() if isinstance(x, str) else x for x in groups]
    if name == "day_full":
        d, m, y = int(g[0]), int(g[1]), int(g[2])
    elif name == "day_words_year":
        d, m, y = int(g[0]), int(g[1]), int(g[2])
    elif name in ("day_words", "day_short", "bare_day"):
        d, m, y = int(g[0]), int(g[1]), 0
    elif name in ("month_year", "month"):
        part = re.sub(r"\s+", " ", g[0]) if g[0] else None
        m, y = int(g[1]), int(g[2]) if name == "month_year" else 0
        if not 1 <= m <= 12:
            return None
        lo, hi = _PART_DAYS.get(part, (1, 31))
        return (y, _month_ord(m, lo), _month_ord(m, hi), 1)
    elif name in ("quarter", "quarter_bare"):
        q = _ROMAN.get(g[0]) or int(g[0])
        y = int(g[1]) if name == "quarter" else 0
        return (y, _month_ord(3 * q - 2, 1), _month_ord(3 * q, 31), 2)
    elif name in ("range_full", "range_short"):
        week = bool(g[0]) and g[0].strip().startswith("tuần")
        if name == "range_full":
            d1, m1, y1, d2, m2, y2 = g[1], g[2], g[3], g[4], g[5], g[6]
        else:
            d1, m1, y1, d2, m2, y2 = g[1], g[3], None, g[2], g[3], g[4]
        d1, m1, d2, m2 = int(d1), int(m1), int(d2), int(m2)
        y = int(y2 or y1 or 0)
        if not (1 <= d1 <= 31 and 1 <= d2 <= 31 and 1 <= m1 <= 12 and 1 <= m2 <= 12):
            return None
        lo, hi = _month_ord(m1, d1), _month_ord(m2, d2)
        if lo >= hi:
            return None
        return (y, lo, hi, 0, "tuần" if week else "khoảng")
    elif name == "year_part":
        part = re.sub(r"\s+", " ", g[0])
        lo, hi = _PART_MONTHS[part]
        return (int(g[1]), _month_ord(lo, 1), _month_ord(hi, 31), 2)
    else:  # year
        return (int(g[0]), _month_ord(1, 1), _month_ord(12, 31), 3)
    if not (1 <= d <= 31 and 1 <= m <= 12):
        return None
    return (y, _month_ord(m, d), _month_ord(m, d), 0)


def time_mentions(statement):
    """[(start, end, interval)] for every time phrase, non-overlapping."""
    taken = []
    found = []
    for name, pattern in _TIME_PATTERNS:
        for m in pattern.finditer(statement):
            span = m.span()
            if any(span[0] < e and s < span[1] for s, e in taken):
                continue
            interval = _interval(name, m.groups())
            if interval is None:
                continue
            if name == "bare_day" and not _BARE_CONTEXT.search(statement[: m.start()]):
                continue
            start = m.start()
            # a qualifier captured with leading spaces: trim them off the span
            while start < m.end() and statement[start].isspace():
                start += 1
            if len(interval) == 4:
                interval = interval + ("",)
            if interval[3] == 0 and not interval[4]:
                dp = _DAYPART.search(statement[:start])
                if dp:
                    start = dp.start()
                    interval = interval[:4] + (re.sub(r"\s+", " ", dp.group(1).lower()),)
            if interval[3] == 0 and not interval[4]:
                noun = _DAY_NOUN.search(statement[:start])
                if noun:
                    start = noun.start()
            taken.append((start, m.end()))
            found.append((start, m.end(), interval))
    return sorted(found)


def _compatible(a, b):
    if a == b:
        return True
    if a[0] != b[0] or a[4] != b[4]:  # other year, other part of the day / clock time
        return False
    wide, narrow = (a, b) if a[3] > b[3] else (b, a)
    # only a part of a year inside the year; never day-in-month / day-in-year
    return wide[3] == 3 and narrow[3] == 2 and wide[1] <= narrow[1] and narrow[2] <= wide[2]


def _strip_time(statement, start, end):
    """(cleaned statement, hedge) with the time phrase cut out, or None when
    removing it would break the sentence."""
    head, tail = statement[:start], statement[end:]
    lead = _LEAD_WORDS.search(head)
    hedge = ""
    removed_prep = False
    if lead:
        words = lead.group(0).lower()
        hedge = next((h for h in _HEDGES if h in words), "")
        head = head[: lead.start()]
        removed_prep = True
    if _DANGLING.search(head):
        return None  # "sinh năm 1982", "so với năm 2024": the date is an argument
    if not removed_prep and _TIMED_VERB.search(head):
        return None  # "tổ chức sáng 22/12, Sở ...": cutting it leaves the verb hanging
    # a bare connector left in front ("Cũng trong tháng 3," / "Sau đó, ...")
    if _CONNECTOR_HEAD.match(head):
        head = ""
    tail_stripped = tail.lstrip()
    if not head.strip():  # time phrase opens the sentence
        if tail_stripped[:1] in (",", ";"):
            tail = tail_stripped[1:]
        elif not removed_prep:
            return None  # "Năm 2019 đánh dấu ..." -- the date is the subject
        else:
            tail = tail_stripped
        cleaned = tail.strip()
    else:
        nxt = tail_stripped[:1]
        if nxt == ":" and not removed_prep and len(head.split()) <= 6:
            # headline form "Chứng khoán ngày 17/12: VN-Index giảm ...": the heading
            # words stay as a label of the sentence
            cleaned = head.rstrip() + ": " + tail_stripped[1:].strip()
        elif nxt and nxt not in ",;.)" and not removed_prep:
            return None
        else:
            cleaned = (head.rstrip() + ("" if nxt in (",", ";", ".", ")", "") else " ")
                       + tail_stripped)
    cleaned = re.sub(r"\(\s*\)", "", cleaned)
    cleaned = re.sub(r"\s+([,;.])", r"\1", cleaned)
    cleaned = re.sub(r"([,;])\s*([,;.])", r"\2", cleaned)
    cleaned = re.sub(r"\s{2,}", " ", cleaned).strip(" ,;")
    if len(cleaned.split()) < 4:
        return None
    lead = _LEAD_CONNECTOR.match(cleaned)
    if lead and len(cleaned.split()) - len(lead.group(0).split()) >= 4:
        cleaned = cleaned[lead.end():]
    cleaned = cleaned[0].upper() + cleaned[1:]
    if cleaned[-1] not in ".!?…\"”":
        cleaned += "."
    return cleaned, hedge


# --------------------------------------------------------------- topic -----

def _entities(text):
    """{normalised phrase: weight} -- quoted titles and capitalised runs."""
    found = {}
    for m in _QUOTED.finditer(text):
        key = _norm(m.group(1))
        if key:
            found[key] = 2 if len(key.split()) > 1 else 1
    tokens = [(m.group(0), m.start()) for m in _TOKEN.finditer(text)]
    runs, current = [], []
    for i, (tok, pos) in enumerate(tokens):
        cap = tok[0].isupper() and not tok.isdigit()
        if cap:
            current.append(i)
        elif tok.lower() in _CONNECTORS and current and i + 1 < len(tokens) \
                and tokens[i + 1][0][0].isupper():
            current.append(i)
        else:
            if current:
                runs.append(current)
            current = []
    if current:
        runs.append(current)
    for run in runs:
        parts = [run]
        # also each capitalised piece on its own ("Bạn và Bè" -> "Bạn", "Bè")
        pieces, cur = [], []
        for i in run:
            if tokens[i][0].lower() in _CONNECTORS:
                if cur:
                    pieces.append(cur)
                cur = []
            else:
                cur.append(i)
        if cur:
            pieces.append(cur)
        if len(pieces) > 1:
            parts += pieces
        for part in parts:
            first = part[0]
            before = text[: tokens[first][1]]
            if len(part) == 1 and (first == 0 or _INITIAL.search(before)):
                continue  # one capitalised word opening a sentence: just grammar
            key = _norm(" ".join(tokens[i][0] for i in part))
            if len(key) < 3:
                continue
            found[key] = max(found.get(key, 0), 2 if len(part) > 1 else 1)
    return found


def _rare_numbers(text):
    out = set()
    for m in _NUMBER.finditer(text):
        raw = m.group(0)
        if re.search(r"[.,]", raw) or len(raw) >= 4:
            out.add(raw)
    return out


def _bigrams(text):
    toks = _TOKEN.findall(text.lower())
    return {f"{a} {b}" for a, b in zip(toks, toks[1:]) if len(a) + len(b) >= 6}


class _Topic:
    def __init__(self, masked):
        self.entities = _entities(masked)
        self.numbers = _rare_numbers(masked)
        self.bigrams = _bigrams(masked)


def _df_limit(n):
    return max(2, (n * 3) // 4) if n < 20 else max(10, n // 5)


def _link_weight(a, b, df, limit):
    """(total, strong): ``strong`` is the part that comes from a shared name or
    number -- a shared stretch of ordinary words is weaker evidence."""
    weight = 0
    for key in a.entities.keys() & b.entities.keys():
        # a phrase in a big share of the plan is the case's own subject: it
        # counts for little on its own
        weight += 1 if df["e"][key] > limit else max(a.entities[key], b.entities[key])
    for key in a.numbers & b.numbers:
        if df["n"][key] <= limit:
            weight += 2
    strong = weight
    shared = [k for k in a.bigrams & b.bigrams if df["b"][k] <= limit]
    if len(shared) >= 3:
        weight += 2
    elif shared:
        weight += 1
    return weight, strong


# -------------------------------------------------------------- grouping ---

def _prepare(facts):
    prepared = []
    for index, fact in enumerate(facts):
        if fact["fact_id"].startswith("timeline_"):
            continue
        statement = fact["statement"]
        if _COMPARATIVE.search(statement) or _ANAPHORA.search(statement):
            continue
        mentions = time_mentions(statement)
        if not mentions or len({m[2] for m in mentions}) != 1:
            continue
        start, end, interval = mentions[0]
        clocks = sorted({c.lower().replace(" ", "") for c in _CLOCK.findall(statement)})
        interval = interval[:4] + (interval[4] + "|" + ",".join(clocks),)
        if re.search(r"(?:^|\s)[A-ZĐ]\.\s*$", statement.strip()):
            continue  # cut-off fragment ("..., J.")
        stripped = _strip_time(statement, start, end)
        if stripped is None:
            continue
        # every mention must go (same moment said twice): cut the last first
        idea, hedge = stripped
        lead_m = _LEAD_WORDS.search(statement[:start])
        lead_words = lead_m.group(0).lower() if lead_m else ""
        # "từ 1/1/2027" (starting) and "đến 5/3" (until) are not "on" the date
        lead = ("từ" if re.search(r"\btừ\b", lead_words)
                else "đến" if re.search(r"\b(?:đến|tới)\b", lead_words) else "")
        masked = statement[:start] + " " + statement[end:]
        prepared.append({
            "index": index, "fact": fact, "interval": interval,
            "label": statement[start:end].strip(), "hedge": hedge, "lead": lead,
            "idea": idea, "topic": _Topic(masked),
        })
    return prepared


def _digits(text):
    return Counter(re.findall(r"\d+", text))


_REPEAT_COVERAGE = 0.8


_STOP = {"và", "của", "là", "có", "ở", "vào", "tại", "trong", "cho", "các", "những", "một",
         "đã", "sẽ", "được", "với", "để", "này", "đó", "cũng", "còn", "thì", "mà", "từ", "do"}


def _content_words(text):
    return {t for t in _TOKEN.findall(text.lower()) if t not in _STOP and (len(t) > 1 or t.isdigit())}


def _is_repeat(idea, others):
    """True when everything ``idea`` says (words and numbers) is already in the
    other ideas: saying it again would only make the scene repeat itself."""
    words = _content_words(idea)
    if len(words) < 3:
        return False
    covered = set().union(*(_content_words(o) for o in others)) if others else set()
    if _digits(idea) - _digits(" ".join(others)):
        return False
    other_tokens = set(_TOKEN.findall(" ".join(others).lower()))
    for tok in _TOKEN.findall(idea)[1:]:
        if tok[0].isupper() and not tok.isdigit() and tok.lower() not in other_tokens:
            return False  # a name only this idea carries
    # a restated figure ("... 36,17 điểm" said twice) needs less overlap
    need = 0.6 if _digits(idea) else _REPEAT_COVERAGE
    missing = words - covered
    if len(words & covered) / len(words) < need:
        return False
    # little left over: one word without a figure, a few words around a restated figure
    return len(missing) <= (3 if _digits(idea) else 1)


def _render(label, ideas):
    kept = []
    for idea in ideas:
        n = _norm(idea)
        if any(n in _norm(k) for k in kept):
            continue
        kept = [k for k in kept if _norm(k) not in n] + [idea]
    # drop an idea the others already cover (longest ideas decide first)
    for idea in sorted(kept, key=lambda i: len(i.split())):
        others = [k for k in kept if k is not idea]
        if len(kept) > 1 and _is_repeat(idea, others):
            kept = others
    return f"{label}: {' '.join(kept)}"


def _frame(text):
    return set(_TOKEN.findall(_NUMBER.sub(" # ", text.lower())))


def _siblings(a, b):
    """Parallel sentences that differ only by their figures (tiers of a
    schedule, the same stat for two teams): never one scene."""
    fa, fb = _frame(a), _frame(b)
    if not (fa | fb) or len(fa & fb) / len(fa | fb) < 0.6:
        return False
    da, db = set(_digits(a)), set(_digits(b))
    # one side merely lacking a figure the other states is a repeat, not a tier
    return bool(da and db) and not (da <= db or db <= da)


def _sentence(statement):
    statement = statement.strip()
    return statement if statement[-1:] in ".!?…\"”" else statement + "."


def _group_lead(members):
    """"từ" / "đến" kept in the label only when every member says it."""
    leads = {m["lead"] for m in members}
    return leads.pop() if len(leads) == 1 else ""


def _group_label(members):
    # never claim more precision than the least precise member ("năm 2019"
    # beside "đầu năm 2019" -> "năm 2019"); among equals, the commonest wording
    widest = max(m["interval"][3] for m in members)
    labels = Counter(
        re.sub(r"\s+", " ", m["label"]).lower()
        for m in members
        if m["interval"][3] == widest
    )
    top = labels.most_common(1)[0][0]
    hedge = "khoảng " if any(m["hedge"] for m in members) else ""
    lead = _group_lead(members)
    text = (lead + " " if lead else "") + hedge + top
    return text[0].upper() + text[1:]


def plan_time_groups(facts):
    """Groups of >= 2 facts: [{"ids", "label", "statement"}]. Pure function."""
    prepared = _prepare(facts)
    if len(prepared) < 2:
        return []
    df = {"e": Counter(), "n": Counter(), "b": Counter()}
    for fact in facts:
        topic = _Topic(fact["statement"])
        df["e"].update(topic.entities.keys())
        df["n"].update(topic.numbers)
        df["b"].update(topic.bigrams)
    limit = _df_limit(len(facts))

    groups = []
    for item in prepared:
        best, best_weight = None, 0
        for group in groups:
            if len(group) >= MAX_IDEAS:
                continue
            ideas = [m["idea"] for m in group] + [item["idea"]]
            if len(_render("", ideas).split()) > MAX_WORDS:  # repeats do not count
                continue
            if not all(_compatible(item["interval"], m["interval"]) for m in group):
                continue
            if any(_siblings(item["idea"], m["idea"]) for m in group):
                continue
            links = [_link_weight(item["topic"], m["topic"], df, limit) for m in group]
            weight = max(w for w, _ in links)
            if weight < _MIN_LINK_WEIGHT:
                continue
            # a third idea must hold to the group, not to one member only
            if len(group) >= 2 and weight < _STRONG_LINK_WEIGHT \
                    and sum(w >= _MIN_LINK_WEIGHT for w, _ in links) < 2:
                continue
            if all(item["interval"] == m["interval"] for m in group):
                weight += 0.5  # same wording of the moment beats a nested one
            if weight > best_weight:
                best, best_weight = group, weight
        if best is None:
            groups.append([item])
        else:
            best.append(item)

    result = []
    for group in groups:
        if len(group) < 2:
            continue
        label = _group_label(group)
        # a member more precise than the label ("đầu năm 2027" under "Năm 2027")
        # keeps its own time phrase: the original sentence goes in whole
        top = max(m["interval"][3] for m in group)
        lead = _group_lead(group)
        ideas = [
            m["idea"] if m["interval"][3] == top and m["lead"] == lead
            else _sentence(m["fact"]["statement"])
            for m in group
        ]
        statement = _render(label, ideas)
        merged_digits = _digits(statement)
        if any(
            _digits(m["fact"]["statement"]) - merged_digits for m in group
        ):
            continue  # would lose a number -> leave the facts alone
        result.append({"ids": [m["fact"]["fact_id"] for m in group],
                       "label": label, "statement": statement})
    return result


def merge_facts_by_time(facts, merged_into, absorb):
    """Apply ``plan_time_groups``; ``absorb`` is fact_condenser._absorb."""
    by_id = {f["fact_id"]: f for f in facts}
    dropped = set()
    for group in plan_time_groups(facts):
        target = by_id[group["ids"][0]]
        for fact_id in group["ids"][1:]:
            absorb(target, by_id[fact_id], group["statement"])
            merged_into[fact_id] = target["fact_id"]
            dropped.add(fact_id)
        target["statement"] = group["statement"]
    return [f for f in facts if f["fact_id"] not in dropped]
