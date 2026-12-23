import copy
import itertools
import json
import os
import subprocess
import sys

from pipeline.entity import EntityPipeline
from pipeline.entity.providers import DictionaryProvider
from pipeline.geocoding.geo_resolver import GeoResolver

from .helpers import evidence


def semantic_geo_rows(rows):
    return json.loads(json.dumps(rows, ensure_ascii=False, sort_keys=True))


def test_same_geo_alias_permutations_merge_without_last_write_wins():
    resolver = GeoResolver(db=None)
    aliases = ["Vietnam", "Việt Nam", "Vietnam"]
    outputs = [
        semantic_geo_rows(resolver.find_mentions("", list(order)))
        for order in itertools.permutations(aliases)
    ]

    assert all(output == outputs[0] for output in outputs)
    assert len(outputs[0]) == 1
    [country] = outputs[0]
    assert country["geo_id"] == "country:VN"
    assert country["canonical_name"] == "Việt Nam"
    assert country["matched_aliases"] == ["Vietnam", "Việt Nam"]
    assert country["alias_provenance"] == [
        {"alias": "Vietnam", "normalized_alias": "vietnam", "source": "iso3166"},
        {
            "alias": "Việt Nam",
            "normalized_alias": "việt nam",
            "source": "project_aliases",
        },
    ]


def test_resolver_does_not_mutate_inputs_or_alias_registry():
    resolver = GeoResolver(db=None)
    detected = ["Vietnam", "Việt Nam", "Vietnam"]
    detected_before = copy.deepcopy(detected)
    registry_before = copy.deepcopy(resolver.alias_index)

    resolver.find_mentions("", detected)

    assert detected == detected_before
    assert resolver.alias_index == registry_before


def test_distinct_geo_ids_remain_separate_and_stably_ordered():
    resolver = GeoResolver(db=None)

    rows = resolver.find_mentions("", ["Hoa Kỳ", "Vietnam", "Việt Nam"])

    assert [row["geo_id"] for row in rows] == ["country:US", "country:VN"]


def test_dictionary_provider_preserves_both_evidence_surfaces_without_duplicates():
    provider = DictionaryProvider()
    unit = evidence(
        "Vietnam hợp tác với Việt Nam trong chương trình thử nghiệm quốc tế"
    )

    candidates = provider.find(unit)
    locations = [
        (item.text, item.start, item.end, item.geo["geo_id"]) for item in candidates
    ]

    assert locations.count(("Vietnam", 0, 7, "country:VN")) == 1
    vietnamese_start = unit.text.index("Việt Nam")
    assert (
        locations.count(
            ("Việt Nam", vietnamese_start, vietnamese_start + 8, "country:VN")
        )
        == 1
    )


def test_candidate_sources_are_stable_for_english_and_vietnamese_surfaces():
    unit = evidence(
        "Vietnam hợp tác tại Việt Nam trong chương trình thử nghiệm quốc tế"
    )
    first = EntityPipeline().extract(unit)
    second = EntityPipeline().extract(unit)

    def locations(mentions):
        return [
            (item.text, item.start, item.end, item.candidate_sources)
            for item in mentions
            if item.entity_type == "LOCATION"
        ]

    assert locations(first) == locations(second)
    assert {item[0] for item in locations(first)} >= {"Vietnam", "Việt Nam"}


def test_formerly_seed_dependent_mentions_are_identical_across_processes():
    script = r"""
import json
from domain.evidence import EvidenceUnit
from pipeline.entity import EntityPipeline
text = (
    "Vietnam Game Jam 2026 quy tụ 84 nhà phát triển game từ nhiều địa phương, cùng hoàn thiện 19 sản phẩm "
    "trong 48 giờ, tạo sân chơi kết nối cộng đồng làm game độc lập tại Việt Nam."
)
unit = EvidenceUnit(
    evidence_id="ev_04e7b8901ada60fe12de4cd2",
    source_item_id="6a5e3120126317b4e2dd47f8",
    section="summary",
    paragraph_index=0,
    sentence_index=0,
    text=text,
    start_offset=46,
    end_offset=222,
    content_hash="sha256:e35c71ebe2523ab3668942b04c15ad853943fbc7237cf46637363065eeaebfdb",
    extractor_version="sentence-extractor-v4",
)
mentions = EntityPipeline().extract(unit)
payload = [
    {
        "mention_id": item.mention_id,
        "text": item.text,
        "start": item.start,
        "end": item.end,
        "entity_type": item.entity_type,
        "candidate_sources": item.candidate_sources,
    }
    for item in mentions
]
print(json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")))
"""
    outputs = []
    for seed in (0, 1, 42):
        # The script prints non-ASCII JSON; force UTF-8 so a Windows (cp1252)
        # pipe doesn't fail the child before it can print anything.
        environment = dict(os.environ, PYTHONHASHSEED=str(seed), PYTHONIOENCODING="utf-8")
        completed = subprocess.run(
            [sys.executable, "-c", script],
            check=True,
            capture_output=True,
            text=True,
            encoding="utf-8",
            env=environment,
        )
        outputs.append(json.loads(completed.stdout))

    assert outputs[0] == outputs[1] == outputs[2]
    by_text = {item["text"]: item for item in outputs[0]}
    assert by_text["Vietnam"]["candidate_sources"] == ["dictionary"]
    assert by_text["Việt Nam"]["candidate_sources"] == [
        "dictionary",
        "ner",
        "phrase",
        "context_rule:location.preposition-before-place",
    ]
