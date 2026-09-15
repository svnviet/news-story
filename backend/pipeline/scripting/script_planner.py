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

from .duration_validator import ScriptDurationValidator
from .script_context_builder import ScriptContextBuilder
from .script_template import ScriptTemplateLoader

log = logging.getLogger("story_api.scripting")

# vimo-ai's own duration-estimate formula (see VimoClient.get_tts_settings),
# used to convert its speaking_rate into an effective words-per-second.
VIMO_BASE_WORDS_PER_MINUTE = 150

# Raw selected-word-count / words-per-second consistently overestimates the
# final rendered video: vimo-ai's own writer stage rewrites/tightens the
# verbatim facts we send it (see story_plan.py -- facts are sent verbatim,
# not pre-shortened), and its scene planner reliably targets whatever
# target_duration_seconds we ask for (verified: a 106s request produced
# scenes summing to exactly 106s of planned duration), so the shrink
# happens downstream of both of those, presumably in TTS/render pacing.
# Measured across 15 real rendered clusters (2026-09-16): actual/target
# ratio mean 0.566, std 0.114, range 0.39-0.79 -- noisy per-cluster, but
# every single sample came in under target, so a flat correction beats no
# correction. 0.6 rounds up slightly from the 0.566 mean so an
# under-compensated estimate is more likely to run a bit long than a bit
# short -- consistent with prioritizing content completeness (see
# _fit_duration_budget's removal above) over hitting an exact number.
# Revisit if a larger sample shows the ratio drifting, or if vimo-ai's
# writer/render behavior changes.
RENDER_COMPRESSION_FACTOR = 0.6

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


def _distinct_timeline(events):
    """Collapse date variants that describe the same underlying claim."""
    kept, token_sets = [], []
    for event in events:
        normalized = "".join(
            char
            for char in unicodedata.normalize(
                "NFD", event.get("description", "").casefold()
            )
            if unicodedata.category(char) != "Mn"
        ).replace("đ", "d")
        tokens = set(re.findall(r"[a-z0-9]+", normalized))
        if any(
            len(tokens & previous) / max(1, len(tokens | previous)) >= 0.65
            for previous in token_sets
        ):
            continue
        kept.append(event)
        token_sets.append(tokens)
    return kept


class ScriptPlanner:
    def __init__(self, loader=None, repository=None, vimo_client=None):
        self.loader = loader or ScriptTemplateLoader()
        self.repository = repository
        self.vimo_client = vimo_client
        self.context_builder = ScriptContextBuilder()

    def _effective_words_per_second(self):
        """vimo-ai's actual current TTS speed, converted to words/second, or
        None to fall back to ScriptDurationValidator's fixed estimate.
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
        return (VIMO_BASE_WORDS_PER_MINUTE * speaking_rate) / 60

    def build(self, fact_sheet: dict, template_id: str = "short-news") -> dict:
        category_id = (fact_sheet.get("event") or {}).get("category_id")
        template = self.loader.load(template_id, category_id)
        sections_config = template["sections"]
        duration_cfg = template.get("duration") or {}
        validator = ScriptDurationValidator(
            target_seconds=duration_cfg.get("preferred_seconds"),
            min_seconds=duration_cfg.get("min_seconds"),
            max_seconds=duration_cfg.get("max_seconds"),
            words_per_second=self._effective_words_per_second(),
        )
        ctx = self.context_builder.build(
            fact_sheet, words_per_second=validator.WORDS_PER_SECOND
        )
        # Candidates the content-value gate rejected before they could ever
        # reach a section (see ScriptContextBuilder._has_content_value) --
        # merged in here so `excluded` stays the one place to look up why
        # any given fact_id didn't make it into the plan.
        excluded = [
            {**entry, "section": "candidate"} for entry in ctx["low_value_excluded"]
        ]

        def _capped(role, facts, certainty_fn):
            max_items = sections_config.get(role, {}).get("max_items", 99)
            kept, overflow = facts[:max_items], facts[max_items:]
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
        key_details_items = _capped("key_details", ctx["key_details"], _fact_certainty)

        explanation_max = sections_config.get("explanation", {}).get("max_items", 99)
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
            max_items = sections_config.get("timeline", {}).get("max_items", 3)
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

        conflict_facts = [
            {
                "fact_id": f"conflict_{index}",
                "sentence": f"Thông tin về {conflict['field']} hiện chưa thống nhất giữa các nguồn.",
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

        sections = [
            {
                "section": role,
                "instruction": sections_config.get(role, {}).get("instruction", ""),
                "items": items,
            }
            for role, items in (
                ("hook", hook_items),
                ("main_event", main_event_items),
                ("key_details", key_details_items),
                ("explanation", explanation_items),
                ("timeline", timeline_items),
                ("conflicting_information", conflict_items),
                ("unknown", unknown_items),
            )
            if items
        ]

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
        recommended_seconds = (
            round(
                total_words / validator.WORDS_PER_SECOND * RENDER_COMPRESSION_FACTOR
            )
            if total_words
            else 0
        )

        if not main_event_items:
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
                "preferred_seconds": validator.target_seconds,
                "min_seconds": validator.min_seconds,
                "max_seconds": validator.max_seconds,
                "recommended_seconds": recommended_seconds,
            },
            # Optional {width, height, fps?} -- vimo-ai's default (vertical
            # shorts) applies when a template doesn't set this. See
            # story_plan.py::build_story_plan and clients/dto/vimo.py's
            # CreateVideoProjectRequest.resolution.
            "resolution": template.get("resolution"),
            "sections": sections,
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
