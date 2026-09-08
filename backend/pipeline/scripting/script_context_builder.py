from pipeline.facts.fact_quality_validator import FactQualityValidator

from .duration_validator import ScriptDurationValidator
from .fact_relevance_filter import FactRelevanceFilter
from .vietnamese_time_formatter import VietnameseTimeFormatter


# short-news.yaml's key_details.max_items -- how many single-source facts
# to promote when confirmed_facts is empty (see build()). Capped here so a
# cluster with dozens of single-source facts doesn't hand the duration-budget
# trimmer a huge key_details list it then has to chew through one by one.
KEY_DETAILS_FALLBACK_COUNT = 4

# main_event's own instruction caps it at "~20 từ" for the eventual writer,
# but _main_event_score() used to only compare length as a last-resort
# tiebreaker between otherwise-equal scores -- which in practice never
# fires, since score is a float. A verbatim source sentence loaded with
# titles/appositions (e.g. "Ngày 3/9, tại trụ sở..., Phó Bí thư Thường trực
# Đảng ủy, Phó tổng Thanh tra...") could run 50-100+ words and still win on
# title overlap alone, then get selected as main_event -- which
# ScriptPlanner._fit_duration_budget() can never trim away (main_event is
# deliberately absent from REMOVABLE_SECTIONS), so it eats most or all of
# the ~30s budget by itself and starves every other section. Penalize excess
# length directly in the score instead, so a shorter corroborated candidate
# saying the same thing wins when one exists -- without hard-excluding the
# long sentence outright when it's genuinely the only viable candidate.
#
# Threshold/penalty are in SECONDS, not raw words -- word count alone isn't
# the thing that actually consumes the duration budget, estimated speaking
# time is. vimo-ai's speaking_rate is configurable and has changed before
# (fixed 2.2 wps -> ~3.25 wps at speaking_rate=1.3, see
# ScriptPlanner._effective_words_per_second/short-news.yaml's own history of
# this exact bug). A fixed word threshold silently drifts out of sync with
# reality every time that rate changes; scoring off estimated_seconds (word
# count / the same words_per_second _fit_duration_budget() actually uses)
# stays correct automatically.
MAIN_EVENT_LENGTH_PENALTY_THRESHOLD_SECONDS = 6.5
MAIN_EVENT_LENGTH_PENALTY_PER_SECOND = 0.05

# Known, previously-deferred issue (see project memory "script-quality-
# open-issues", finding #1, 2026-08-29): EvidenceUnitBuilder feeds a
# `("title", item.get("title_raw", ""))` section into fact extraction
# alongside summary/body (fact_sheet_service.py._build_evidence_units), so
# an article's own headline can itself become a "fact" -- short, near-
# total title-token overlap by construction, and previously already prone
# to winning main_event/hook on overlap alone. The length penalty above
# made this worse, not better: headline text is exactly the kind of short,
# punchy phrase that clears the no-penalty zone easily, while a genuine
# body sentence carrying real information (date, attribution, numbers)
# naturally runs longer and got penalized for it -- optimizing for brevity
# over substance, backwards from what a coherent main_event needs.
# EvidenceUnitBuilder's own sentence segmentation only ever splits on
# `[.!?]` (_SENTENCE_BOUNDARY), so every genuinely extracted body sentence
# ends with terminal punctuation; Vietnamese headlines conventionally never
# carry one. This is a far more precise headline-echo signal than title
# overlap or length ever were -- it doesn't fire on short-but-complete
# sentences that legitimately end with a period.
MAIN_EVENT_HEADLINE_ECHO_PENALTY = 1.5


class ScriptContextBuilder:
    def __init__(self):
        self.time_formatter = VietnameseTimeFormatter()
        self.quality = FactQualityValidator()
        self.relevance_filter = FactRelevanceFilter()

    def build(
        self,
        fact_sheet: dict,
        content_context: dict | None = None,
        words_per_second: float | None = None,
    ) -> dict:
        words_per_second = words_per_second or ScriptDurationValidator.WORDS_PER_SECOND
        source_names = {
            str(s["source_item_id"]): s["source_id"]
            for s in fact_sheet.get("source_summary", [])
        }
        event = fact_sheet["event"]
        source_ids = list(
            dict.fromkeys(s["source_id"] for s in fact_sheet.get("source_summary", []))
        )
        confirmed, single = self.relevance_filter.filter(
            fact_sheet.get("confirmed_facts", []),
            fact_sheet.get("single_source_facts", []),
        )
        # short-news-v2 only: main_event/key_details/explanation, derived
        # purely from data already on every fact -- confirmed vs
        # single-source, and confirmed's existing independent_source_count
        # sort order from fact_sheet_service.py (most-corroborated first).
        # Deliberately NOT a `role` classification field on the fact itself.
        # `confirmed`/`single` above are FactRelevanceFilter's output, not
        # the fact sheet's raw lists -- headline-echo/near-duplicate facts
        # never reach candidates below at all, rather than only being
        # scored down.
        candidates = confirmed + single
        if candidates:
            main_event = max(
                candidates,
                key=lambda fact: self._main_event_score(
                    fact, event.get("title", ""), fact in confirmed, words_per_second
                ),
            )
            key_details = [fact for fact in confirmed if fact is not main_event]
            remaining_single = [fact for fact in single if fact is not main_event]
            if not confirmed:
                # No corroborated facts at all -- e.g. an event independently
                # reported by several publishers who each paraphrased it
                # differently, so LocalFactExtractor's verbatim-only citation
                # merge never produced a single confirmed_facts entry despite
                # genuine multi-source coverage. Promote the highest-priority
                # single-source facts (already sorted by priority in
                # fact_sheet_service.py) into key_details instead of leaving
                # it empty and starving the script down to just the hook and
                # main_event. Gated on `confirmed` (not `key_details`) so a
                # cluster with exactly one confirmed fact -- which becomes
                # main_event, leaving key_details naturally empty -- still
                # keeps its single-source facts in the weaker explanation
                # role, unchanged from before.
                key_details, remaining_single = (
                    remaining_single[:KEY_DETAILS_FALLBACK_COUNT],
                    remaining_single[KEY_DETAILS_FALLBACK_COUNT:],
                )
            explanation = remaining_single
        else:
            main_event, key_details, explanation = None, [], []
        return {
            "event_title": event["title"],
            "event_time": self.time_formatter.format(event.get("started_at")),
            "independent_source_count": len(source_ids),
            "primary_source_name": source_ids[0] if source_ids else "nguồn tin",
            "confirmed": confirmed,
            "single": single,
            "main_event": main_event,
            "key_details": key_details,
            "explanation": explanation,
            "conflicts": [
                c
                for c in fact_sheet.get("conflicting_facts", [])
                if self._valid_conflict(c)
            ],
            "unknowns": [
                u
                for u in fact_sheet.get("unknowns", [])
                if self.quality.is_meaningful_unknown(u.get("question", ""))
            ],
            "timeline": fact_sheet.get("timeline", []),
            "has_uncertainty": bool(
                fact_sheet.get("conflicting_facts") or fact_sheet.get("unknowns")
            ),
            "source_names": source_names,
            "content_context": content_context or {},
        }

    @classmethod
    def _main_event_score(
        cls, fact: dict, event_title: str, confirmed: bool, words_per_second: float
    ) -> tuple[float, float, int]:
        sentence = str(fact.get("sentence") or "")
        normalized_sentence = cls._normalize(sentence)
        title_tokens = set(cls._normalize(event_title).split()) - {
            "va",
            "tai",
            "o",
            "cua",
            "cho",
        }
        overlap = len(title_tokens & set(normalized_sentence.split())) / max(
            1, len(title_tokens)
        )
        score = float((fact.get("priority") or {}).get("score", 0.0)) + overlap
        if confirmed:
            score += 0.20
        if fact.get("temporal_status") == "CURRENT":
            score += 0.25
        if any(
            marker in normalized_sentence
            for marker in ("ban hanh cong dien", "ky cong dien", "yeu cau")
        ):
            score += 0.35
        if any(
            marker in normalized_sentence
            for marker in (
                "dai truyen hinh",
                "dai tieng noi",
                "van phong chinh phu theo doi",
            )
        ):
            score -= 0.35
        estimated_seconds = len(sentence.split()) / words_per_second
        if estimated_seconds > MAIN_EVENT_LENGTH_PENALTY_THRESHOLD_SECONDS:
            score -= (
                estimated_seconds - MAIN_EVENT_LENGTH_PENALTY_THRESHOLD_SECONDS
            ) * MAIN_EVENT_LENGTH_PENALTY_PER_SECOND
        if not sentence.rstrip().endswith((".", "!", "?", "…")):
            score -= MAIN_EVENT_HEADLINE_ECHO_PENALTY
        return (score, overlap, -len(sentence))

    @staticmethod
    def _normalize(text: str) -> str:
        import re
        import unicodedata

        value = "".join(
            char
            for char in unicodedata.normalize("NFD", text.casefold())
            if unicodedata.category(char) != "Mn"
        )
        value = value.replace("đ", "d")
        return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9]+", " ", value)).strip()

    @staticmethod
    def _valid_conflict(conflict: dict) -> bool:
        values = {
            str(value.get("value", "")).strip().lower()
            for value in conflict.get("values", [])
        }
        return (
            conflict.get("field")
            in {"victim_count", "amount", "percentage", "event_time", "location"}
            and len(values) >= 2
            and conflict.get("independent_source_count", 0) >= 2
        )
