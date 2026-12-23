from pipeline.facts.fact_entities import FactEntityAnnotator


class Mention:
    def __init__(self, entity_type, text, sources=("ner",)):
        self.entity_type, self.text, self.candidate_sources = entity_type, text, list(sources)
        self.start, self.end = 0, len(text)
        self.semantic_scope, self.validation_status = "standalone", "valid"
        self.entity_subtype, self.role_mentions = None, []


class FakePipeline:
    def __init__(self, by_sentence):
        self.by_sentence, self.calls = by_sentence, 0

    def extract(self, unit):
        self.calls += 1
        return self.by_sentence.get(unit.text, [])


def _annotate(by_sentence, **kwargs):
    pipeline = FakePipeline(by_sentence)
    facts = [{"sentence": s} for s in by_sentence]
    annotator = FactEntityAnnotator(pipeline, **kwargs)
    annotator.annotate(facts)
    return facts, pipeline, annotator


def test_short_name_links_to_the_only_full_name():
    facts, *_ = _annotate(
        {
            "s1": [Mention("PERSON", "Phạm Hồng Phong", ["person_birth_pattern"])],
            "s2": [Mention("PERSON", "Phong")],
        }
    )
    assert facts[1]["entities"] == [{"type": "PERSON", "text": "Phong", "name": "Phạm Hồng Phong"}]


def test_ambiguous_short_name_and_initials_are_not_expanded():
    facts, *_ = _annotate(
        {
            "s1": [Mention("PERSON", "Lê Văn Nam", ["person_birth_pattern"])],
            "s2": [Mention("PERSON", "Đinh Công Nam", ["person_birth_pattern"])],
            "s3": [Mention("PERSON", "Nam"), Mention("PERSON", "N.V.T"), Mention("PERSON", "T")],
        }
    )
    assert [e["name"] for e in facts[2]["entities"]] == ["Nam", "N.V.T", "T"]


def test_word_before_a_given_name_is_not_a_full_name():
    facts, *_ = _annotate(
        {"s1": [Mention("PERSON", "Riêng Minh")], "s2": [Mention("PERSON", "Minh")]}
    )
    assert facts[1]["entities"][0]["name"] == "Minh"


def test_name_typed_location_becomes_person_when_the_sheet_proves_it():
    facts, *_ = _annotate(
        {
            "s1": [Mention("PERSON", "Đinh Công Nam", ["person_birth_pattern"])],
            "s2": [Mention("LOCATION", "Đinh Công Nam")],
            "s3": [Mention("LOCATION", "Hưng Yên", ["dictionary"])],
        }
    )
    assert facts[1]["entities"][0]["type"] == "PERSON"
    assert facts[2]["entities"][0]["type"] == "LOCATION"


def test_same_person_is_listed_once_per_fact():
    facts, *_ = _annotate(
        {
            "s1": [
                Mention("PERSON", "Phạm Hồng Phong", ["person_birth_pattern"]),
                Mention("PERSON", "Phong"),
            ]
        }
    )
    assert len(facts[0]["entities"]) == 1


def test_cap_cache_and_failure():
    facts, pipeline, annotator = _annotate({"s1": [], "s2": []}, max_facts=1)
    assert "entities" in facts[0] and "entities" not in facts[1]
    annotator.annotate([{"sentence": "s1"}])
    assert pipeline.calls == 1

    class Broken:
        def extract(self, unit):
            raise RuntimeError("model missing")

    broken = [{"sentence": "x"}]
    FactEntityAnnotator(Broken()).annotate(broken)
    assert broken == [{"sentence": "x"}]


def test_real_pipeline_reaches_facts():
    facts = [
        {"sentence": "Công an khởi tố Đinh Công Nam (SN 2001, trú tỉnh Hưng Yên) về tội cướp tài sản."},
        {"sentence": "Mai Thị Tuyết (sinh năm 1987), Giám đốc Công ty TNHH Dịch vụ Linh Kiên, bị bắt."},
    ]
    FactEntityAnnotator().annotate(facts)
    assert {"type": "PERSON", "text": "Đinh Công Nam", "name": "Đinh Công Nam"} in facts[0]["entities"]
    names = [e["name"] for e in facts[1]["entities"] if e["type"] == "PERSON"]
    assert names == ["Mai Thị Tuyết"]
