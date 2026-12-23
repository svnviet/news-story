"""Second round of a case dossier: merge facts that state the SAME claim.

A case's clusters each carry their own fact sheet, and a dozen publishers
phrase "8 bị can bị khởi tố theo khoản 2 Điều 288" a dozen ways. Counting
every wording as a separate fact inflates slot coverage (one claim reported
ten times looks like ten facts) and wastes the video's word budget on
repeats. This folds paraphrases into one claim and records how many
distinct clusters support it -- a corroboration signal later steps can use
to prefer well-attested claims.

Merge rule: normalised-token Jaccard >= PARAPHRASE_THRESHOLD against a
claim's REPRESENTATIVE (not the growing union, so a chain of loosely
related sentences cannot drift into one claim), and never when both
sentences carry numbers and the number sets differ ("8 bị can" vs "6 bị
can"). Sentence text is never rewritten: the representative's wording is
kept verbatim.

Names guard: profile sentences share a template ("X xuất thân trong gia
đình có truyền thống nghệ thuật") across different people, so two sentences
that both name someone but share no name are different claims.

Place guard: sentences about different provinces are never one claim, even
when they share a name such as "Công an" (pipeline/facts/place_guard.py)."""

import re
from dataclasses import dataclass, field

from pipeline.facts.place_guard import places_conflict
from pipeline.grouping.matching_utils import text_tokens

PARAPHRASE_THRESHOLD = 0.5
# Very short sentences share too few tokens for Jaccard to mean anything.
MIN_TOKENS_TO_MERGE = 5
# A representative longer than this is a poor spoken line; prefer a shorter
# paraphrase when one exists.
PREFERRED_MAX_WORDS = 45

_NUMBER = re.compile(r"\d[\d.,]*")


@dataclass
class _Claim:
    tokens: set
    numbers: frozenset
    names: frozenset
    members: list = field(default_factory=list)  # fact dicts, input order


def _numbers(sentence: str) -> frozenset:
    return frozenset(m.rstrip(".,") for m in _NUMBER.findall(sentence))


def _names(sentence: str) -> frozenset:
    """Normalised tokens of capitalised words that are not sentence-initial
    (people, places, outlets, titles)."""
    found, at_start = set(), True
    for word in sentence.split():
        bare = word.strip("\"“”‘’'()[],;:.!?-–")
        if bare and not at_start and bare[0].isupper():
            found |= text_tokens(bare)
        at_start = word[-1:] in ".!?"
    return frozenset(found)


def _same_claim(tokens, numbers, names, claim: _Claim) -> bool:
    if len(tokens) < MIN_TOKENS_TO_MERGE or len(claim.tokens) < MIN_TOKENS_TO_MERGE:
        return False
    if numbers and claim.numbers and numbers != claim.numbers:
        return False
    if names and claim.names and not names & claim.names:
        return False
    union = tokens | claim.tokens
    return len(tokens & claim.tokens) / len(union) >= PARAPHRASE_THRESHOLD


def _representative(members: list[dict]) -> dict:
    """Confirmed beats single-source; then a sentence short enough to speak;
    then the longer of those (more detail); input order breaks ties, so the
    seed cluster's wording wins."""

    def rank(indexed):
        index, fact = indexed
        words = len(fact["sentence"].split())
        return (
            fact["confirmed"],
            words <= PREFERRED_MAX_WORDS,
            words if words <= PREFERRED_MAX_WORDS else -words,
            -index,
        )

    return max(enumerate(members), key=rank)[1]


def consolidate(facts: list[dict]) -> list[dict]:
    """`facts`: dicts with cluster_id, fact_id, sentence, confirmed, slots.
    Returns one dict per claim: the representative's fields plus
    `support_count` (distinct clusters stating it), `support_clusters`,
    `variants` (every member's cluster_id/fact_id, representative included)
    and `slots` (union across members), in order of first appearance."""
    claims: list[_Claim] = []
    for fact in facts:
        tokens = text_tokens(fact["sentence"])
        numbers = _numbers(fact["sentence"])
        names = _names(fact["sentence"])
        target = next(
            (
                c
                for c in claims
                if _same_claim(tokens, numbers, names, c)
                and not any(
                    places_conflict(fact["sentence"], member["sentence"])
                    for member in c.members
                )
            ),
            None,
        )
        if target is None:
            claims.append(_Claim(tokens, numbers, names, [fact]))
        else:
            target.members.append(fact)

    consolidated = []
    for claim in claims:
        head = _representative(claim.members)
        clusters = list(dict.fromkeys(m["cluster_id"] for m in claim.members))
        slots = list(dict.fromkeys(s for m in claim.members for s in m["slots"]))
        consolidated.append(
            {
                "cluster_id": head["cluster_id"],
                "fact_id": head["fact_id"],
                "sentence": head["sentence"],
                "confirmed": any(m["confirmed"] for m in claim.members),
                "on_topic": any(m.get("on_topic", True) for m in claim.members),
                "slots": slots,
                # Articles (source items) that state this claim, any variant.
                "source_item_ids": list(
                    dict.fromkeys(
                        i for m in claim.members for i in m.get("source_item_ids") or []
                    )
                ),
                "support_count": len(clusters),
                "support_clusters": clusters,
                "variants": [
                    {
                        "cluster_id": m["cluster_id"],
                        "fact_id": m["fact_id"],
                        "source_item_ids": m.get("source_item_ids") or [],
                    }
                    for m in claim.members
                ],
            }
        )
    return consolidated
