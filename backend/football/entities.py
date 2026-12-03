"""Language-agnostic football entity extraction. Pure: no DB, no network.

Teams and competitions come from a reviewed alias table (aliases.yaml); people
are found as capitalised names the table does not cover. Numbers (scores,
fees) and an event type come from small multilingual lexicons. Everything
works on an accent-folded copy of the text with the same length as the
original, so a match position can be checked against the original casing.
"""

import html
import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

import yaml

TEAM_WEIGHT = 1.0
PERSON_WEIGHT = 0.5
WEAK_WEIGHT = 0.5
COMPETITION_WEIGHT = 0.25
LEAD_CHARS = 600


def fold(text: str) -> str:
    """Lower-case, accent-free copy of `text` with exactly the same length."""
    out = []
    for char in text:
        base = unicodedata.normalize("NFD", char)[:1]
        out.append({"đ": "d", "ß": "s", "ø": "o", "æ": "a", "œ": "o", "ł": "l"}.get(base.lower(), base.lower()))
    return "".join(out)


@dataclass(frozen=True)
class Entity:
    key: str
    type: str  # team | competition | person
    weight: float
    name: str = ""


@dataclass
class ArticleSignals:
    entities: dict[str, Entity] = field(default_factory=dict)
    title_entities: set[str] = field(default_factory=set)
    scores: set[str] = field(default_factory=set)  # "2-1", from the title
    fees: set[str] = field(default_factory=set)  # "50000000"
    event_type: str = "other"

    def weight_of(self, keys) -> float:
        return sum(self.entities[k].weight for k in keys)


# ---- gazetteer ---------------------------------------------------------------

class Gazetteer:
    """Alias table -> longest-first matching on folded text."""

    def __init__(self, data: dict):
        self.entries: list[tuple[str, str, str, str, bool]] = []  # folded alias, key, type, name, weak
        for kind, group in (("team", data.get("teams") or {}), ("competition", data.get("competitions") or {})):
            for slug, spec in group.items():
                key = f"{kind}:{slug}"
                for alias in spec.get("aliases") or []:
                    self.entries.append((fold(alias), key, kind, spec["name"], False))
                for alias in spec.get("weak") or []:
                    self.entries.append((fold(alias), key, kind, spec["name"], True))
        self.entries.sort(key=lambda e: -len(e[0]))
        self._pattern = re.compile(
            r"(?<![\w])(" + "|".join(re.escape(e[0]) for e in self.entries) + r")(?![\w])"
        )
        self._by_alias: dict[str, list] = {}
        for entry in self.entries:
            self._by_alias.setdefault(entry[0], []).append(entry)

    @classmethod
    def load(cls, path: Path | None = None) -> "Gazetteer":
        path = path or Path(__file__).with_name("aliases.yaml")
        with path.open(encoding="utf-8") as stream:
            return cls(yaml.safe_load(stream))

    def find(self, original: str) -> tuple[list[Entity], list[tuple[int, int]]]:
        """Entities in `original` and the (start, end) spans they covered."""
        folded = fold(original)
        found: dict[str, Entity] = {}
        spans: list[tuple[int, int]] = []
        for match in self._pattern.finditer(folded):
            start, end = match.span(1)
            for _alias, key, kind, name, weak in self._by_alias[match.group(1)][:1]:
                if weak and not original[start:start + 1].isupper():
                    continue
                weight = COMPETITION_WEIGHT if kind == "competition" else (WEAK_WEIGHT if weak else TEAM_WEIGHT)
                if key not in found or found[key].weight < weight:
                    found[key] = Entity(key, kind, weight, name)
                spans.append((start, end))
        return list(found.values()), spans


# ---- people ------------------------------------------------------------------

_CAP_NAME = re.compile(r"\b([A-ZÀ-Ý][\w'’\-]{2,}(?:\s+(?:de|di|da|del|van|von|der|dos|do|le|la|el|al|ben)?\s*[A-ZÀ-Ý][\w'’\-]{2,}){0,2})")
_NOT_NAMES = set(fold(w) for w in """
    the and for with after before how why what when who this that over from into amid
    january february march april may june july august september october november december
    monday tuesday wednesday thursday friday saturday sunday premier league serie liga ligue bundesliga
    champions europa conference cup transfer transfers news live video watch preview report reports
    gennaio febbraio marzo aprile maggio giugno luglio agosto settembre ottobre novembre dicembre
    enero febrero marzo abril mayo junio julio agosto septiembre octubre noviembre diciembre
    janvier fevrier mars avril juin juillet aout septembre octobre novembre decembre
    lunedi martedi mercoledi giovedi venerdi sabato domenica lunes martes miercoles jueves viernes sabado domingo
    lundi mardi mercredi jeudi vendredi samedi dimanche montag dienstag mittwoch donnerstag freitag samstag sonntag
    mercato calciomercato mercado fichajes tutti ultime notizie gli ultimas noticias derniere dernieres actualite
    arsenal liverpool chelsea england gunners reds blues united city
    prem rumours rumors report breaking exclusive official ufficiale oficial officiel
""".split())


_LOWER_WORD = re.compile(r"(?<![\w'’-])([a-zà-ÿ][\w'’-]{2,})(?![\w'’-])")
COMMON_WORD_MIN_COUNT = 3


def build_common_words(texts) -> frozenset:
    """Words the corpus uses in lower case at least COMMON_WORD_MIN_COUNT times.
    A capitalised "Siempre", "Football" or "Head" in a headline is then just a
    sentence-initial common word, not a person. Language-agnostic by design."""
    counts: dict[str, int] = {}
    for text in texts:
        for word in _LOWER_WORD.findall(html.unescape(text or "")):
            key = fold(word)
            counts[key] = counts.get(key, 0) + 1
    return frozenset(w for w, n in counts.items() if n >= COMMON_WORD_MIN_COUNT)


def find_people(original: str, spans: list[tuple[int, int]], common_words: frozenset = frozenset()) -> set[str]:
    """Capitalised names (1-3 words) outside the spans the gazetteer already used."""
    people: set[str] = set()
    for match in _CAP_NAME.finditer(original):
        start, end = match.span(1)
        if any(s <= start < e or s < end <= e for s, e in spans):
            continue
        words = [w for w in match.group(1).split() if fold(w) not in _NOT_NAMES and fold(w) not in common_words]
        words = [w for w in words if len(w) >= 3]
        if words:
            people.add(fold(words[-1]))  # the surname: "Alex Scott" and "Scott" are the same person here
    return people


# ---- numbers and event type ---------------------------------------------------

_SCORE = re.compile(r"(?<![\d/.:-])(\d{1,2})\s?[-–:]\s?(\d{1,2})(?![\d/:.-])")
_MONEY = re.compile(
    r"(?:[£€$]\s?(\d[\d.,]*)\s?(?:m\b|million|millones|milioni|millions|mio\.?|miljoen|milhoes|bn\b)?"
    r"|(\d[\d.,]*)\s?(?:m\b|million|millones|milioni|millions|mio\.?|miljoen|milhoes|millions d'euros)\s?(?:£|€|euros?|pounds?|libras|sterline)?)",
    re.IGNORECASE,
)

_CUES = {
    "preview": (
        "preview", "probable", "probabili formazioni", "formazioni", "alineaciones", "alineacion", "previa",
        "anteprima", "compos probables", "aufstellung", "where to watch", "dove vedere", "predicted", "kick-off",
        "kick off", "en directo", "diretta", "live blog", "minute by minute",
    ),
    "staff": (
        "injur", "lesion", "infortun", "blessure", "verletz", "blessé", "sack", "sacked", "appoint", "despid",
        "esonero", "exoner", "entlass", "suspend", "squalific", "sancion", "sanction", "red card", "ruled out",
        "miss", "baja", "lesionado", "indisponibil", "forfait", "ausfall", "surgery", "operaci", "intervento",
    ),
    "transfer": (
        "transfer", "signing", "sign ", "signs", "bid", "loan", "fee", "deal", "fichaje", "fichar", "traspaso",
        "cesion", "calciomercato", "trattativa", "acquisto", "cessione", "mercato", "transfert", "pret", "recrue",
        "wechsel", "ablose", "verpflichtung", "overgang", "transferencia", "contratacao", "contract", "contrato",
        "contratto", "rinnovo", "renewal", "target", "interested", "interesado", "interessato", "intéressé",
    ),
}


def _has_cue(cue: str, folded: str) -> bool:
    return re.search(r"(?<![\w])" + re.escape(cue), folded) is not None


def classify_event(title_folded: str, lead_folded: str, has_score: bool) -> str:
    if has_score:
        return "result"
    scores = {}
    for name, cues in _CUES.items():
        weight = sum(3 for cue in cues if _has_cue(cue, title_folded)) + sum(1 for cue in cues if _has_cue(cue, lead_folded))
        if weight:
            scores[name] = weight
    if not scores:
        return "other"
    return max(scores, key=scores.get)


def _fee(text: str) -> set[str]:
    out = set()
    for match in _MONEY.finditer(text):
        raw = match.group(1) or match.group(2) or ""
        digits = re.sub(r"[^\d]", "", raw.replace(",", ".").split(".")[0])
        if digits and int(digits) >= 1:
            out.add(digits)
    return out


# ---- the extractor ---------------------------------------------------------------

class EntityExtractor:
    def __init__(self, gazetteer: Gazetteer | None = None, common_words: frozenset = frozenset()):
        self.gazetteer = gazetteer or Gazetteer.load()
        self.common_words = common_words

    def extract(self, title: str, text: str = "") -> ArticleSignals:
        title = html.unescape(title or "").strip()
        lead = html.unescape(text or "")[:LEAD_CHARS]
        signals = ArticleSignals()

        title_entities, title_spans = self.gazetteer.find(title)
        lead_entities, lead_spans = self.gazetteer.find(lead)
        for entity in title_entities:
            signals.entities[entity.key] = entity
            signals.title_entities.add(entity.key)
        for entity in lead_entities:
            signals.entities.setdefault(entity.key, entity)

        for name in find_people(title, title_spans, self.common_words) | find_people(lead, lead_spans, self.common_words):
            key = f"person:{name}"
            signals.entities.setdefault(key, Entity(key, "person", PERSON_WEIGHT, name))
            if name in fold(title):
                signals.title_entities.add(key)

        team_count = sum(1 for e in title_entities if e.type == "team")
        for match in _SCORE.finditer(title):
            a, b = int(match.group(1)), int(match.group(2))
            if team_count >= 1 and a <= 12 and b <= 12:
                signals.scores.add(f"{a}-{b}")
        signals.fees = _fee(title + " " + lead)
        signals.event_type = classify_event(fold(title), fold(lead), bool(signals.scores) and team_count >= 2)
        return signals
