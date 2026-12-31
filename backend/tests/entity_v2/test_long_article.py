from pipeline.features.article_extraction import _parts
from pipeline.preprocessing.evidence_builder import EvidenceUnitBuilder
from services import knowledge_bridge

SENTENCES = " ".join(f"Đây là câu số {n} của bài." for n in range(150))


def test_extraction_can_keep_every_sentence_while_the_default_stays_capped():
    build = EvidenceUnitBuilder().build
    assert len(build(source_item_id="a", sections=[("body", SENTENCES)])) == 80
    assert len(build(source_item_id="a", sections=[("body", SENTENCES)], max_units=None)) == 150


def test_a_long_text_is_cut_between_words():
    parts = list(_parts(SENTENCES, size=100))
    assert all(len(part) <= 100 for part in parts)
    assert " ".join(parts).split() == SENTENCES.split()


def test_verdicts_of_one_name_from_several_parts_are_joined():
    class Kie:
        def __init__(self):
            self.sizes = []

        def decide_batch(self, items):
            self.sizes.append(len(items))
            return [{"type": i["type"], "name": i["name"], "verdicts": [{"verdict": i["text"]}]} for i in items]

    kie = Kie()
    items = [{"type": "PERSON", "name": "A", "text": "FALSE"}] * 201 + [{"type": "PERSON", "name": "A", "text": "TRUE"}]
    verdicts = knowledge_bridge.context_verdicts(items, kie)
    assert kie.sizes == [200, 2]
    assert set(verdicts[("PERSON", "A")]) == {"FALSE", "TRUE"}
