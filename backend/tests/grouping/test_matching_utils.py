from pipeline.grouping.matching_utils import entity_tokens, jaccard, keyword_tokens


def test_entity_tokens_unions_and_casefolds_all_three_buckets():
    cluster = {
        "entities": {
            "people": ["Nguyễn Văn A"],
            "organizations": ["Bộ Y Tế"],
            "locations": ["Hà Nội"],
        }
    }

    assert entity_tokens(cluster) == {"nguyễn văn a", "bộ y tế", "hà nội"}


def test_entity_tokens_empty_for_missing_entities():
    assert entity_tokens({}) == set()
    assert entity_tokens({"entities": None}) == set()


def test_keyword_tokens_reads_candidate_tokens_and_casefolds():
    cluster = {"candidate_tokens": ["Tai", "Nan", "Lao", "Dong"]}

    assert keyword_tokens(cluster) == {"tai", "nan", "lao", "dong"}


def test_keyword_tokens_empty_for_missing_candidate_tokens():
    assert keyword_tokens({}) == set()


def test_jaccard_of_empty_set_is_zero():
    assert jaccard(set(), {"a"}) == 0.0
    assert jaccard({"a"}, set()) == 0.0
    assert jaccard(set(), set()) == 0.0


def test_jaccard_union_and_intersection():
    assert jaccard({"a", "b"}, {"b", "c"}) == 1 / 3


def test_jaccard_is_one_for_identical_sets():
    assert jaccard({"a", "b"}, {"a", "b"}) == 1.0
