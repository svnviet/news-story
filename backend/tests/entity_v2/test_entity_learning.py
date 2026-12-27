import mongomock

from pipeline.entity import observer
from repositories.entity_corpus_repository import EntityCorpusRepository
from repositories.entity_dictionary_repository import EntityDictionaryRepository
from services.entity_corpus_service import EntityCorpusService, spans_of


def test_new_names_are_counted_and_known_ones_ignored():
    repository = EntityDictionaryRepository(mongomock.MongoClient().db)
    observer.configure(repository.observe)
    try:
        entity = {"type": "ORGANIZATION", "canonical": "Sở Du lịch", "methods": ["rule_entity"]}
        known = {"type": "ORGANIZATION", "canonical": "Quốc hội", "methods": []}
        for _ in range(3):
            observer.observe([entity, known], "Hôm nay Sở Du lịch họp. Tin khác.", {"Quốc hội": 1})
        observer.flush()
    finally:
        observer.configure(None)
    [row] = repository.candidates(10)
    assert (row["name"], row["count"], row["found_by"]) == ("Sở Du lịch", 3, ["rule_entity"])
    assert row["examples"][-1] == "Hôm nay Sở Du lịch họp"


def test_spans_prefer_the_longer_name_and_reject_absent_ones():
    text = "Bộ Công an và Công an Hà Nội"
    spans = spans_of(text, [{"text": "Công an Hà Nội", "type": "ORGANIZATION"},
                            {"text": "Bộ Công an", "type": "ORGANIZATION"}])
    assert [s["start"] for s in spans] == [0, 14]
    assert spans_of(text, [{"text": "Bộ Y tế", "type": "ORGANIZATION"}]) is None


def test_labelled_sentences_give_precision_and_recall():
    db = mongomock.MongoClient().db
    corpus = EntityCorpusRepository(db)
    service = EntityCorpusService(corpus, db.article_extractions,
                                  lambda text: [{"type": "PERSON", "canonical": "An Bình"},
                                                {"type": "PERSON", "canonical": "Sai"}])
    corpus.add("An Bình gặp Lê Chi ở Huế.", [])
    [row] = service.export(5)
    row.update(done=True, entities=[{"text": "An Bình", "type": "PERSON"}, {"text": "Lê Chi", "type": "PERSON"}])
    assert service.apply_labels([row], "llm")["labeled"] == 1
    assert service.evaluate(None)["PERSON"] == {"precision": 0.5, "recall": 0.5, "found": 2, "expected": 2}
