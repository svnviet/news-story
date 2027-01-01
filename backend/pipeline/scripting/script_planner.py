"""Produces a structured Script Plan -- section order, selected facts,
certainty/attribution, duration budget, constraints -- for a future LLM
writer to turn into prose. Deliberately writes no Vietnamese sentences
itself: `sentence_raw` is always a fact's own `sentence` field verbatim,
straight from the evidence text (see facts/local_fact_extractor.py). Replaces the
old ScriptRenderer/ScriptService, which rendered final prose via YAML phrase
templates -- redundant, since news-vimo-ai runs its own SCRIPT_GENERATION
LLM stage on the StoryPlan built from this plan (pipeline/video/story_plan.py).
"""

import logging
import re
import unicodedata
import uuid
from datetime import datetime, timezone

from pipeline.facts.place_guard import places_conflict
from settings import Config

from .content_choice import AUTO_TEMPLATE_ID, TemplateChooser, content_rules, must_tell_first
from .duration_validator import ScriptDurationValidator
from .script_context_builder import ScriptContextBuilder
from .script_template import ScriptTemplateLoader

log = logging.getLogger("story_api.scripting")

# vimo-ai's own duration-estimate formula (see VimoClient.get_tts_settings),
# used to convert its speaking_rate into an effective words-per-second.
VIMO_BASE_WORDS_PER_MINUTE = 150

# Empirical correction on top of the formula above -- vimo-ai's own
# documented formula under-predicts real rendered speech. Measured
# 2026-10-05 from a real render (project cmutmdt5q00kduikkmr6gjwpm, voice
# vi-VN-Wavenet-A, speaking_rate=1.3): the approved script's 1,360
# narration words produced 283.28s of actual audio (GET :id/output's
# durationMs) -- ~4.80 words/second -- vs. the formula's own
# 150*1.3/60 = 3.25 words/second for that same speaking_rate, i.e. the
# formula undershoots this voice's real pace by ~48%. Single data point so
# far: re-measure the same way (an approved script's total narration word
# count vs. its finished render's durationMs) as more real renders
# complete, and adjust this factor rather than assuming it's exact.
VIMO_SPEAKING_RATE_CORRECTION = 1.48

# predicate values that mean "someone is saying something" -- these facts
# keep attribution.speaker and certainty "attributed"; anything else
# single-sourced is plain reporting, certainty "single_source".
ATTRIBUTION_PREDICATES = {
    "cho biết",
    "khẳng định",
    "nhận định",
    "cho rằng",
    "tuyên bố",
    "phát biểu",
    "thông báo",
    "xác nhận",
}

# Fallback signals for when predicate/subject come back blank -- a known
# upstream fact-extraction gap (see facts/local_fact_extractor.py), not a
# script_planner.py bug -- but leaving a fact like that unattributed lets a
# personal opinion/assessment ("Chuyên gia: 'chưa thể nói...'") read as
# Tin360's own objective conclusion instead of someone's quoted view. Any
# quote punctuation, or a marker phrase for a personal
# assessment/first-person opinion, is treated as still needing "Theo..."
# framing even without a matched predicate.
_ATTRIBUTION_QUOTE_CHARS = ('"', "“", "”", "‘", "’")
_ATTRIBUTION_TEXT_MARKERS = (
    "chuyên gia",
    "tôi cho rằng",
    "tôi nghĩ",
    "theo tôi",
    "quan điểm của",
)


def _has_attribution_text_signal(sentence):
    text = sentence or ""
    if any(ch in text for ch in _ATTRIBUTION_QUOTE_CHARS):
        return True
    lowered = text.casefold()
    return any(marker in lowered for marker in _ATTRIBUTION_TEXT_MARKERS)

DEFAULT_CONSTRAINTS = [
    "Không thêm thông tin ngoài selected facts",
    "Giữ nguyên tên và số liệu",
    "Giữ attribution",
    "Không tự giải quyết conflict",
    "Không thay đổi modality",
]



def _narration_word_count(sections):
    """Total spoken word count across sections, excluding `hook`: hook is
    always either empty or a verbatim copy of main_event's sentence (see
    hook_items in build()), so counting both would charge the same words
    against the duration budget twice."""
    return sum(
        len(item["sentence_raw"].split())
        for section in sections
        for item in section["items"]
        if section["section"] != "hook"
    )


def _item_from_fact(fact, certainty):
    return {
        "fact_id": fact.get("fact_id"),
        "sentence_raw": fact.get("sentence") or "",
        "certainty": certainty,
        "source_ids": fact.get("citation_source_item_ids", []),
        "citations": [],
    }


def _explanation_certainty(fact):
    predicate = str(fact.get("predicate") or "").strip().casefold()
    if predicate in ATTRIBUTION_PREDICATES:
        return "attributed"
    subject = str(fact.get("subject") or "").strip()
    if not predicate and not subject and _has_attribution_text_signal(fact.get("sentence")):
        return "attributed"
    return "single_source"


def _fact_certainty(fact):
    return (
        _explanation_certainty(fact)
        if fact.get("status") == "single_source"
        else "corroborated"
    )


# "Các quan điểm mâu thuẫn phải được phân biệt theo nguồn" -- _valid_conflict
# (script_context_builder.py) already restricts a conflict's field to just
# these 5 keys, so this map is exhaustive, not a fallback table.
_CONFLICT_FIELD_LABELS = {
    "victim_count": "số người bị ảnh hưởng",
    "amount": "số tiền/giá trị liên quan",
    "percentage": "tỷ lệ phần trăm",
    "event_time": "thời điểm xảy ra",
    "location": "địa điểm",
}


def _conflict_sentence(conflict, source_names):
    """Names which source says what, instead of a generic "chưa thống
    nhất giữa các nguồn" that states disagreement exists but drops what
    it actually is. Applies to every template (all of them render
    conflicting_information the same way) -- unlike the qa_blocks-only
    changes elsewhere in this file, there's no template-specific behavior
    to preserve here, just a strictly more informative sentence for the
    same fact_id/shape."""
    label = _CONFLICT_FIELD_LABELS.get(conflict["field"], conflict["field"])
    parts = []
    for value in conflict.get("values", []):
        names = sorted(
            {source_names.get(str(sid), sid) for sid in value.get("source_item_ids", [])}
        ) or ["một số nguồn"]
        parts.append(f"{', '.join(names)} nêu {value.get('value', '')}")
    return f"Về {label}, các nguồn chưa thống nhất: " + "; ".join(parts) + "."


# Canonical questions a real Q&A-structured video should answer -- not a
# periodic question inserted every N facts (that produced a long-form
# video with a question-shaped hook/closing, not an actual Q&A structure).
# Each bucket is only ever populated from facts the selected pool can
# already answer (keyword-matched against sentence_raw, same technique as
# ATTRIBUTION_PREDICATES above) -- a bucket nothing matches keeps
# status="unanswerable" and is narrated as an explicit acknowledgment of
# that gap, never invented to fill the slot.
#
# Open/Closed on purpose: a new question, a new marker set, or a reordered
# priority is a new/edited entry in _QA_BLOCK_SPECS below, never a new
# named variable threaded through _build_qa_blocks. Three "kind"s cover
# everything a block can be:
#   "marker"   -- claims matching items out of one or more pools, in the
#                 priority order the spec list is written in (a pool is
#                 shared mutable state across specs, so an earlier spec's
#                 claim is unavailable to a later one).
#   "catchall" -- whatever's left in the pools once every "marker" spec
#                 has run. Must be the spec that establishes a question's
#                 generic "what happened" framing; there can only be one,
#                 and marker specs always resolve before it regardless of
#                 list position (see the two-pass loop in _build_qa_blocks).
#   "fixed"    -- a pre-selected list that isn't pool/marker-based at all
#                 (timeline items, conflicts+unknowns) -- just slotted into
#                 the Q&A rhythm as-is.
_CAUSE_MARKERS = ("vì", "do ", "nguyên nhân", "lý do", "nhằm", "mục đích", "để ")
_RESPONSIBILITY_MARKERS = (
    "chịu trách nhiệm", "bị truy tố", "bị khởi tố", "bị xử lý", "bị tuyên",
    "bị đề nghị", "bị bắt", "bị tạm giam", "nạn nhân", "bị ảnh hưởng",
    "bị thiệt hại", "bị kỷ luật",
)
# Deliberately narrow: only a fact that already states a pending/future
# step (vimo-ai never invents one) qualifies -- "a well-founded scenario"
# per the user's own framing still can't mean a forecast beyond the
# selected facts, or it breaks DEFAULT_CONSTRAINTS' "Không thêm thông tin
# ngoài selected facts".
_NEXT_STEP_MARKERS = (
    "dự kiến", "sẽ tiếp tục", "tiếp tục điều tra", "đang chờ",
    "chưa có kết luận", "kháng cáo", "phúc thẩm", "sắp tới", "tới đây",
    "tiếp tục làm rõ",
)

# q_unresolved gets its unknowns straight from FactSheet.unknowns -- but a
# structurally valid unknown (passes quality.is_meaningful_unknown: long
# enough, not boilerplate, no extraction artifact) can still be a vague
# forecast with nothing underneath it ("Liệu điều này có dẫn đến một thay
# đổi lớn trong tương lai?"), which only opens a question and then drops
# it -- no fact in the selected pool ever closes that loop. A vague
# forecast marker alone isn't disqualifying, though: "liệu bản án năm 2023
# có từng bị lật lại hay không" names a real year and verdict, so it's
# still grounded in something the viewer already heard. Only drop a match
# that names nothing concrete at all.
_VAGUE_FORECAST_MARKERS = (
    "liệu", "sẽ ra sao", "thay đổi lớn", "ảnh hưởng ra sao",
    "tác động lâu dài", "trong tương lai", "điều gì sẽ xảy ra",
)


def _has_concrete_anchor(text):
    """A number/date (any digit) or a capitalized multi-word run (looks
    like a named person/place/case, e.g. "Yên Bái", "bản án năm 2023") --
    either means the question is tied to something real, not pure
    speculation."""
    text = text or ""
    if re.search(r"\d", text):
        return True
    words = text.split()
    return any(
        words[i][:1].isupper() and words[i + 1][:1].isupper()
        for i in range(len(words) - 1)
    )


def _is_low_value_speculation(text):
    return _match_any(text, _VAGUE_FORECAST_MARKERS) and not _has_concrete_anchor(text)

# Display order IS priority order for "marker" specs: a pool item is
# claimed by the first spec (top to bottom) whose markers match it, so
# e.g. a key_details sentence mentioning both "bị truy tố" and "kháng cáo"
# lands in q_responsibility, not q_next, because that spec appears first.
_QA_BLOCK_SPECS = [
    {
        "question_id": "q_what_happened",
        "question": "Chuyện gì đã xảy ra?",
        "kind": "catchall",
        "pools": ("key_details", "explanation"),
        # main_event is always narrated right after the hook already, so
        # it isn't repeated in this bucket's items -- but it genuinely
        # answers "what happened", so its fact_id is still credited here.
        "credit_pool": "main_event",
    },
    {
        "question_id": "q_why",
        "question": "Vì sao sự việc xảy ra?",
        "kind": "marker",
        "markers": _CAUSE_MARKERS,
        "pools": ("explanation",),
    },
    {
        "question_id": "q_timeline",
        "question": "Những diễn biến nào dẫn đến sự việc?",
        "kind": "fixed",
        "pool": "timeline",
    },
    {
        "question_id": "q_responsibility",
        "question": "Ai chịu trách nhiệm hoặc bị ảnh hưởng?",
        "kind": "marker",
        "markers": _RESPONSIBILITY_MARKERS,
        "pools": ("key_details", "explanation"),
    },
    {
        "question_id": "q_next",
        "question": "Điều gì sẽ xảy ra tiếp theo?",
        "kind": "marker",
        "markers": _NEXT_STEP_MARKERS,
        "pools": ("key_details", "explanation"),
    },
    {
        "question_id": "q_unresolved",
        "question": "Điều gì vẫn chưa rõ?",
        "kind": "fixed",
        "pool": "conflict_and_unknown",
        # A pile of open questions is the opposite of depth -- it must
        # never help a thin cluster clear content_sufficiency's
        # min_answerable_questions bar (see _evaluate_content_sufficiency).
        "counts_toward_sufficiency": False,
    },
]


# vimo-ai's narrative_template.sections[].role enum (see
# docs/vimo-ai-integration-notes.md) is TV-narrative shaped (hook /
# background / main_event / reaction / impact / analysis / outlook /
# closing), not question-shaped -- this is the one place that translates
# _QA_BLOCK_SPECS' viewer-question framing into it. q_why and q_unresolved
# both land on "analysis" (cause, and open questions, are both
# interpretive rather than new reporting); q_responsibility lands on
# "impact" (who bears the consequences); q_timeline lands on "background"
# (chronology/context leading up to the event, not the event itself).
_QA_QUESTION_ROLE = {
    "q_what_happened": "main_event",
    "q_why": "analysis",
    "q_timeline": "background",
    "q_responsibility": "impact",
    "q_next": "outlook",
    "q_unresolved": "analysis",
}

# Which empty qa_blocks buckets vimo-ai may write itself. Used here only to
# route a bucket into enrichment_plan.vimo_can_supplement vs
# needs_evidence_retrieval and to budget its duration; vimo-ai derives the
# same eligibility from role+category on its side, so nothing is sent.
EXPLAINER_ELIGIBLE_ROLES = {"background", "analysis"}
# Health/legal pieces must never get vimo-ai-invented "explainer" content,
# see docs/vimo-ai-integration-notes.md's content-policy table.
EXPLAINER_RESTRICTED_CATEGORIES = {"suc-khoe", "phap-luat"}

# An explainer section (see plan["explainer_section_ids"]) has vimo-ai write real
# narration from general knowledge for a bucket that had zero supporting
# facts locally -- there is no raw fact text to count toward
# recommended_seconds for it (unlike every other section). Without
# budgeting *something* here, target_duration_seconds undershoots what
# vimo-ai actually generates once it fills the gap, and vimo-ai's own
# validateScript() duration-match check rejects the result (observed via a
# real Gemini-backed generation). Starting value -- recalibrate once real
# explainer-tagged scripts are observed; same "starting value" convention
# qna-news.yaml's own thresholds use.
EXPLAINER_ASSUMED_WORD_COUNT = 60


def _evaluate_sufficiency_scoring(qa_blocks, category_id):
    """Non-LLM depth/gap report over the same qa_blocks _build_qa_blocks
    already computed -- pure counting, no LLM call, same spirit as
    _evaluate_content_sufficiency. Unlike content_sufficiency (opt-in per
    template via content_sufficiency.required, and only gna-news sets it
    today), this is computed for every qa_blocks template unconditionally:
    informational metadata for a future review UI, and the input
    _build_narrative_template uses to decide which missing bucket vimo-ai
    may supplement itself (see EXPLAINER_ELIGIBLE_ROLES/
    EXPLAINER_RESTRICTED_CATEGORIES above)."""
    if not qa_blocks:
        return None
    blocks_by_id = {block["question_id"]: block for block in qa_blocks}
    story_driving_fact_count = len(
        blocks_by_id.get("q_what_happened", {}).get("answer_fact_ids", [])
    )
    supporting_fact_count = sum(
        len(block["answer_fact_ids"])
        for question_id, block in blocks_by_id.items()
        if question_id != "q_what_happened"
    )
    missing_information = [
        block["question_id"] for block in qa_blocks if block["status"] == "unanswerable"
    ]
    answerable_count = len(qa_blocks) - len(missing_information)
    narrative_coherence_score = round(answerable_count / len(qa_blocks), 2)
    vimo_can_supplement = [
        question_id
        for question_id in missing_information
        if _QA_QUESTION_ROLE.get(question_id) in EXPLAINER_ELIGIBLE_ROLES
        and category_id not in EXPLAINER_RESTRICTED_CATEGORIES
    ]
    needs_evidence_retrieval = [
        question_id for question_id in missing_information if question_id not in vimo_can_supplement
    ]
    if not missing_information:
        recommended_action = "publish_as_is"
    elif story_driving_fact_count == 0:
        # Can't even establish what happened -- no amount of explainer
        # elaboration on the *other* buckets fixes that; build() already
        # forces status=INSUFFICIENT whenever main_event is empty, this
        # just names the same judgment for the review UI.
        recommended_action = "insufficient_story_driving_facts"
    elif needs_evidence_retrieval:
        # At least one gap vimo-ai legally/safely can't fill (wrong role,
        # or a restricted category) -- publishing anyway would ship a video
        # with a real unanswered core question, so this never silently
        # resolves to force_full_coverage_via_template even if some *other*
        # bucket is suppliable.
        recommended_action = "needs_evidence_retrieval"
    else:
        # Every missing bucket is explainer-eligible -- ask vimo-ai to
        # supplement all of them via narrative_template rather than
        # leaving the story visibly thin.
        recommended_action = "force_full_coverage_via_template"
    return {
        "story_driving_fact_count": story_driving_fact_count,
        "supporting_fact_count": supporting_fact_count,
        "narrative_coherence_score": narrative_coherence_score,
        "missing_information": missing_information,
        "enrichment_plan": {
            "vimo_can_supplement": vimo_can_supplement,
            "needs_evidence_retrieval": needs_evidence_retrieval,
        },
        "recommended_action": recommended_action,
    }


def _build_narrative_template(
    template_id, hook_items, main_event_items, qa_blocks, closing_items, explainer_question_ids=()
):
    """vimo-ai's optional StoryPlan.narrative_template (see
    docs/vimo-ai-integration-notes.md) -- reorganizes the same flat
    facts[] _selected_items already produces into TV-narrative sections,
    purely a presentation hint for vimo-ai's SCRIPT_GENERATION; it changes
    no selection or content decision made elsewhere in this module. Every
    section cites fact_ids already present in StoryPlan.facts[] (per
    story_plan.py's _selected_items flattening of `sections`), never a
    new one -- vimo-ai's own 400 validator and clients/dto/vimo.py's
    StoryPlan.validate_fact_sources both enforce this, but failing fast
    here with real data avoids ever sending a malformed request.
    `explainer_question_ids` -- from
    _evaluate_sufficiency_scoring(...)["enrichment_plan"]["vimo_can_supplement"]
    -- only decides which empty buckets still get a section (vimo-ai may
    write those itself); the template carries structure only, no flag. The
    ids of those sections are reported separately as plan["explainer_section_ids"].
    Returns None when there's nothing to structure (no qa_blocks)."""
    if not qa_blocks:
        return None
    sections = []
    if hook_items and main_event_items and main_event_items[0].get("fact_id"):
        sections.append(
            {
                "section_id": "hook",
                "role": "hook",
                "fact_ids": [main_event_items[0]["fact_id"]],
            }
        )
    for block in qa_blocks:
        if not block["answer_fact_ids"] and block["question_id"] not in explainer_question_ids:
            continue  # nothing to say and vimo-ai may not supplement it: no filler section
        sections.append(
            {
                "section_id": block["question_id"],
                "role": _QA_QUESTION_ROLE.get(block["question_id"], "analysis"),
                "fact_ids": [block["prompt_fact_id"], *block["answer_fact_ids"]],
            }
        )
    if closing_items and closing_items[0].get("fact_id"):
        sections.append(
            {
                "section_id": "closing",
                "role": "closing",
                "fact_ids": [closing_items[0]["fact_id"]],
            }
        )
    return {"template_id": f"{template_id}-qa", "sections": sections}


def _drop_unexplained_gaps(qa_sections, qa_blocks, explainer_question_ids):
    """Remove the "chưa có lời giải đáp" prompt of a question nothing
    answered, unless vimo-ai will write a real explainer for it. Read aloud
    it is a filler scene that tells the viewer nothing. The block itself
    stays in qa_blocks (status="unanswerable") for the sufficiency score."""
    dropped = {
        block["prompt_fact_id"]
        for block in qa_blocks
        if not block["answer_fact_ids"] and block["question_id"] not in explainer_question_ids
    }
    return [
        section
        for section in qa_sections
        if not (section["section"] == "qa_question" and section["items"][0]["fact_id"] in dropped)
    ]


def _match_any(text, markers):
    lowered = (text or "").casefold()
    return any(marker in lowered for marker in markers)


def _qa_claim(pool, seen_fact_ids, markers):
    """Split `pool` into (matching, not-matching), skipping anything a
    higher-priority question already claimed (tracked via seen_fact_ids)."""
    taken, rest = [], []
    for item in pool:
        fact_id = item.get("fact_id")
        if fact_id and fact_id in seen_fact_ids:
            continue
        if _match_any(item["sentence_raw"], markers):
            taken.append(item)
            if fact_id:
                seen_fact_ids.add(fact_id)
        else:
            rest.append(item)
    return taken, rest


def _build_qa_blocks(main_event_items, key_details_items, explanation_items,
                      timeline_items, conflict_items, unknown_items,
                      dedupe_similar=False):
    """Classify already-selected facts into the canonical viewer questions
    declared in _QA_BLOCK_SPECS, instead of generically spacing `unknowns`
    between key_details chunks. Returns (qa_blocks, sections, dropped):

    qa_blocks -- clean {question_id, question, answer_fact_ids,
    answer_word_count, status, counts_toward_sufficiency} records (no
    narration text), kept on the plan for transparency/future review UI
    and consumed by _evaluate_content_sufficiency, mirroring the shape
    proposed for StoryPlan.qa_blocks.

    sections -- the same {"section", "instruction", "items"} shape
    build() already assembles everything else from; story_plan.py's
    _selected_items flattens this in list order regardless of a role
    repeating, so this is the only lever needed to make vimo-ai's flat
    facts[] alternate "question -> facts that answer it -> question ->
    facts..." -- vimo-ai only narrates the order it's given, it never
    reshuffles.

    dropped -- unknowns excluded as vague, ungrounded speculation (see
    _is_low_value_speculation) -- {fact_id, reason} entries for build()'s
    `excluded` list, same transparency contract as max_items_exceeded.
    """
    seen = set()
    pools = {"key_details": list(key_details_items), "explanation": list(explanation_items)}
    kept_unknowns, dropped = [], []
    for item in unknown_items:
        if _is_low_value_speculation(item["sentence_raw"]):
            dropped.append({"fact_id": item.get("fact_id"), "reason": "low_value_speculation"})
        else:
            kept_unknowns.append(item)
    fixed_pools = {
        "timeline": list(timeline_items),
        "conflict_and_unknown": list(conflict_items) + kept_unknowns,
    }
    credit_pools = {"main_event": main_event_items}

    # Pass 1: resolve every "marker" spec, in priority order, against the
    # shared mutable `pools` -- each claim shrinks the pool(s) it drew
    # from, so a later spec (or the "catchall" spec in pass 2) only ever
    # sees what nothing higher-priority already took.
    claimed_by_question = {}
    for spec in _QA_BLOCK_SPECS:
        if spec["kind"] != "marker":
            continue
        claimed = []
        for pool_name in spec["pools"]:
            taken, rest = _qa_claim(pools[pool_name], seen, spec["markers"])
            claimed.extend(taken)
            pools[pool_name] = rest
        claimed_by_question[spec["question_id"]] = claimed

    # Pass 2: build qa_blocks/sections in display order. The "catchall"
    # spec reads `pools` only now, after every "marker" spec above has
    # already taken its share -- so it's whatever's left, not whatever
    # came first in the spec list.
    qa_blocks, sections = [], []
    for spec in _QA_BLOCK_SPECS:
        question_id, question, kind = spec["question_id"], spec["question"], spec["kind"]
        if kind == "catchall":
            items = [item for name in spec["pools"] for item in pools[name]]
            credit_items = credit_pools[spec["credit_pool"]]
        elif kind == "marker":
            items = claimed_by_question[question_id]
            credit_items = []
        else:  # "fixed"
            items = fixed_pools[spec["pool"]]
            credit_items = []

        if dedupe_similar and kind in ("catchall", "marker"):
            items = _dedupe_similar_text(items)

        fact_ids = [it.get("fact_id") for it in (credit_items + items) if it.get("fact_id")]
        status = "answerable" if items else "unanswerable"
        # Every qa_question synthetic prompt/gap item below carries a real,
        # unique fact_id (story_plan.py's _selected_items doesn't special-
        # case "qa_question" sections the way it does "hook"), so it always
        # lands in StoryPlan.facts[] too -- tracked here so build()'s
        # narrative_template can cite it alongside answer_fact_ids without
        # duplicating this prompt/gap naming rule.
        prompt_fact_id = f"{question_id}_{'prompt' if items else 'gap'}"
        qa_blocks.append(
            {
                "question_id": question_id,
                "question": question,
                "answer_fact_ids": fact_ids,
                "answer_word_count": sum(len(it["sentence_raw"].split()) for it in items),
                "status": status,
                "counts_toward_sufficiency": spec.get("counts_toward_sufficiency", True),
                "prompt_fact_id": prompt_fact_id,
            }
        )
        prompt_text = (
            question
            if items
            else f"{question} Đến nay, đây vẫn là điều chưa có lời giải đáp cụ thể dựa trên các thông tin đã xác minh."
        )
        sections.append(
            {
                "section": "qa_question",
                "instruction": "",
                "items": [
                    {
                        "fact_id": prompt_fact_id,
                        "sentence_raw": prompt_text,
                        "certainty": "uncertain",
                        "source_ids": [],
                        "citations": [],
                    }
                ],
            }
        )
        if items:
            sections.append({"section": question_id, "instruction": "", "items": items})

    return qa_blocks, sections, dropped


def _normalize_tokens(text):
    normalized = "".join(
        char
        for char in unicodedata.normalize("NFD", (text or "").casefold())
        if unicodedata.category(char) != "Mn"
    ).replace("đ", "d")
    return set(re.findall(r"[a-z0-9]+", normalized))


def _is_restatement(text, tokens, seen, threshold):
    """`text` repeats one of `seen` ((tokens, text) pairs), and is not the same
    sentence about another province."""
    return any(
        len(tokens & previous) / max(1, len(tokens | previous)) >= threshold
        and not places_conflict(text, previous_text)
        for previous, previous_text in seen
    )


def _distinct_timeline(events):
    """Collapse date variants that describe the same underlying claim."""
    kept, token_sets = [], []
    for event in events:
        text = event.get("description", "")
        tokens = _normalize_tokens(text)
        if _is_restatement(text, tokens, token_sets, 0.65):
            continue
        kept.append(event)
        token_sets.append((tokens, text))
    return kept


def _dedupe_similar_text(items, overlap_threshold=0.65):
    """Same token-Jaccard technique as _distinct_timeline, generalized to
    any sentence_raw item list. Collapses a rephrased restatement of a
    fact already covered in this same qa_block -- content_sufficiency's
    reject_redundant_expansion -- so padding via rewording doesn't count
    as answer depth or get narrated twice."""
    kept, token_sets = [], []
    for item in items:
        text = item.get("sentence_raw", "")
        tokens = _normalize_tokens(text)
        if _is_restatement(text, tokens, token_sets, overlap_threshold):
            continue
        kept.append(item)
        token_sets.append((tokens, text))
    return kept


def _dedupe_across_sections(*item_lists, overlap_threshold=0.65):
    """"Mỗi fact chỉ có một vị trí trình bày chính" -- key_details,
    explanation and timeline are selected independently (three separate
    passes over the fact pool in script_context_builder.py), so the same
    underlying event can legitimately end up chosen by more than one of
    them and get narrated two or three times even though each section's
    own selection was individually valid. A fact placed in an earlier
    list (by priority order: main_event > key_details > explanation >
    timeline -- the order build() calls this with) keeps that slot; each
    later list only keeps items that aren't a near-duplicate restatement
    of something an earlier list already placed -- same Jaccard
    token-overlap technique as _dedupe_similar_text/_distinct_timeline,
    just applied across the section boundary those two don't cross.
    Returns (*kept_lists, dropped) -- dropped is {fact_id, reason} for
    build()'s `excluded` list, same transparency contract as
    max_items_exceeded."""
    seen_token_sets = []
    kept_lists, dropped = [], []
    for items in item_lists:
        kept = []
        for item in items:
            text = item.get("sentence_raw", "")
            tokens = _normalize_tokens(text)
            if _is_restatement(text, tokens, seen_token_sets, overlap_threshold):
                dropped.append(
                    {"fact_id": item.get("fact_id"), "reason": "cross_section_duplicate"}
                )
                continue
            kept.append(item)
            seen_token_sets.append((tokens, text))
        kept_lists.append(kept)
    return (*kept_lists, dropped)


def _evaluate_content_sufficiency(qa_blocks, config, fact_sheet):
    """A template's `content_sufficiency` block (e.g. qna-news.yaml) --
    recommended_seconds alone is a raw word-count estimate (see
    _narration_word_count's own caveat docstring), so a thin fact pool
    rephrased across many short sentences can clear a duration floor on
    paper without the video actually having enough distinct, substantive
    content for a real Q&A structure. This checks depth directly against
    qa_blocks instead of narration length: a question only counts toward
    min_answerable_questions if it has real answer items AND enough
    narration behind it (min_words_per_answerable_question) -- an
    answerable-but-one-line question doesn't count as real depth, and
    q_unresolved never counts at all (see counts_toward_sufficiency on its
    spec) since a pile of open questions is the opposite of depth.

    require_distinct_information isn't a separate check here -- it's
    already structurally guaranteed: _qa_claim's `seen` set means no
    fact_id is ever claimed by two different questions, so cross-question
    duplication can't happen by construction, config or not.

    require_multiple_related_events: a merged cluster group (see
    pipeline/grouping/group_materializer.py::GroupMaterializer
    ._build_fact_sheet) stamps `source_cluster_ids` with every member
    cluster it was folded from. A single standalone cluster's fact sheet
    never has this key, so len(...) is 0 for it -- correctly failing this
    check instead of letting one thin cluster's facts, rephrased into
    enough qa_blocks depth, pass as if it were a real multi-event
    long-form story. qna-news is explicitly "cần cluster group" (its own
    template name says so); this is what actually enforces that.
    """
    min_words = config.get("min_words_per_answerable_question", 0)
    min_questions = config.get("min_answerable_questions", 0)
    deep_question_ids = [
        block["question_id"]
        for block in qa_blocks
        if block["status"] == "answerable"
        and block.get("counts_toward_sufficiency", True)
        and block.get("answer_word_count", 0) >= min_words
    ]
    related_event_count = len(fact_sheet.get("source_cluster_ids") or [])
    require_multiple_events = bool(config.get("require_multiple_related_events"))
    sufficient = len(deep_question_ids) >= min_questions
    if require_multiple_events and related_event_count < 2:
        sufficient = False
    return {
        "sufficient": sufficient,
        "deep_answerable_questions": deep_question_ids,
        "min_answerable_questions": min_questions,
        "min_words_per_answerable_question": min_words,
        "related_event_count": related_event_count,
        "require_multiple_related_events": require_multiple_events,
    }


class ScriptPlanner:
    def __init__(self, loader=None, repository=None, vimo_client=None):
        self.loader = loader or ScriptTemplateLoader()
        self.repository = repository
        self.vimo_client = vimo_client
        self.context_builder = ScriptContextBuilder()

    def _effective_words_per_second(self):
        """vimo-ai's actual current TTS speed, converted to words/second
        (and corrected by VIMO_SPEAKING_RATE_CORRECTION -- see its own
        comment for why vimo-ai's documented formula alone isn't trusted),
        or None to fall back to ScriptDurationValidator's fixed estimate.
        vimo_client caches the underlying settings fetch for about a day
        (see VimoClient.TTS_SETTINGS_CACHE_SECONDS), so this doesn't add a
        network call to every plan build. Never raises -- an unreachable or
        misconfigured vimo-ai must not block script planning, just fall back
        to the same fixed estimate used before this existed."""
        if not self.vimo_client:
            return None
        try:
            speaking_rate = self.vimo_client.get_tts_settings().get("speaking_rate")
        except Exception:
            log.warning(
                "_effective_words_per_second: vimo-ai tts-settings fetch failed",
                exc_info=True,
            )
            return None
        if not speaking_rate:
            return None
        return (VIMO_BASE_WORDS_PER_MINUTE * speaking_rate * VIMO_SPEAKING_RATE_CORRECTION) / 60

    def build(self, fact_sheet: dict, template_id: str = "short-news") -> dict:
        category_id = (fact_sheet.get("event") or {}).get("category_id")
        if template_id == AUTO_TEMPLATE_ID:
            facts = self.context_builder.build(fact_sheet)
            template_id = TemplateChooser().choose(category_id, len(facts["confirmed"]) + len(facts["single"]))
        template = self.loader.load(template_id, category_id)
        sections_config = template["sections"]
        duration_cfg = template.get("duration") or {}
        # A template without a duration block sets no length: every fact goes on and vimo-ai decides.
        open_length = "duration" not in template
        validator = ScriptDurationValidator(
            target_seconds=duration_cfg.get("preferred_seconds"),
            min_seconds=duration_cfg.get("min_seconds"),
            max_seconds=duration_cfg.get("max_seconds"),
            words_per_second=self._effective_words_per_second(),
        )
        # Case-style templates (legal-long, policy-long) set unbounded_facts:
        # every on-topic fact reaches the script. No per-section cap and no
        # "must share a token with the single main_event" gate -- that gate
        # compares against ONE sentence and wrongly drops case facts such as
        # the number of violent scenes or the penalty range.
        unbounded = bool(template.get("unbounded_facts"))

        def _section_limit(role, default):
            if unbounded and role not in ("hook", "main_event", "closing"):
                return None
            return sections_config.get(role, {}).get("max_items", default)

        ctx = self.context_builder.build(
            fact_sheet,
            words_per_second=validator.WORDS_PER_SECOND,
            require_main_event_overlap=not unbounded,
            keep_all_facts=open_length,
        )
        max_seconds = duration_cfg.get("max_seconds")
        if not unbounded and max_seconds and max_seconds <= content_rules()["short_max_seconds"]:
            pool = [f for f in ctx["confirmed"] + ctx["single"] if f is not ctx["main_event"]]
            ctx["key_details"] = must_tell_first(ctx["key_details"], pool, self.context_builder._normalize)
            ctx["explanation"] = [f for f in ctx["explanation"] if f not in ctx["key_details"]]
        # Candidates the content-value gate rejected before they could ever
        # reach a section (see ScriptContextBuilder._has_content_value) --
        # merged in here so `excluded` stays the one place to look up why
        # any given fact_id didn't make it into the plan.
        excluded = [
            {**entry, "section": "candidate"} for entry in ctx["low_value_excluded"]
        ]

        def _capped(role, facts, certainty_fn):
            max_items = _section_limit(role, 99)
            kept, overflow = (
                (facts, []) if max_items is None else (facts[:max_items], facts[max_items:])
            )
            for fact in overflow:
                excluded.append(
                    {
                        "fact_id": fact.get("fact_id"),
                        "section": role,
                        "reason": "max_items_exceeded",
                    }
                )
            return [_item_from_fact(fact, certainty_fn(fact)) for fact in kept]

        main_event_items = _capped(
            "main_event",
            [ctx["main_event"]] if ctx["main_event"] else [],
            _fact_certainty,
        )
        # _fact_certainty, not a hardcoded "corroborated" -- key_details can
        # now hold promoted single-source facts too (see
        # script_context_builder.py's fallback when confirmed_facts is
        # empty), and those must not be mislabeled as corroborated.
        key_details_max = _section_limit("key_details", 99)
        key_details_facts = ctx["key_details"][:key_details_max]
        key_details_items = _capped("key_details", ctx["key_details"], _fact_certainty)
        # Same attribution.speaker stamping as explanation_items below --
        # a single-source key_details fact can land on certainty
        # "attributed" too (_fact_certainty defers to _explanation_certainty
        # for any single_source fact), and leaving it unstamped here let a
        # quoted/attributed claim narrate as Tin360's own statement instead
        # of "Theo <speaker>, ...".
        for item, fact in zip(key_details_items, key_details_facts):
            if item["certainty"] == "attributed":
                item["attribution"] = {"speaker": fact.get("subject") or ""}

        explanation_max = _section_limit("explanation", 99)
        explanation_facts = ctx["explanation"][:explanation_max]
        explanation_items = _capped(
            "explanation", ctx["explanation"], _explanation_certainty
        )
        for item, fact in zip(explanation_items, explanation_facts):
            if item["certainty"] == "attributed":
                item["attribution"] = {"speaker": fact.get("subject") or ""}

        # hook mirrors main_event's top fact -- a framing instruction over
        # the same lead fact, not a separate selection.
        hook_items = [dict(main_event_items[0])] if main_event_items else []

        qualifying_timeline = _distinct_timeline(
            [event for event in ctx["timeline"] if event.get("description")]
        )
        timeline_items = []
        if len(qualifying_timeline) >= 2:
            max_items = _section_limit("timeline", 3)
            for event in qualifying_timeline[:max_items]:
                description = event["description"]
                date = event.get("date", "")
                # Content leads, date follows -- a video shouldn't open on a
                # timestamp; the date is context for an already-stated event,
                # not the hook itself.
                sentence_raw = f"{description} (ngày {date})" if date else description
                timeline_items.append(
                    {
                        "fact_id": None,
                        "sentence_raw": sentence_raw,
                        "certainty": (
                            "corroborated"
                            if event.get("independent_source_count", 0) >= 2
                            else "single_source"
                        ),
                        "source_ids": event.get("source_item_ids", []),
                        "citations": [],
                    }
                )

        if template.get("qa_blocks"):
            # Scoped to qa_blocks templates only (currently just
            # qna-news.yaml) -- short/long/extended-news keep their
            # existing selection untouched; this is specifically about
            # controlling the narrative arc across a 12-30 minute video,
            # not a general content-selection change.
            _, key_details_items, explanation_items, timeline_items, cross_section_dropped = (
                _dedupe_across_sections(
                    main_event_items, key_details_items, explanation_items, timeline_items
                )
            )
            excluded.extend({**d, "section": "cross_section"} for d in cross_section_dropped)

        conflict_facts = [
            {
                "fact_id": f"conflict_{index}",
                "sentence": _conflict_sentence(conflict, ctx["source_names"]),
                "citation_source_item_ids": [
                    sid
                    for value in conflict.get("values", [])
                    for sid in value.get("source_item_ids", [])
                ],
            }
            for index, conflict in enumerate(ctx["conflicts"], 1)
        ]
        conflict_items = _capped(
            "conflicting_information", conflict_facts, lambda f: "disputed"
        )

        unknown_facts = [
            {
                "fact_id": f"unknown_{index}",
                "sentence": unknown.get("question", ""),
                "citation_source_item_ids": (
                    [unknown["source_item_id"]] if unknown.get("source_item_id") else []
                ),
            }
            for index, unknown in enumerate(ctx["unknowns"], 1)
        ]
        unknown_items = _capped("unknown", unknown_facts, lambda f: "uncertain")

        # Closing is mandatory whenever there's real uncertainty to close on --
        # never a placeholder/empty section. Captured as a copy so it doesn't
        # alias conflict_items[0]/unknown_items[0] (both still get appended
        # to `sections` as their own section too). Prefers a conflict
        # (higher-priority uncertainty) over an unknown.
        # NOTE: deliberately NOT ctx["has_uncertainty"] -- that flag is
        # computed from the *raw* fact_sheet.conflicting_facts/unknowns
        # (script_context_builder.py), before _valid_conflict()/
        # is_meaningful_unknown() filtering. A fact sheet can have raw
        # unknowns/conflicts that all get filtered out, leaving
        # conflict_items/unknown_items empty -- status must agree with what
        # actually survived filtering, or it claims uncertainty a nonexistent
        # closing item can't back up.
        has_reviewable_uncertainty = bool(conflict_items or unknown_items)
        closing_source = (
            conflict_items[0]
            if conflict_items
            else (unknown_items[0] if unknown_items else None)
        )
        closing_items = [dict(closing_source)] if closing_source else []

        # Opt-in per template (e.g. qna-news.yaml's qa_blocks: true) --
        # replaces key_details/explanation/timeline/conflicting_information/
        # unknown with a canonical-question structure (see _build_qa_blocks).
        # Every other template (short/long/extended-news) doesn't set this
        # key, so qa_sections stays None and the output below is
        # byte-for-byte what build() produced before this existed.
        qa_blocks = None
        qa_sections = None
        content_sufficiency = None
        sufficiency_scoring = None
        if template.get("qa_blocks"):
            sufficiency_cfg = template.get("content_sufficiency") or {}
            qa_blocks, qa_sections, qa_dropped = _build_qa_blocks(
                main_event_items, key_details_items, explanation_items,
                timeline_items, conflict_items, unknown_items,
                dedupe_similar=bool(sufficiency_cfg.get("reject_redundant_expansion")),
            )
            excluded.extend({**d, "section": "unknown"} for d in qa_dropped)
            if sufficiency_cfg.get("required"):
                content_sufficiency = _evaluate_content_sufficiency(
                    qa_blocks, sufficiency_cfg, fact_sheet
                )
            # Unconditional (unlike content_sufficiency above, which only
            # runs when a template opts into the required gate) -- every
            # qa_blocks template gets this depth/gap report, since it's
            # also what decides which bucket narrative_template may mark
            # explainer_section_ids below.
            sufficiency_scoring = _evaluate_sufficiency_scoring(qa_blocks, category_id)

        explainer_question_ids = (
            sufficiency_scoring["enrichment_plan"]["vimo_can_supplement"]
            if sufficiency_scoring
            else ()
        )
        narrative_template = _build_narrative_template(
            template_id, hook_items, main_event_items, qa_blocks, closing_items,
            explainer_question_ids=explainer_question_ids,
        )
        if qa_sections is not None:
            qa_sections = _drop_unexplained_gaps(qa_sections, qa_blocks, explainer_question_ids)

        sections = []

        def _add_section(role, items):
            if items:
                sections.append(
                    {
                        "section": role,
                        "instruction": sections_config.get(role, {}).get("instruction", ""),
                        "items": items,
                    }
                )

        _add_section("hook", hook_items)
        _add_section("main_event", main_event_items)
        if qa_sections is not None:
            sections.extend(qa_sections)
        else:
            _add_section("key_details", key_details_items)
            _add_section("explanation", explanation_items)
            _add_section("timeline", timeline_items)
            _add_section("conflicting_information", conflict_items)
            _add_section("unknown", unknown_items)

        if closing_items:
            sections.append(
                {
                    "section": "closing",
                    "instruction": sections_config.get("closing", {}).get(
                        "instruction", ""
                    ),
                    "items": closing_items,
                }
            )

        total_words = _narration_word_count(sections)
        # Internal only: which template sections vimo-ai will write itself.
        # Never on the wire -- vimo-ai derives eligibility from role+category.
        explainer_section_ids = [
            section["section_id"]
            for section in (narrative_template or {}).get("sections", [])
            if section["section_id"] in explainer_question_ids
        ]
        if narrative_template:
            # An explainer section has vimo-ai write real narration from
            # general knowledge for a bucket with zero local facts -- see
            # EXPLAINER_ASSUMED_WORD_COUNT's own comment for why this must
            # be budgeted here, not left at 0.
            total_words += len(explainer_section_ids) * EXPLAINER_ASSUMED_WORD_COUNT
        # Per-template override (duration.compression_factor in the YAML) --
        # falls back to the global Config default when a template doesn't
        # set one, same opt-in discipline as duration.preferred_seconds/
        # min_seconds/max_seconds above. Needed because
        # Config.SCRIPT_DURATION_COMPRESSION_FACTOR is tuned for short/
        # long-news's typical content volume; extended-news's qa_blocks
        # path routinely selects far more raw fact text per video (see
        # extended-news.yaml's own comment), where the mismatch between raw
        # fact word count and vimo-ai's actual condensed narration word
        # count (~35-40% per docs/vimo-ai-integration-notes.md) is large
        # enough that the SAME single global factor can't fit both scales at
        # once (confirmed 2026-10-20: doubling the global factor to fit a
        # dense extended-news cluster broke 13 already-correct short/
        # long-news auto_publish_worker tests).
        compression_factor = duration_cfg.get(
            "compression_factor", Config.SCRIPT_DURATION_COMPRESSION_FACTOR
        )
        recommended_seconds = (
            round(total_words / validator.WORDS_PER_SECOND / compression_factor)
            if total_words
            else 0
        )

        if not main_event_items:
            status = "INSUFFICIENT"
        elif content_sufficiency is not None and not content_sufficiency["sufficient"]:
            # Reject here, not by asking vimo-ai's writer to stretch thin
            # content to fit the duration floor -- recommended_seconds
            # alone (a raw word-count estimate) can clear min_seconds on
            # paper while the real per-question depth behind it is too
            # thin for a genuine Q&A video (see
            # _evaluate_content_sufficiency's own docstring).
            status = "INSUFFICIENT"
        elif has_reviewable_uncertainty:
            status = "NEEDS_REVIEW"
        else:
            status = "READY_FOR_WRITER"

        return {
            "script_plan_id": f"plan_{uuid.uuid4().hex[:12]}",
            "cluster_id": fact_sheet["cluster_id"],
            "fact_sheet_id": fact_sheet.get("_id"),
            "fact_sheet_revision": fact_sheet.get("revision"),
            "template_id": template_id,
            "category_id": category_id,
            "status": status,
            # recommended_seconds is now purely informational (e.g. the
            # auto-publish worker's AUTO_PUBLISH_MIN_SCRIPT_SECONDS floor
            # reads it to skip a too-thin cluster) -- selection is no
            # longer trimmed to fit preferred/max_seconds. Content
            # selection (max_items per section, relevance scoring) already
            # bounds what's included; a raw-word-count budget trim on top
            # of that was cutting substantive facts from clusters whose raw
            # fact sentences just happen to be long/verbose (e.g. dense
            # procedural-language articles) even though the downstream
            # writer rewrites each into a short sentence per the section's
            # own word-cap instruction -- the raw length was never a good
            # proxy for final narration length.
            "duration": {
                "mode": duration_cfg.get("mode", "content_adaptive"),
                "preferred_seconds": None if open_length else validator.target_seconds,
                "min_seconds": None if open_length else validator.min_seconds,
                "max_seconds": None if open_length else validator.max_seconds,
                **({"open": True} if open_length else {}),
                "recommended_seconds": recommended_seconds,
                # Opt-in (template duration.enforce): min/max become a
                # contract -- see the auto-publish worker's floor and
                # story_plan.py's target clamp.
                "enforce": bool(duration_cfg.get("enforce")),
            },
            # Optional {width, height, fps?} -- vimo-ai's default (vertical
            # shorts) applies when a template doesn't set this. See
            # story_plan.py::build_story_plan and clients/dto/vimo.py's
            # CreateVideoProjectRequest.resolution.
            "resolution": template.get("resolution"),
            # Proposed to vimo-ai (not yet confirmed -- see
            # docs/vimo-ai-integration-notes.md): lets their TTS pick a
            # voice/pace suited to this kind of piece. None when a
            # template doesn't set one; story_plan.py::build_story_plan +
            # EditorialProfile.article_type (clients/dto/vimo.py) then
            # drop it from the outbound request entirely via
            # exclude_none=True, same opt-in discipline as resolution.
            "article_type": template.get("article_type"),
            "sections": sections,
            # Only set for a qa_blocks template (see above) -- clean
            # {question_id, question, answer_fact_ids, answer_word_count,
            # status, counts_toward_sufficiency} records for
            # transparency/future review UI; story_plan.py never reads this,
            # it only flattens `sections`, so this is purely informational.
            "qa_blocks": qa_blocks if qa_blocks is not None else [],
            # Only set when a qa_blocks template also sets
            # content_sufficiency.required: true (see
            # _evaluate_content_sufficiency) -- None for every other
            # template/config, same opt-in discipline as qa_blocks itself.
            # video_publish_service.build_preview() rejects a submission
            # when this comes back {"sufficient": False, ...} instead of
            # asking vimo-ai's writer to pad a thin cluster out to the
            # duration floor.
            "content_sufficiency": content_sufficiency,
            # Only set for a qa_blocks template (see above) -- unlike
            # content_sufficiency, computed unconditionally for every
            # qa_blocks template (not gated by content_sufficiency.required)
            # -- see _evaluate_sufficiency_scoring. Purely informational
            # (future review UI) except for enrichment_plan.vimo_can_supplement,
            # which narrative_template above already consumed to decide which empty
            # buckets keep a section (explainer_section_ids).
            "sufficiency_scoring": sufficiency_scoring,
            # Only set for a qa_blocks template (see above) -- None for
            # every other template/config, same opt-in discipline as
            # qa_blocks/content_sufficiency. story_plan.py::build_story_plan
            # only adds StoryPlan.narrative_template to the outbound
            # request when this is present.
            "narrative_template": narrative_template,
            "explainer_section_ids": explainer_section_ids,
            "excluded": excluded,
            "constraints": list(DEFAULT_CONSTRAINTS),
        }

    def generate(
        self, fact_sheet: dict, template_id: str = "short-news", force: bool = False
    ) -> dict:
        if self.repository and not force:
            existing = self.repository.find_existing(
                fact_sheet["_id"], fact_sheet["revision"]
            )
            if existing:
                return existing
        plan = self.build(fact_sheet, template_id)
        if not self.repository:
            return plan
        now = datetime.now(timezone.utc)
        plan["created_at"], plan["updated_at"] = now, now
        existing = self.repository.find_existing(
            fact_sheet["_id"], fact_sheet["revision"]
        )
        if existing:
            plan["script_plan_id"] = existing["script_plan_id"]
            return self.repository.update(existing["script_plan_id"], plan)
        return self.repository.create(plan)
