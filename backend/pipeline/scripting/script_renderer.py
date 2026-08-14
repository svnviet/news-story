import hashlib
import html

from .duration_validator import ScriptDurationValidator
from .script_context_builder import ScriptContextBuilder
from .vietnamese_speech_formatter import VietnameseSpeechFormatter


class ScriptRenderer:
    def __init__(self, loader):
        self.loader, self.context_builder = loader, ScriptContextBuilder()

    def render(
        self, fact_sheet: dict, template_id: str = "short-news", content_context: dict | None = None
    ) -> tuple[dict, list[dict]]:
        """Sections follow narrative logic (hook -> main_event -> key_details
        -> explanation -> timeline -> unresolved -> closing), not source
        status (there is no more confirmed_fact/single_source_fact template
        shape -- that was the old short-news-v1, removed). main_event/
        key_details/explanation are derived from data already on every fact
        (confirmed vs single-source, already sorted by
        independent_source_count in fact_sheet_service.py), computed once in
        ScriptContextBuilder.build() -- deliberately NOT a `role` field on the
        fact itself: no new LLM call, no change to facts/.

        Known simplifications vs. the full narrative-template design (kept
        deliberately out of scope, not silently dropped):
        - `current_status`/`next_action` sections are not populated -- there
          is no reliable, non-fabricated signal for either without a real
          `role`/`certainty` classification step, so they're omitted rather
          than filled with a synthetic filler line.
        - No cross-item narration de-duplication for `explanation` yet.
        """
        category_id = (fact_sheet.get("event") or {}).get("category_id")
        template = self.loader.load(template_id, category_id)
        ctx = self.context_builder.build(fact_sheet, content_context)
        sections, citations = template["sections"], []
        content = {"title": ctx["event_title"]}
        content["hook"] = self._speech(self._pick_variant(sections["hook"]["templates"], ctx["event_title"]).format(**ctx))
        main_event_facts = [ctx["main_event"]] if ctx["main_event"] else []
        content["main_event"] = self._facts(main_event_facts, sections["main_event"], "main_event", citations, ctx)
        content["key_details"] = self._facts(ctx["key_details"], sections["key_details"], "key_details", citations, ctx)
        content["explanation"] = self._facts(ctx["explanation"], sections["explanation"], "explanation", citations, ctx)
        content["timeline"] = self._timeline(ctx["timeline"], sections.get("timeline", {}), citations)
        content["unconfirmed_information"] = [
            self._pick_variant(sections["conflicting_fact"]["templates"], c["field"]).format(conflict_field=c["field"])
            for c in ctx["conflicts"][: sections["conflicting_fact"].get("max_items", 1)]
        ]
        content["unconfirmed_information"] += [
            self._pick_variant(sections["unknown"]["templates"], u["question"]).format(unknown_information=u["question"].rstrip("?"))
            for u in ctx["unknowns"][: sections["unknown"].get("max_items", 2)]
        ]
        content["unconfirmed_information"] = [self._speech(item) for item in content["unconfirmed_information"]]
        closing_bucket = "uncertain" if ctx["has_uncertainty"] else "certain"
        content["closing"] = self._speech(self._pick_variant(sections["closing"][closing_bucket], ctx["event_title"]))
        order = ["hook", "main_event", "key_details", "explanation", "timeline", "unconfirmed_information", "closing"]
        self._fit_word_budget(
            content,
            citations,
            order,
            removable=["unconfirmed_information", "explanation", "key_details"],
            prefixes={"explanation": "explanation_", "key_details": "key_details_"},
            floor_keys=["main_event", "key_details"],
        )
        content["full_script"] = self._join_sections(content, order)
        return content, citations

    @staticmethod
    def _join_sections(content, order):
        return "\n\n".join(filter(None, (part for key in order for part in ([content[key]] if isinstance(content[key], str) else content[key]))))

    def _fit_word_budget(self, content, citations, order, removable, prefixes, floor_keys):
        """Remove the least important trailing segments until narration fits 70 seconds.

        `removable` is tried in priority order (least important first);
        `floor_keys` are the section(s) whose combined count must stay above 1
        before any of them can be popped to zero (never delete the last
        surviving fact); `prefixes` maps a removable section name to its
        citation `script_segment` prefix, for dropping the matching citation
        too."""
        maximum_words = int(ScriptDurationValidator.MAX_SECONDS * ScriptDurationValidator.WORDS_PER_SECOND)
        while ScriptDurationValidator.count_words(self._join_sections(content, order)) > maximum_words:
            removed_segment = None
            for section_name in removable:
                section = content[section_name]
                floor_count = sum(len(content[key]) for key in floor_keys)
                if section and (section_name not in floor_keys or floor_count > 1):
                    section.pop()
                    removed_segment = section_name
                    break
            if removed_segment is None:
                break
            prefix = prefixes.get(removed_segment)
            if prefix:
                for index in range(len(citations) - 1, -1, -1):
                    if citations[index]["script_segment"].startswith(prefix):
                        citations.pop(index)
                        break

    @staticmethod
    def _facts(facts, section, segment, citations, ctx):
        rendered = []
        templates = section["templates"]
        for index, fact in enumerate(facts[: section.get("max_items", 99)], 1):
            source = ctx["source_names"].get(str(fact["citation_source_item_ids"][0]), "nguồn tin")
            rendered.append(
                ScriptRenderer._speech(
                    templates[min(index - 1, len(templates) - 1)].format(
                        fact_sentence=fact["sentence"],
                        fact_narration=ScriptRenderer._fact_narration(fact),
                        source_name=source,
                    )
                )
            )
            citations.append(
                {
                    "script_segment": f"{segment}_{index}",
                    "fact_id": fact["fact_id"],
                    "source_item_ids": fact["citation_source_item_ids"],
                }
            )
        return rendered

    @staticmethod
    def _timeline(events, section, citations):
        rendered = []
        templates = section.get("templates", ["Trước đó, vào {timeline_time}, {timeline_event}."])
        for index, event in enumerate(events[: section.get("max_items", 3)], 1):
            if not event.get("event"):
                continue
            rendered.append(
                ScriptRenderer._speech(
                    templates[min(index - 1, len(templates) - 1)].format(
                        timeline_time=event.get("time", "thời điểm chưa xác định"),
                        timeline_event=str(event["event"]).rstrip("."),
                    )
                )
            )
            source_ids = event.get("citation_source_item_ids", [])
            if event.get("fact_id") and source_ids:
                citations.append(
                    {
                        "script_segment": f"timeline_{index}",
                        "fact_id": event["fact_id"],
                        "source_item_ids": source_ids,
                    }
                )
        return rendered

    @staticmethod
    def _pick_variant(options, seed: str) -> str:
        """Deterministic pick among phrasing variants, keyed off `seed` (not
        randomness) -- regenerating the *same* fact sheet renders identically,
        but different stories with different titles/topics land on different
        connector phrasing instead of all opening/closing with byte-identical
        sentences."""
        if len(options) == 1:
            return options[0]
        index = int(hashlib.sha256(seed.encode()).hexdigest(), 16) % len(options)
        return options[index]

    @staticmethod
    def _speech(text):
        return VietnameseSpeechFormatter.format(text)

    @staticmethod
    def _fact_narration(fact):
        # No per-predicate regex rewriting -- `sentence` is already a clean,
        # grammatical, LLM-produced rendering of the fact
        # (facts/llm_fact_extractor.py) -- prefer it always. Keep the compact
        # reconstruction only as a last resort if it's ever missing (it reads
        # as robotic Vietnamese and is unusable for TTS, but is better than
        # nothing).
        sentence = fact.get("sentence")
        if sentence:
            return sentence
        subject = html.unescape(str(fact.get("subject") or "Nguồn tin")).strip().rstrip(".,;:")
        predicate = str(fact.get("predicate") or "ghi nhận").strip()
        value = html.unescape(str(fact.get("value") or "")).strip().rstrip(".")
        if value:
            compact_value = " ".join(value.split()[:24]).rstrip(" ,;:")
            return f"{subject} cung cấp thông tin về việc {predicate}; nội dung chính là {compact_value}."
        return ""
