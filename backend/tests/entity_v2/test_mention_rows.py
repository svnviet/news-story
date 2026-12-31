from types import SimpleNamespace

from pipeline.entity import mention_sink
from pipeline.entity.mention_rows import mention_rows


def unit(text, section="body", index=0):
    return SimpleNamespace(text=text, section=section, sentence_index=index)


def entity(kind, name, role=None):
    return {"type": kind, "canonical": name, "text": name, **({"role": role} if role else {})}


def test_a_place_inside_an_organisation_points_to_it_and_one_on_its_own_does_not():
    found = [entity("LOCATION", "Việt Nam"), entity("ORGANIZATION", "Đài Truyền hình Việt Nam")]
    rows = mention_rows(found, [unit("Đài Truyền hình Việt Nam đưa tin bão vào Việt Nam.")])
    assert [(r["text"], r["role"], r["parent"]) for r in rows] == [
        ("Đài Truyền hình Việt Nam", "SUBJECT", None), ("Việt Nam", "PART_OF_NAME", 0),
        ("Việt Nam", "SUBJECT", None)]


def test_a_credit_keeps_its_role_and_position():
    rows = mention_rows([entity("PERSON", "TRẦN MAI", "PHOTO_CREDIT")], [unit("Toàn cảnh - Ảnh: TRẦN MAI")])
    assert [(r["start"], r["role"], r["type"]) for r in rows] == [(17, "PHOTO_CREDIT", "PERSON")]


def test_a_dead_receiver_is_left_alone_for_a_while():
    calls = []

    def broken(*args):
        calls.append(args)
        raise OSError

    mention_sink.configure(broken)
    try:
        assert mention_sink.record("a", "v", []) is False
        assert mention_sink.record("b", "v", []) is False
        assert len(calls) == 1
    finally:
        mention_sink.configure(None)
