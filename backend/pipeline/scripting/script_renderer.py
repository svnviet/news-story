import html

from .duration_validator import ScriptDurationValidator
from .script_context_builder import ScriptContextBuilder
from .vietnamese_speech_formatter import VietnameseSpeechFormatter


class ScriptRenderer:
    def __init__(self, loader):
        self.loader, self.context_builder = loader, ScriptContextBuilder()

    def render(
        self, fact_sheet: dict, template_id: str = "short-news-v1", content_context: dict | None = None
    ) -> tuple[dict, list[dict]]:
        template, ctx = self.loader.load(template_id), self.context_builder.build(fact_sheet, content_context)
        sections, citations = template["sections"], []
        content = {"title": ctx["event_title"]}
        if ctx["independent_source_count"] >= 3:
            hook_template = sections["hook"]["multi_source"]
        elif ctx["independent_source_count"] == 2:
            hook_template = sections["hook"]["two_sources"]
        else:
            hook_template = sections["hook"]["single_source"]
        content["hook"] = self._speech(hook_template.format(**ctx))
        content["context"] = sections["context"]["templates"][0].format(**ctx) if ctx["event_time"] else ""
        content["confirmed_information"] = self._facts(
            ctx["confirmed"], sections["confirmed_fact"], "confirmed_information", citations, ctx
        )
        content["source_updates"] = self._facts(ctx["single"], sections["single_source_fact"], "source_updates", citations, ctx)
        content["source_updates"] = self._deduplicate_narrations(content["source_updates"], citations)
        content["timeline"] = self._timeline(ctx["timeline"], sections.get("timeline", {}), citations)
        content["unconfirmed_information"] = [
            sections["conflicting_fact"]["templates"][0].format(conflict_field=c["field"])
            for c in ctx["conflicts"][: sections["conflicting_fact"].get("max_items", 1)]
        ]
        content["unconfirmed_information"] += [
            sections["unknown"]["templates"][0].format(unknown_information=u["question"].rstrip("?"))
            for u in ctx["unknowns"][: sections["unknown"].get("max_items", 2)]
        ]
        closing_templates = sections["closing"]["templates"]
        content["closing"] = self._speech(closing_templates[1 if ctx["has_uncertainty"] and len(closing_templates) > 1 else 0])
        content["context"] = self._speech(content["context"])
        content["unconfirmed_information"] = [self._speech(item) for item in content["unconfirmed_information"]]
        self._fit_word_budget(content, citations)
        content["full_script"] = self._join_sections(content)
        return content, citations

    @staticmethod
    def _deduplicate_narrations(updates, citations):
        output, seen, segment_mapping = [], set(), {}
        for index, update in enumerate(updates, 1):
            body = update.split(", ", 1)[-1].strip().casefold()
            if body in seen:
                continue
            seen.add(body)
            output.append(update)
            segment_mapping[f"source_updates_{index}"] = f"source_updates_{len(output)}"
        retained = []
        for citation in citations:
            segment = citation.get("script_segment", "")
            if not segment.startswith("source_updates_"):
                retained.append(citation)
            elif segment in segment_mapping:
                retained.append({**citation, "script_segment": segment_mapping[segment]})
        citations[:] = retained
        return output

    @staticmethod
    def _join_sections(content):
        ordered = [
            content["hook"],
            content["context"],
            *content["confirmed_information"],
            *content["source_updates"],
            *content["timeline"],
            *content["unconfirmed_information"],
            content["closing"],
        ]
        return "\n\n".join(filter(None, ordered))

    def _fit_word_budget(self, content, citations):
        """Remove the least important trailing segments until narration fits 70 seconds."""
        maximum_words = int(ScriptDurationValidator.MAX_SECONDS * ScriptDurationValidator.WORDS_PER_SECOND)
        removable = ["unconfirmed_information", "source_updates", "confirmed_information"]
        while ScriptDurationValidator.count_words(self._join_sections(content)) > maximum_words:
            removed_segment = None
            for section_name in removable:
                section = content[section_name]
                fact_count = len(content["source_updates"]) + len(content["confirmed_information"])
                if section and (section_name == "unconfirmed_information" or fact_count > 1):
                    section.pop()
                    removed_segment = section_name
                    break
            if removed_segment is None:
                break
            prefix = {
                "source_updates": "source_updates_",
                "confirmed_information": "confirmed_information_",
            }.get(removed_segment)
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
    def _speech(text):
        return VietnameseSpeechFormatter.format(text)

    @staticmethod
    def _fact_narration(fact):
        # Used to special-case ~8 predicates ("kỷ luật", "chủ trì", "khởi tố", ...)
        # with hand-written regex rewrites, each overfit to one specific past story
        # (a Lạng Sơn disciplinary case, a fire, a corruption case) -- they matched
        # on predicate string alone, so any new fact sharing a predicate word (e.g.
        # a *different* "chủ trì" event) risked getting that old story's hardcoded
        # phrasing. `sentence` is already a clean, grammatical, LLM-produced
        # rendering of the fact (facts/llm_fact_extractor.py) -- prefer it always,
        # keeping the compact reconstruction only as a last resort if it's ever
        # missing (it reads as robotic Vietnamese and is unusable for TTS, but is
        # better than nothing).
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
