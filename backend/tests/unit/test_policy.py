from datetime import datetime, timedelta, timezone

import mongomock

from policy.facts import build_facts
from policy.main import run_once
from policy.references import extract_document_refs
from policy.relevance import classify_topic


def now():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def test_refs_need_suffix_or_kind_word():
    refs = extract_document_refs("Theo Nghị định 335/2026/NĐ-CP và Thông tư số 20/2021, hạn 5/2026.")
    assert {(r.number_year, r.suffix) for r in refs} == {("335/2026", "NĐ-CP"), ("20/2021", None)}
    assert "5/2026" not in {r.number_year for r in refs}


def test_classify_prefers_crawler_topic_then_keywords():
    assert classify_topic("x", "dat_dai") == "dat_dai"
    assert classify_topic("Quy định về trợ giúp xã hội", None) == "tro_cap_an_sinh"
    assert classify_topic("Điều lệ Ban đại diện cha mẹ học sinh", None) is None


def test_facts_carry_quotes_and_sources():
    item = {
        "_id": "g1", "document_number": "335/2026/NĐ-CP", "status": "chua_hieu_luc", "title": "t",
        "extraction": {"issuing_body": "Chính phủ", "effective_date": datetime(2026, 10, 5),
                       "beneficiaries_text": "Người từ đủ 80 tuổi"},
    }
    facts = build_facts(item, "Mức chuẩn là 500.000 đồng/tháng. Không có số khác.")
    types = {f["type"] for f in facts}
    assert {"co_quan_ban_hanh", "trang_thai_hieu_luc", "doi_tuong", "muc_tien"} <= types
    assert all(f["quote"] and f["source"]["gov_item_id"] == "g1" for f in facts)


def seed(db):
    db.gov_items.insert_one({
        "_id": "g1", "item_type": "document", "document_number": "335/2026/NĐ-CP",
        "title": "Quy định chính sách trợ giúp xã hội", "status": "chua_hieu_luc", "first_seen_at": now(),
        "extraction": {"has_text": True, "issuing_body": "Chính phủ", "effective_date": datetime(2026, 10, 5),
                       "beneficiaries_text": "Người cao tuổi"},
    })
    db.gov_items.insert_one({"_id": "g2", "item_type": "document", "document_number": "81/2026/TT-BGDĐT",
                             "title": "Điều lệ Ban đại diện cha mẹ học sinh", "first_seen_at": now(), "extraction": {}})
    db.gov_item_snapshots.insert_one({"item_id": "g1", "extracted_text": "Mức trợ cấp 500.000 đồng/tháng."})
    db.source_items.insert_one({"_id": "a1", "source_item_key": "k1", "source_id": "laodong", "first_seen_at": now(),
                                "published_at": now(), "title_raw": "Hỏi đáp", "canonical_url": "http://x"})
    db.source_snapshots.insert_one({"source_item_id": "k1", "title": "Hỏi đáp",
                                    "text_content": "Theo Điều 9 Nghị định 335/2026/NĐ-CP, người cao tuổi..."})


def test_cycle_builds_brief_links_article_and_resolves_cluster_later():
    db = mongomock.MongoClient().db
    seed(db)
    first = run_once(db)
    assert first["intake"] == {"facts_ready": 1, "awaiting_text": 0, "skipped": 1}
    assert db.policy_briefs.find_one({"document_number": "335/2026/NĐ-CP"})["status"] == "facts_ready"
    assert db.policy_briefs.find_one({"document_number": "81/2026/TT-BGDĐT"})["status"] == "skipped"
    link = db.cluster_policy_links.find_one()
    assert link["document_number"] == "335/2026/NĐ-CP" and link["cluster_id"] is None
    assert link["confidence"] == 0.95 and "335/2026/NĐ-CP" in link["evidence"]

    db.cluster_memberships.insert_one({"source_item_id": "a1", "cluster_id": "c1", "active": True})
    second = run_once(db)
    assert second["links"]["resolved"] == 1
    assert db.cluster_policy_links.find_one()["cluster_id"] == "c1"
    assert db.policy_briefs.find_one({"document_number": "335/2026/NĐ-CP"})["link_stats"]["articles"] == 1


def test_rerun_is_idempotent():
    db = mongomock.MongoClient().db
    seed(db)
    run_once(db)
    run_once(db)
    assert db.cluster_policy_links.count_documents({}) == 1
    assert db.policy_briefs.count_documents({}) == 2


class FakeGroups:
    def __init__(self, fail_materialize=False):
        self.groups, self.fail = {}, fail_materialize

    def eligible_cluster_ids(self, ids):
        return [i for i in ids if i != "folded"]

    def find_policy_group(self, number):
        return self.groups.get(number)

    def create_policy_group(self, number, title, ids):
        self.groups[number] = {"group_id": "g-" + number, "status": "proposed", "member_cluster_ids": list(ids)}
        return self.groups[number]

    def add_members(self, group_id, ids):
        group = next(g for g in self.groups.values() if g["group_id"] == group_id)
        group["member_cluster_ids"] += ids
        return group

    def materialize(self, group_id):
        if self.fail:
            raise ValueError("no fact sheet")
        next(g for g in self.groups.values() if g["group_id"] == group_id)["status"] = "materialized"


def sync_fixture(status):
    from policy.group_sync import PolicyGroupSyncService
    from policy.repositories import PolicyBriefRepository, PolicyLinkRepository

    db = mongomock.MongoClient().db
    briefs, links = PolicyBriefRepository(db), PolicyLinkRepository(db)
    title = "Quy định chính sách trợ giúp người cao tuổi neo đơn"
    briefs.upsert("335/2026/NĐ-CP", {"status": status, "title": title})
    for i, (cluster, conf) in enumerate([("c1", 0.95), ("c2", 0.95), ("folded", 0.95), ("c3", 0.6)]):
        links.upsert({"source_item_id": f"a{i}", "document_number": "335/2026/NĐ-CP", "cluster_id": cluster,
                      "source_id": "s", "confidence": conf, "evidence": f"Nghị định 335/2026/NĐ-CP {title}"})
    return db, briefs, links, PolicyGroupSyncService


def test_group_materializes_news_only_when_document_text_is_unreadable():
    db, briefs, links, Sync = sync_fixture("awaiting_text")
    groups = FakeGroups()
    result = Sync(briefs, links, groups).run()
    assert result["created"] == 1 and result["materialized"] == 1
    # folded cluster and low-confidence cluster are excluded
    assert groups.groups["335/2026/NĐ-CP"]["member_cluster_ids"] == ["c1", "c2"]
    assert groups.groups["335/2026/NĐ-CP"]["status"] == "materialized"
    assert briefs.get("335/2026/NĐ-CP")["group_basis"] == "news_only"


def test_group_materializes_once_facts_ready_and_grows_with_new_articles():
    db, briefs, links, Sync = sync_fixture("facts_ready")
    groups = FakeGroups()
    assert Sync(briefs, links, groups).run()["materialized"] == 1
    assert briefs.get("335/2026/NĐ-CP")["group_basis"] == "document_facts"
    links.upsert({"source_item_id": "a9", "document_number": "335/2026/NĐ-CP", "cluster_id": "c4",
                  "source_id": "s", "confidence": 0.95,
                  "evidence": "Nghị định 335/2026/NĐ-CP Quy định chính sách trợ giúp người cao tuổi neo đơn"})
    assert Sync(briefs, links, groups).run()["grown"] == 1
    assert "c4" in groups.groups["335/2026/NĐ-CP"]["member_cluster_ids"]


def test_missing_fact_sheet_is_recorded_not_raised():
    db, briefs, links, Sync = sync_fixture("facts_ready")
    result = Sync(briefs, links, FakeGroups(fail_materialize=True)).run()
    assert result["waiting"] == 1
    assert briefs.get("335/2026/NĐ-CP")["group_blocker"] == "no fact sheet"


def test_score_cluster_combines_citation_keywords_and_title_overlap():
    from policy.classifier import THRESHOLD, score_cluster, tokens

    briefs = [tokens("Quy định chính sách trợ giúp xã hội")]
    cited, _ = score_cluster("Hỏi đáp", [], ["335/2026/NĐ-CP"], [])
    topical, reasons = score_cluster("Trợ giúp xã hội hằng tháng cho người cao tuổi", [], [], briefs)
    unrelated, _ = score_cluster("Bão Dolphin mạnh lên rất nhanh", ["Bão"], [], briefs)
    assert cited >= THRESHOLD and topical >= THRESHOLD and unrelated < THRESHOLD
    assert any("overlaps" in r for r in reasons)


def test_score_cluster_penalises_crime_headlines_but_not_cited_ones():
    from policy.classifier import THRESHOLD, score_cluster, tokens

    briefs = [tokens("Quy định về tín dụng ngân hàng đối với người dân")]
    title = "Cựu cán bộ ngân hàng bị truy tố vì vi phạm tín dụng"
    plain, _ = score_cluster("Ngân hàng siết tín dụng đối với người dân", [], [], briefs)
    crime, reasons = score_cluster(title, [], [], briefs)
    cited, _ = score_cluster(title, [], ["335/2026/NĐ-CP"], briefs)
    assert plain >= THRESHOLD > crime
    assert any("crime" in r for r in reasons)
    assert cited >= THRESHOLD  # a tracked-document citation still wins


def test_score_cluster_keywords_match_whole_words_only():
    from policy.classifier import _has_phrase

    assert _has_phrase("tăng giá đất nền", "giá đất")
    assert not _has_phrase("giá đấtx nền", "giá đất")


def test_classifier_assigns_cited_and_topical_clusters_once_and_skips_assigned():
    import datetime as dt

    from policy.classifier import PolicyClusterClassifier
    from policy.repositories import (ClusterReadRepository, PolicyBriefRepository, PolicyLinkRepository,
                                     PolicyStateRepository)

    db = mongomock.MongoClient().db
    recent = now()
    for cid, title in [("c1", "Hỏi đáp"), ("c2", "Bão Dolphin mạnh lên"), ("c3", "Trợ giúp xã hội cho người cao tuổi")]:
        db.story_clusters.insert_one({"cluster_id": cid, "canonical_title": title, "keywords": [], "last_activity_at": recent})
    db.story_clusters.insert_one({"cluster_id": "g", "is_group": True, "canonical_title": "x", "last_activity_at": recent})
    briefs, links = PolicyBriefRepository(db), PolicyLinkRepository(db)
    briefs.upsert("335/2026/NĐ-CP", {"status": "facts_ready", "title": "Quy định chính sách trợ giúp xã hội"})
    links.upsert({"source_item_id": "a", "document_number": "335/2026/NĐ-CP", "cluster_id": "c1", "source_id": "s", "confidence": 0.95})

    class Cats:
        def __init__(self):
            self.rows = {"c3": "manual"}

        def assigned_cluster_ids(self, ids):
            return {i for i in ids if i in self.rows}

        def assign(self, cid, by, meta):
            self.rows[cid] = by

    cats = Cats()
    make = lambda: PolicyClusterClassifier(ClusterReadRepository(db), links, briefs, cats, PolicyStateRepository(db))
    assert make().run()["assigned"] == 1
    assert cats.rows == {"c3": "manual", "c1": "policy-worker"}
    assert make().run()["assigned"] == 0


def test_mapping_joins_document_cluster_and_categories_and_drops_stale_rows():
    db = mongomock.MongoClient().db
    seed(db)
    db.story_clusters.insert_one({"cluster_id": "c1", "canonical_title": "Hỏi đáp", "category_id": "xa-hoi",
                                  "keywords": [], "last_activity_at": now()})
    db.cluster_memberships.insert_one({"source_item_id": "a1", "cluster_id": "c1", "active": True})
    db.cluster_category_map.insert_one({"cluster_id": "c1", "category_id": "chinh-sach"})
    result = run_once(db)
    assert result["mapping"] == {"rows": 1, "removed": 0}
    row = db.policy_cluster_mapping.find_one()
    assert (row["document_number"], row["gov_item_id"], row["cluster_id"]) == ("335/2026/NĐ-CP", "g1", "c1")
    assert row["cluster_auto_category_id"] == "xa-hoi" and "chinh-sach" in row["cluster_category_ids"]
    assert row["match"] == "exact" and row["article_count"] == 1 and row["source_ids"] == ["laodong"]

    db.cluster_policy_links.delete_many({})
    assert run_once(db)["mapping"] == {"rows": 0, "removed": 1}


def test_materialized_group_cluster_is_filed_under_the_category():
    db, briefs, links, Sync = sync_fixture("facts_ready")

    class Groups(FakeGroups):
        def materialize(self, group_id):
            super().materialize(group_id)
            next(g for g in self.groups.values() if g["group_id"] == group_id)["materialized_cluster_id"] = "group_x"

    filed = []

    class Cats:
        def assign(self, cluster_id, by, meta):
            filed.append((cluster_id, by, meta["document_number"]))

    Sync(briefs, links, Groups(), Cats()).run()
    assert filed == [("group_x", "policy-group", "335/2026/NĐ-CP")]


def test_mapping_keeps_member_clusters_after_they_are_folded_into_a_group():
    db = mongomock.MongoClient().db
    seed(db)
    db.story_clusters.insert_one({"cluster_id": "c1", "canonical_title": "t", "keywords": [], "last_activity_at": now(),
                                  "folded_into_group_id": "group_x"})
    db.cluster_memberships.insert_one({"source_item_id": "a1", "cluster_id": "c1", "active": True})
    assert run_once(db)["mapping"]["rows"] == 1


def test_short_refs_need_a_kind_word_and_no_year():
    from policy.references import extract_short_refs

    refs = extract_short_refs("Theo Thông tư 53 và Nghị định số 12, còn Thông tư 20/2021/TT-BYT thì khác, 53 tuổi.")
    assert {(r.kind, r.number) for r in refs} == {("Thông tư", "53"), ("Nghị định", "12")}


def _doc(db, item_id, number, title, issued):
    db.gov_items.insert_one({
        "_id": item_id, "item_type": "document", "document_number": number, "title": title,
        "first_seen_at": now(), "issue_date": issued,
        "extraction": {"has_text": True, "issuing_body": "NHNN", "beneficiaries_text": "Ngân hàng"},
    })
    db.gov_item_snapshots.insert_one({"item_id": item_id, "extracted_text": "Mức phạt 50.000.000 đồng."})


def _article(db, item_id, title, summary, published, first_seen):
    db.source_items.insert_one({
        "_id": item_id, "source_item_key": "k-" + item_id, "source_id": "vtv", "first_seen_at": first_seen,
        "published_at": published, "title_raw": title, "summary_raw": summary, "canonical_url": "http://x/" + item_id,
    })
    db.source_snapshots.insert_one({"source_item_id": "k-" + item_id, "title": title, "text_content": "Nội dung bài."})


def test_news_published_before_the_document_was_tracked_is_linked_by_backfill():
    db = mongomock.MongoClient().db
    issued = now() - timedelta(days=3)
    _doc(db, "g0", "20/2026/NĐ-CP", "Quy định chính sách trợ giúp xã hội", issued)
    run_once(db)  # moves the incremental checkpoint to "now"

    # The document arrives late; the newspaper wrote about it a week earlier,
    # and the article was collected before the checkpoint.
    _doc(db, "g1", "53/2026/TT-NHNN", "Quy định về an toàn trí tuệ nhân tạo trong ngành Ngân hàng", issued)
    _article(db, "a9", "Ngân hàng phải giám sát AI", "Thông tư 53 của Ngân hàng Nhà nước có hiệu lực",
             now() - timedelta(days=10), now() - timedelta(days=10))
    result = run_once(db)
    assert result["links"]["backfilled"] == 1
    link = db.cluster_policy_links.find_one({"document_number": "53/2026/TT-NHNN"})
    assert link["confidence"] == 0.8 and "Thông tư 53" in link["evidence"]
    assert db.policy_briefs.find_one({"document_number": "53/2026/TT-NHNN"})["link_backfilled_at"]

    run_once(db)  # backfill runs once per document
    assert db.cluster_policy_links.count_documents({"document_number": "53/2026/TT-NHNN"}) == 1


def test_short_ref_is_ignored_when_ambiguous_or_far_from_the_issue_date():
    db = mongomock.MongoClient().db
    issued = now() - timedelta(days=3)
    _doc(db, "g1", "53/2026/TT-NHNN", "Quy định về an toàn trí tuệ nhân tạo trong ngành Ngân hàng", issued)
    _doc(db, "g2", "53/2026/TT-BTC", "Quy định chính sách thuế cho người nộp thuế", issued)
    _article(db, "a1", "x", "Thông tư 53 mới", now(), now())  # two Thông tư 53: ambiguous
    _doc(db, "g3", "12/2026/NĐ-CP", "Quy định chính sách trợ giúp xã hội", issued - timedelta(days=200))
    _article(db, "a2", "y", "Nghị định 12 đã có hiệu lực", now(), now())  # issued far from the article
    run_once(db)
    assert db.cluster_policy_links.count_documents({}) == 0


def test_short_ref_to_another_issuers_circular_is_not_linked():
    db = mongomock.MongoClient().db
    issued = now() - timedelta(days=3)
    _doc(db, "g1", "53/2026/TT-NHNN", "Quy định về an toàn trí tuệ nhân tạo trong ngành Ngân hàng", issued)
    # Another ministry's "Thông tư 53": same number, nothing in common with the document's subject.
    _article(db, "a1", "Bộ Y tế ban hành Thông tư 53 về khám bệnh", "Thông tư 53 quy định khám chữa bệnh", now(), now())
    run_once(db)
    assert db.cluster_policy_links.count_documents({}) == 0


def test_intake_reaches_older_documents_after_a_bulk_crawl():
    from policy.repositories import GovItemRepository, PolicyBriefRepository
    from policy.services import PolicyIntakeService

    db = mongomock.MongoClient().db
    for i in range(6):  # newest first_seen_at = highest i
        db.gov_items.insert_one({
            "_id": f"g{i}", "item_type": "document", "document_number": f"{i + 1}/2026/NĐ-CP",
            "title": "Điều lệ Ban đại diện cha mẹ học sinh", "first_seen_at": now() - timedelta(hours=10 - i),
            "extraction": {},
        })
    briefs = PolicyBriefRepository(db)
    service = PolicyIntakeService(GovItemRepository(db), briefs)
    service.run(limit=2)
    service.run(limit=2)
    service.run(limit=2)
    assert db.policy_briefs.count_documents({}) == 6  # the oldest two are not starved by the settled newest


def test_group_ignores_clusters_that_only_mention_the_document_in_passing():
    db, briefs, links, Sync = sync_fixture("facts_ready")
    links.upsert({"source_item_id": "passing", "document_number": "335/2026/NĐ-CP", "cluster_id": "c1b",
                  "source_id": "s", "confidence": 0.95,
                  "evidence": "cổ phiếu tăng nhờ Nghị định 335/2026/NĐ-CP được kỳ vọng hỗ trợ lợi nhuận"})
    groups = FakeGroups()
    Sync(briefs, links, groups).run()
    assert "c1b" not in groups.groups["335/2026/NĐ-CP"]["member_cluster_ids"]


def test_is_readable_rejects_ocr_noise_and_keeps_vietnamese_text():
    from policy.facts import is_readable

    assert not is_readable("Tty theo mtc tlQ giern gi6 tr! thgc ctia viSn tti6u lQ, v6n tlugc c6p so voi mfc")
    assert is_readable("Ngân hàng Nhà nước quy định tỷ lệ dư nợ cho vay so với tổng tiền gửi tối đa là 95%.")
    assert is_readable("Mức 2,5 triệu đồng")  # too short to judge
