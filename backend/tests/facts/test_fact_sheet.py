from datetime import datetime, timezone

from pipeline.facts.fact_sheet_service import FactSheetService
from pipeline.facts.local_fact_extractor import (
    ClusterFactExtraction,
    ConflictCandidate,
    EvidenceCitation,
    FactCandidate,
    UnknownCandidate,
)


def cluster():
    now = datetime.now(timezone.utc)
    return {
        "cluster_id": "c1",
        "canonical_title": "Tuyến X tạm đóng",
        "category_id": "thoi-su",
        "first_published_at": now,
    }


def units_from(source_item_id, evidence_units):
    return [
        unit
        for unit in evidence_units
        if str(unit.source_item_id) == str(source_item_id)
    ]


def cite(unit) -> EvidenceCitation:
    return EvidenceCitation(
        evidence_id=unit.evidence_id,
        source_item_id=str(unit.source_item_id),
        quote=unit.text,
    )


class FakeExtractor:
    """Stands in for a real extractor -- respond(evidence_units) builds a
    ClusterFactExtraction using the *real* evidence units FactSheetService
    built, so citations are naturally valid (or deliberately invalid, for the
    hallucination test) without hardcoding hash-derived evidence_ids."""

    def __init__(self, respond):
        self.respond = respond
        self.calls = 0

    def extract(self, evidence_units):
        self.calls += 1
        return self.respond(evidence_units)


class FakeRepository:
    def __init__(self, latest=None):
        self._latest = latest
        self.created = []

    def get_latest(self, cluster_id):
        return self._latest

    def create(self, document):
        document["_id"] = f"fs_{len(self.created) + 1}"
        self.created.append(document)
        return document


def test_two_sources_confirm_fact_and_one_source_stays_single():
    items = [
        {
            "_id": "1",
            "source_id": "a",
            "title_raw": "Cơ quan A thông báo tuyến X tạm đóng",
            "summary_raw": "",
        },
        {
            "_id": "2",
            "source_id": "b",
            "title_raw": "Cơ quan A thông báo tuyến X tạm đóng",
            "summary_raw": "",
        },
        {
            "_id": "3",
            "source_id": "c",
            "title_raw": "Công ty B công bố kế hoạch hỗ trợ người dân",
            "summary_raw": "",
        },
    ]

    def respond(evidence_units):
        u1, u2 = units_from("1", evidence_units)[0], units_from("2", evidence_units)[0]
        u3 = units_from("3", evidence_units)[0]
        return ClusterFactExtraction(
            facts=[
                FactCandidate(
                    local_id="f1",
                    subject="Cơ quan A",
                    predicate="thông báo",
                    value="tuyến X tạm đóng",
                    sentence="Cơ quan A thông báo tuyến X tạm đóng.",
                    citations=[cite(u1), cite(u2)],
                ),
                FactCandidate(
                    local_id="f2",
                    subject="Công ty B",
                    predicate="công bố",
                    value="kế hoạch hỗ trợ người dân",
                    sentence="Công ty B công bố kế hoạch hỗ trợ người dân.",
                    citations=[cite(u3)],
                ),
            ]
        )

    sheet = FactSheetService(extractor=FakeExtractor(respond)).generate(
        cluster(), items
    )

    assert sheet["confirmed_facts"]
    assert sheet["confirmed_facts"][0]["independent_source_count"] == 2
    assert sorted(sheet["confirmed_facts"][0]["citation_source_item_ids"]) == ["1", "2"]
    assert sheet["single_source_facts"]
    assert sheet["single_source_facts"][0]["independent_source_count"] == 1


def test_conflicting_values_are_grouped_into_conflicting_facts_and_excluded_from_confirmed():
    items = [
        {
            "_id": "1",
            "source_id": "a",
            "title_raw": "Công ty A ghi nhận thiệt hại 10 tỷ đồng",
            "summary_raw": "",
        },
        {
            "_id": "2",
            "source_id": "b",
            "title_raw": "Công ty A ghi nhận thiệt hại 12 tỷ đồng",
            "summary_raw": "",
        },
    ]

    def respond(evidence_units):
        u1, u2 = units_from("1", evidence_units)[0], units_from("2", evidence_units)[0]
        return ClusterFactExtraction(
            facts=[
                FactCandidate(
                    local_id="f1",
                    subject="Công ty A",
                    predicate="ghi nhận",
                    value="10 tỷ đồng",
                    value_type="amount",
                    sentence="Công ty A ghi nhận thiệt hại 10 tỷ đồng.",
                    citations=[cite(u1)],
                ),
                FactCandidate(
                    local_id="f2",
                    subject="Công ty A",
                    predicate="ghi nhận",
                    value="12 tỷ đồng",
                    value_type="amount",
                    sentence="Công ty A ghi nhận thiệt hại 12 tỷ đồng.",
                    citations=[cite(u2)],
                ),
            ],
            conflicts=[
                ConflictCandidate(
                    field="amount",
                    fact_local_ids=["f1", "f2"],
                    note="different amounts",
                )
            ],
        )

    sheet = FactSheetService(extractor=FakeExtractor(respond)).generate(
        cluster(), items
    )

    assert sheet["conflicting_facts"]
    assert sheet["conflicting_facts"][0]["field"] == "amount"
    assert sheet["conflicting_facts"][0]["independent_source_count"] == 2
    assert sheet["confirmed_facts"] == []
    assert sheet["single_source_facts"] == []


def test_extractor_returning_nothing_produces_insufficient_data():
    items = [
        {
            "_id": "1",
            "source_id": "a",
            "title_raw": "Một sự kiện mới tại Hà Nội",
            "summary_raw": "Thông tin đang cập nhật",
        }
    ]

    sheet = FactSheetService(
        extractor=FakeExtractor(lambda units: ClusterFactExtraction())
    ).generate(cluster(), items)

    assert sheet["confirmed_facts"] == []
    assert sheet["single_source_facts"] == []
    assert sheet["unknowns"] == []
    assert sheet["status"] == "insufficient_data"


def test_hallucinated_citation_is_dropped_and_produces_no_fact():
    items = [
        {
            "_id": "1",
            "source_id": "a",
            "title_raw": "Cơ quan chức năng đang xử lý vụ việc",
            "summary_raw": "",
        }
    ]

    def respond(evidence_units):
        unit = units_from("1", evidence_units)[0]
        return ClusterFactExtraction(
            facts=[
                FactCandidate(
                    local_id="f1",
                    subject="Cơ quan chức năng",
                    predicate="xử lý",
                    value="vụ việc",
                    sentence="Cơ quan chức năng đang xử lý vụ việc.",
                    citations=[
                        EvidenceCitation(
                            evidence_id=unit.evidence_id,
                            source_item_id=str(unit.source_item_id),
                            quote="câu này không có trong evidence",
                        )
                    ],
                )
            ]
        )

    sheet = FactSheetService(extractor=FakeExtractor(respond)).generate(
        cluster(), items
    )

    assert sheet["confirmed_facts"] == []
    assert sheet["single_source_facts"] == []
    assert sheet["status"] == "insufficient_data"
    assert any(
        d["code"] == "QUOTE_NOT_VERBATIM" for d in sheet["grounding_diagnostics"]
    )


def test_content_hash_short_circuits_before_calling_extractor():
    items = [
        {"_id": "1", "source_id": "a", "title_raw": "Một sự kiện", "summary_raw": ""}
    ]
    fake = FakeExtractor(lambda units: ClusterFactExtraction())
    service = FactSheetService(extractor=fake)
    first = service.generate(cluster(), items)
    repo = FakeRepository(latest=first)
    service_with_repo = FactSheetService(repository=repo, extractor=fake)

    result = service_with_repo.generate(cluster(), items)

    assert (
        fake.calls == 1
    )  # only the very first .generate() call above actually ran the extractor
    assert result is first

    service_with_repo.generate(cluster(), items, force=True)
    assert fake.calls == 2


def test_dated_facts_are_ordered_into_timeline():
    items = [
        {
            "_id": "1",
            "source_id": "a",
            "title_raw": "Chính phủ ban hành Nghị quyết ngày 1/8/2026",
            "summary_raw": "",
        },
        {
            "_id": "2",
            "source_id": "b",
            "title_raw": "Hội nghị Trung ương khai mạc ngày 24/7/2026",
            "summary_raw": "",
        },
    ]

    def respond(evidence_units):
        u1, u2 = units_from("1", evidence_units)[0], units_from("2", evidence_units)[0]
        return ClusterFactExtraction(
            facts=[
                FactCandidate(
                    local_id="f1",
                    subject="Chính phủ",
                    predicate="ban hành",
                    value="Nghị quyết",
                    value_type="date",
                    normalized_value="1/8/2026",
                    sentence="Chính phủ ban hành Nghị quyết ngày 1/8/2026.",
                    citations=[cite(u1)],
                ),
                FactCandidate(
                    local_id="f2",
                    subject="Hội nghị Trung ương",
                    predicate="khai mạc",
                    value="",
                    value_type="date",
                    normalized_value="24/7/2026",
                    sentence="Hội nghị Trung ương khai mạc ngày 24/7/2026.",
                    citations=[cite(u2)],
                ),
            ]
        )

    sheet = FactSheetService(extractor=FakeExtractor(respond)).generate(
        cluster(), items
    )

    assert [entry["date"] for entry in sheet["timeline"]] == ["24/7/2026", "1/8/2026"]


def test_procedural_hedge_unknown_is_preserved_alongside_its_fact():
    items = [
        {
            "_id": "1",
            "source_id": "a",
            "title_raw": "Chính phủ thông qua hồ sơ Đề án thành lập thành phố Bắc Ninh trực thuộc Trung ương",
            "summary_raw": "",
        }
    ]

    def respond(evidence_units):
        unit = units_from("1", evidence_units)[0]
        return ClusterFactExtraction(
            facts=[
                FactCandidate(
                    local_id="f1",
                    subject="Chính phủ",
                    predicate="thông qua hồ sơ",
                    value="Đề án thành lập thành phố Bắc Ninh",
                    sentence="Chính phủ thông qua hồ sơ Đề án thành lập thành phố Bắc Ninh.",
                    citations=[cite(unit)],
                )
            ],
            unknowns=[
                UnknownCandidate(
                    source_item_id=str(unit.source_item_id),
                    evidence_id=unit.evidence_id,
                    quote=unit.text,
                    note="Nguồn chỉ xác nhận bước thông qua hồ sơ, chưa phải kết quả cuối cùng.",
                )
            ],
        )

    sheet = FactSheetService(extractor=FakeExtractor(respond)).generate(
        cluster(), items
    )

    assert sheet["single_source_facts"]
    assert sheet["unknowns"]
    assert sheet["unknowns"][0]["type"] == "pending_finality"
    assert sheet["unknowns"][0]["source_item_id"] == "1"
