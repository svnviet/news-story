"""The words story-api's extractor reads."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import kie
from kie.api.app import create_app
from kie.config import Settings
from kie.engine import build_engine

from .test_engine import KEY, database  # noqa: F401  (the kie_test database)


@pytest.fixture
def client(database):  # noqa: F811
    database.migrate()
    database.execute((Path(kie.__file__).parent / "words_schema.sql").read_text(encoding="utf-8"))
    database.execute("TRUNCATE nlp.word")
    return TestClient(create_app(Settings(api_key="test"), build_engine(database)), headers=KEY)


def test_words_are_added_once_and_a_disabled_word_stays_disabled(client, database):  # noqa: F811
    rows = [{"kind": "HONORIFIC", "word": "Ông", "value": "", "added_by": "t"},
            {"kind": "ACTION", "word": "bán", "value": "sell:MARKET_ACTIVITY", "added_by": "t"}]
    assert client.post("/v1/words", json=rows).json() == {"added": 2}
    assert [(w["kind"], w["word"]) for w in client.get("/v1/words").json()] == [("ACTION", "bán"), ("HONORIFIC", "ông")]
    database.execute("UPDATE nlp.word SET status = 'disabled' WHERE word = 'ông'")
    assert client.post("/v1/words", json=rows).json() == {"added": 0}
    assert [w["word"] for w in client.get("/v1/words").json()] == ["bán"]


def test_an_unknown_kind_is_refused(client):
    row = {"kind": "OTHER", "word": "x", "value": "", "added_by": "t"}
    assert client.post("/v1/words", json=[row]).status_code == 422
