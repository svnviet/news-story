"""Legal case dossier: slot filing, related-cluster discovery and the worker
that rides GroupProposalWorker's tick (mongomock throughout)."""

from datetime import datetime, timedelta, timezone

import mongomock

from pipeline.grouping.worker import GroupProposalWorker
from pipeline.legal_case.case_slots import classify_fact
from pipeline.legal_case.dossier_builder import CaseDossierBuilder
from pipeline.legal_case.related_finder import LegalCaseRelatedFinder
from pipeline.legal_case.worker import LegalCaseDossierWorker
from pipeline.legal_case.case_registry import CaseRegistry
from repositories import (
    CaseDossierRepository,
    CaseLinkRepository,
    CaseRepository,
    MembershipRepository,
    ClusterRepository,
    FactSheetRepository,
    ensure_indexes,
)

def _builder(db, repo):
    registry = CaseRegistry(
        CaseRepository(db), CaseLinkRepository(db), repo, MembershipRepository(db)
    )
    return CaseDossierBuilder(
        LegalCaseRelatedFinder(repo), FactSheetRepository(db), repo, registry
    )


_NOW = datetime(2026, 12, 18, 12, 0)  # naive, as Mongo returns it

NAMES = ["alpha", "bravo", "charlie", "delta", "echo", "foxtrot", "golf", "hotel"]


def _cluster(cluster_id, title, tokens, category="phap-luat", **overrides):
    doc = {
        "cluster_id": cluster_id,
        "canonical_title": title,
        "category_id": category,
        "status": "developing",
        "article_count": 2,
        "candidate_tokens": tokens,
        "last_activity_at": _NOW,
        "trend": {"score": 50},
        "clustering": {"review_required": False},
    }
    doc.update(overrides)
    return doc


def _sheet(cluster_id, sentences):
    return {
        "cluster_id": cluster_id,
        "revision": 1,
        "confirmed_facts": [
            {"fact_id": f"fact_{i:03d}", "sentence": s} for i, s in enumerate(sentences)
        ],
        "single_source_facts": [],
    }


def _seed_db():
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    clusters = db.story_clusters
    # The case: three clusters naming it, in different categories.
    clusters.insert_many(
        [
            _cluster("seed", "Vụ Alpha Bravo Charlie Delta bị bắt", ["alpha", "bravo", "charlie", "delta", "echo", "bắt", "công"]),
            _cluster("profile", "alpha bravo charlie delta là ai", ["alpha", "bravo", "charlie", "delta", "ai"], category="giai-tri"),
            _cluster("lawyer", "luật sư nói alpha bravo charlie delta", ["alpha", "bravo", "charlie", "delta", "luật"]),
            # Unrelated but shares the generic tokens only.
            _cluster("weather", "thời tiết rét đậm", ["bắt", "công", "rét", "đậm"], category="thoi-su"),
        ]
    )
    # Plenty of unrelated clusters carrying the generic tokens, so they are
    # frequent in the window while the case's names stay rare.
    clusters.insert_many(
        [
            _cluster(f"noise{i}", f"tin khác {i}", ["bắt", "công", f"n{i}"], category="thoi-su")
            for i in range(300)
        ]
    )
    sheets = FactSheetRepository(db).collection
    sheets.insert_many(
        [
            _sheet("seed", [
                "Ngày 18/12, Công an khởi tố 8 bị can về tội “Đưa hoặc sử dụng trái phép thông tin mạng” theo khoản 2 Điều 288.",
                "Các bị can bị tạm giam để phục vụ điều tra.",
            ]),
            _sheet("profile", ["Hứa sinh năm 1982, thường trú tại TPHCM.", "Ngày 18/12, Công an khởi tố 8 bị can về tội “Đưa hoặc sử dụng trái phép thông tin mạng” theo khoản 2 Điều 288."]),
            _sheet("lawyer", ["Luật sư cho rằng mức hình phạt cao nhất là 7 năm tù."]),
            _sheet("weather", ["Bắc Bộ rét đậm."]),
        ]
    )
    return db


def test_classify_fact_files_into_slots():
    slots = classify_fact("Luật sư cho rằng mức hình phạt cao nhất là 7 năm tù.")
    assert "penalty" in slots and "legal_opinion" in slots
    assert classify_fact("Trời hôm nay đẹp") == []


def test_related_finder_keeps_case_clusters_and_drops_generic_overlap():
    db = _seed_db()
    repo = ClusterRepository(db)
    related = LegalCaseRelatedFinder(repo).find(repo.get("seed"), min_score=0.2, min_overlap=3)
    ids = {row["cluster_id"] for row in related}
    assert ids == {"profile", "lawyer"}


def test_dossier_dedupes_facts_and_reports_gaps():
    db = _seed_db()
    repo = ClusterRepository(db)
    builder = _builder(db, repo)
    dossier = builder.build(repo.get("seed"), now=_NOW)
    sentences = [f["sentence"] for f in dossier["facts"]]
    assert len(sentences) == len(set(sentences)) == 4  # duplicate across clusters dropped
    assert dossier["member_cluster_ids"][0] == "seed"
    by_slot = {c["slot_id"]: c for c in dossier["coverage"]}
    assert by_slot["penalty"]["count"] == 1 and by_slot["penalty"]["gap"]
    assert "penalty" in dossier["gaps"] and dossier["ready"] is False
    assert by_slot["charge"]["count"] >= 1


def test_worker_builds_once_and_skips_covered_cluster():
    db = _seed_db()
    repo = ClusterRepository(db)
    builder = _builder(db, repo)
    dossiers = CaseDossierRepository(db)
    worker = LegalCaseDossierWorker(repo, dossiers, builder, categories=["phap-luat"], max_seeds=5)

    first = worker.run(now=_NOW)
    assert first["built"] >= 1 and first["errors"] == 0
    assert dossiers.get("seed") is not None
    # 'profile'/'lawyer' sit inside the seed's dossier: no duplicate dossiers.
    assert dossiers.get("lawyer") is None

    again = worker.run(now=_NOW + timedelta(hours=3))
    assert again["built"] == 0  # no new activity on the seed


def test_group_proposal_worker_runs_dossier_job_on_its_tick():
    db = _seed_db()
    repo = ClusterRepository(db)
    calls = []

    class _Stub:
        def run(self):
            calls.append(1)
            return {"built": 2, "skipped": 0, "ready": 0, "errors": 0}

    worker = GroupProposalWorker(
        grouping=_NoGrouping(), clusters=repo, script_planner=None, video_jobs=None,
        legal_case_worker=_Stub(),
    )
    counters = worker.run()
    assert calls == [1] and counters["legal_dossiers_built"] == 2


class _NoGrouping:
    class groups:
        @staticmethod
        def find_active_for_cluster(_):
            return None

    def list_proposals(self, **_):
        return []


def _f(cluster_id, sentence, confirmed=False, fact_id="f"):
    return {"cluster_id": cluster_id, "fact_id": fact_id, "sentence": sentence,
            "confirmed": confirmed, "slots": classify_fact(sentence)}


def test_consolidate_merges_paraphrases_and_counts_support():
    from pipeline.legal_case.fact_consolidator import consolidate

    claims = consolidate([
        _f("a", "Cơ quan Cảnh sát điều tra Công an TPHCM tiếp tục mở rộng điều tra, làm rõ vai trò của từng người.", fact_id="1"),
        _f("b", "Hiện Cơ quan Cảnh sát điều tra Công an TP.HCM đang tiếp tục mở rộng điều tra, làm rõ vai trò của từng người.", True, fact_id="2"),
        _f("a", "Phim được đăng trên kênh YouTube 77 BÌNH ĐỊNH, thu hút 314.798 lượt xem.", fact_id="3"),
    ])
    assert len(claims) == 2
    merged = next(c for c in claims if len(c["variants"]) == 2)
    assert merged["support_count"] == 2 and merged["confirmed"] is True
    assert merged["fact_id"] == "2"  # confirmed wording is the representative


def test_consolidate_keeps_different_numbers_apart():
    from pipeline.legal_case.fact_consolidator import consolidate

    claims = consolidate([
        _f("a", "Cơ quan điều tra đã khởi tố 8 bị can liên quan vụ phim ca nhạc."),
        _f("b", "Cơ quan điều tra đã khởi tố 6 bị can liên quan vụ phim ca nhạc."),
    ])
    assert len(claims) == 2


def test_consolidate_keeps_same_template_about_different_people_apart():
    from pipeline.legal_case.fact_consolidator import consolidate

    claims = consolidate([
        _f("a", "Theo Vietnamnet, Hiếu Hiền xuất thân trong gia đình có truyền thống nghệ thuật."),
        _f("b", "Hứa Minh Đạt xuất thân trong gia đình có truyền thống nghệ thuật."),
    ])
    assert len(claims) == 2


def test_structural_problem_flags_junk_and_keeps_real_facts():
    from pipeline.legal_case.fact_quality import structural_problem

    assert structural_problem("Khi phát hiện kho hàng giả, B.") == "cut_at_initial"
    assert structural_problem("Trong khi đó, người bạn thân chí cốt từ thuở hàn vi của B.") == "cut_at_initial"
    assert structural_problem(">>> Mời độc giả xem thêm video về vụ việc này:") == "markup"
    assert structural_problem("PV: Công an TP.HCM khởi tố 8 bị can trong vụ án.") == "markup"
    assert structural_problem("thu hút hàng triệu lượt xem trên YouTube.") == "fragment"
    assert structural_problem("Khởi tố Quách Ngọc Tuyên và nhiều diễn viên đóng phim giang hồ") == "headline_or_lead_in"
    assert structural_problem("Phim có 24 phân đoạn.") == "too_short"
    assert structural_problem("Phim được đăng trên kênh YouTube 77 BÌNH ĐỊNH, thu hút 314.798 lượt xem.") is None


def test_builder_drops_junk_counts_it_and_flags_topic():
    db = _seed_db()
    FactSheetRepository(db).collection.update_one(
        {"cluster_id": "seed"},
        {"$push": {"confirmed_facts": {"$each": [
            {"fact_id": "x1", "sentence": ">>> Mời độc giả xem thêm video về vụ việc này:"},
            {"fact_id": "x3", "sentence": "Alpha bravo charlie bị khởi tố vì phát tán phim ca nhạc cổ xúy bạo lực."},
            {"fact_id": "x2", "sentence": "Một thanh niên tàng trữ trái phép chất ma túy bị phát hiện khi kiểm tra."},
        ]}}},
    )
    repo = ClusterRepository(db)
    builder = _builder(db, repo)
    dossier = builder.build(repo.get("seed"), now=_NOW)
    assert dossier["dropped"].get("markup") == 1
    by_sentence = {f["sentence"]: f for f in dossier["facts"]}
    teaser = by_sentence["Một thanh niên tàng trữ trái phép chất ma túy bị phát hiện khi kiểm tra."]
    assert teaser["on_topic"] is False  # kept, but flagged
    named = by_sentence["Alpha bravo charlie bị khởi tố vì phát tán phim ca nhạc cổ xúy bạo lực."]
    assert named["on_topic"] is True
