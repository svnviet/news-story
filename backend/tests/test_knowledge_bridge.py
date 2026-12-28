from pipeline.entity import observer, vocabulary
from services import knowledge_bridge


class Dictionary:
    def __init__(self):
        self.observed = []

    def reviewed(self):
        return [{"name": "Bộ", "type": "ORGANIZATION", "status": "approved"},
                {"name": "Huế", "type": "LOCATION", "status": "approved"}]

    def observe(self, records):
        self.observed += records


class Kie:
    def reviewed_entities(self):
        return [{"name": "Bộ", "type": "ORGANIZATION", "status": "rejected"}]

    def observe_entities(self, records):
        raise TimeoutError


def test_kie_verdict_wins_and_a_broken_kie_never_stops_extraction():
    dictionary = Dictionary()
    merged = {r["name"]: r["status"] for r in knowledge_bridge.reviewed_from(dictionary, Kie())}
    assert merged == {"Bộ": "rejected", "Huế": "approved"}
    knowledge_bridge.observe_to(dictionary, Kie(), [{"name": "A"}])
    assert dictionary.observed == [{"name": "A"}]
    assert len(knowledge_bridge.reviewed_from(dictionary, object())) == 2


def test_without_kie_the_local_dictionary_is_used():
    dictionary = Dictionary()
    try:
        knowledge_bridge.connect(dictionary, url="", api_key="")
        assert "Huế" in vocabulary.get_vocabulary().approved
    finally:
        vocabulary.configure(None)
        observer.configure(None)
