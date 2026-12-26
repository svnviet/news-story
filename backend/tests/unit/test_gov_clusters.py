from datetime import datetime, timedelta, timezone

import mongomock
from policy.gov_clusters import CATEGORY_ID, GovClusterService
from policy.main import run_once
from services.gov_cluster_adapter import GovClusterAdapter

NUMBER = "335/2026/NĐ-CP"
TEXT = (
    "Điều 1. Phạm vi điều chỉnh. Nghị định này quy định chính sách trợ giúp xã hội. "
    "Điều 2. Đối tượng áp dụng. Người cao tuổi từ đủ 80 tuổi. "
    "Điều 3. Mức trợ cấp. Mức trợ cấp là 500.000 đồng mỗi tháng. "
    "Điều 4. Hiệu lực thi hành. Nghị định này có hiệu lực từ ngày 01/11/2026."
)


def now():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def seed(db, text=TEXT, with_news=True):
    db.gov_items.insert_one({
        "_id": "g1", "item_type": "document", "document_number": NUMBER, "source_id": "vanban_chinhphu",
        "title": "Quy định chính sách trợ giúp xã hội cho người cao tuổi", "status": "chua_hieu_luc",
        "issue_date": now(), "first_seen_at": now(), "last_seen_at": now(),
        "extraction": {"has_text": bool(text), "issuing_body": "Chính phủ", "effective_date": datetime(2026, 11, 1)},
    })
    if text:
        db.gov_item_snapshots.insert_one({"item_id": "g1", "extracted_text": text})
    if with_news:
        db.story_clusters.insert_one({
            "cluster_id": "news-1", "canonical_title": "Người cao tuổi được trợ cấp mới", "article_count": 3,
            "source_ids": ["laodong", "vnexpress"], "keywords": ["trợ cấp"],
            "first_published_at": now(), "last_activity_at": now(), "status": "developing",
        })
        db.fact_sheets.insert_one({
            "cluster_id": "news-1", "revision": 1, "status": "draft",
            "confirmed_facts": [{
                "fact_id": "fact_001", "sentence": "Nghị định 335/2026/NĐ-CP tăng mức trợ cấp hằng tháng cho người cao tuổi từ tháng 11.",
                "status": "confirmed", "citation_source_item_ids": ["a1"], "independent_source_count": 2,
                "priority": {"score": 0.6, "level": "important", "reasons": []},
            }],
            "single_source_facts": [], "timeline": [], "source_summary": [], "conflicting_facts": [], "unknowns": [],
        })
        db.cluster_policy_links.insert_one({
            "source_item_id": "a1", "document_number": NUMBER, "cluster_id": "news-1", "confidence": 0.95,
            "source_id": "laodong", "published_at": now(), "title": "t", "url": "http://x", "evidence": "e",
        })


def service(db):
    return GovClusterService(GovClusterAdapter(db))


def test_gov_document_becomes_a_labelled_cluster_with_confirmed_facts_and_news_attached():
    db = mongomock.MongoClient().db
    seed(db)
    result = service(db).run()
    assert result["created"] == 1 and result["with_rss"] == 1

    cluster = db.story_clusters.find_one({"origin": "gov"})
    assert cluster["gov_document_numbers"] == [NUMBER]
    assert cluster["is_group"] is True and cluster["member_cluster_ids"] == ["news-1"]  # images come from the news cluster
    assert cluster["article_count"] == 1 + 3 and set(cluster["source_ids"]) == {"vanban_chinhphu", "laodong", "vnexpress"}
    assert db.cluster_category_map.find_one({"cluster_id": cluster["cluster_id"], "category_id": CATEGORY_ID})

    sheet = db.fact_sheets.find_one({"cluster_id": cluster["cluster_id"]})
    gov_facts = [f for f in sheet["confirmed_facts"] if f.get("basis") == "primary_document"]
    assert {"pham_vi", "doi_tuong", "muc_tien", "hieu_luc"} <= {f["predicate"] for f in gov_facts}
    assert all(f["status"] == "confirmed" and f["priority"]["level"] for f in gov_facts)
    assert any(f.get("basis") == "news" for f in sheet["confirmed_facts"])  # the attached news facts
    assert [f["fact_id"] for f in sheet["confirmed_facts"]][:2] == ["fact_001", "fact_002"]
    assert any(e["event_time"] == "2026-11-01" for e in sheet["timeline"])  # effective date reaches the timeline


def test_running_again_changes_nothing_and_dry_run_writes_nothing():
    db = mongomock.MongoClient().db
    seed(db)
    assert service(db).run(dry_run=True)["created"] == 1
    assert db.story_clusters.count_documents({"origin": "gov"}) == 0
    service(db).run()
    again = service(db).run()
    assert again["unchanged"] == 1 and again["created"] == 0
    assert db.fact_sheets.count_documents({"cluster_id": db.story_clusters.find_one({"origin": "gov"})["cluster_id"]}) == 1


def test_new_news_updates_the_same_cluster_with_a_new_revision():
    db = mongomock.MongoClient().db
    seed(db)
    service(db).run()
    cluster_id = db.story_clusters.find_one({"origin": "gov"})["cluster_id"]
    db.story_clusters.insert_one({
        "cluster_id": "news-2", "canonical_title": "Hỏi đáp trợ cấp", "article_count": 2, "source_ids": ["tuoitre"],
        "first_published_at": now(), "last_activity_at": now(), "status": "developing",
    })
    db.fact_sheets.insert_one({
        "cluster_id": "news-2", "revision": 1, "status": "draft", "single_source_facts": [], "timeline": [],
        "confirmed_facts": [{"fact_id": "fact_001", "sentence": "Hồ sơ nộp tại Ủy ban nhân dân xã nơi cư trú.", "status": "confirmed",
                             "priority": {"score": 0.4, "level": "supporting", "reasons": []}, "citation_source_item_ids": ["a2"]}],
    })
    db.cluster_policy_links.insert_one({"source_item_id": "a2", "document_number": NUMBER, "cluster_id": "news-2", "confidence": 0.95})
    result = service(db).run()
    assert result["updated"] == 1 and db.story_clusters.count_documents({"origin": "gov"}) == 1
    assert db.story_clusters.find_one({"cluster_id": cluster_id})["member_cluster_ids"] == ["news-1", "news-2"]
    assert sorted(s["revision"] for s in db.fact_sheets.find({"cluster_id": cluster_id})) == [1, 2]


def test_a_document_with_no_text_and_no_news_waits_instead_of_making_an_empty_cluster():
    db = mongomock.MongoClient().db
    seed(db, text="", with_news=False)
    result = service(db).run()
    assert result["waiting"] == 1 and db.story_clusters.count_documents({"origin": "gov"}) == 0


def test_low_confidence_citations_do_not_attach_news():
    db = mongomock.MongoClient().db
    seed(db)
    db.cluster_policy_links.update_one({"cluster_id": "news-1"}, {"$set": {"confidence": 0.6}})
    service(db).run()
    assert db.story_clusters.find_one({"origin": "gov"})["member_cluster_ids"] == []


def test_policy_cycle_only_tracks_documents_and_leaves_clusters_to_the_pipeline():
    db = mongomock.MongoClient().db
    seed(db)
    for result in (run_once(db, gov_clusters=True), run_once(db)):
        # no per-document news groups and no keyword filing of RSS clusters
        assert "groups" not in result and "classified" not in result
    assert db.story_clusters.count_documents({"origin": "gov"}) == 0  # made by the pipeline's gov stage
    assert db.cluster_groups.count_documents({}) == 0
    assert db.cluster_category_map.count_documents({"assigned_by": "policy-worker"}) == 0


def test_documents_that_already_have_a_policy_group_are_not_clustered_twice():
    db = mongomock.MongoClient().db
    seed(db)
    db.cluster_groups.insert_one({"group_id": "grp_1", "group_type": "policy", "policy_document_number": NUMBER,
                                  "status": "materialized"})
    result = service(db).run()
    assert result["documents"] == 0 and result["created"] == 0
    assert db.story_clusters.count_documents({"origin": "gov"}) == 0


# --- the pipeline stage ------------------------------------------------------


def worker(db):
    from pipeline.gov.worker import GovClusterWorker

    return GovClusterWorker(db, discover_interval=0)


def test_pipeline_stage_discovers_changed_documents_and_builds_the_cluster():
    db = mongomock.MongoClient().db
    seed(db)
    first = worker(db).run()
    assert first["discovered"] == 1 and first["completed"] == 1 and first["created"] == 1
    cluster = db.story_clusters.find_one({"origin": "gov"})
    assert cluster and db.cluster_category_map.find_one({"cluster_id": cluster["cluster_id"], "category_id": CATEGORY_ID})
    job = db.gov_cluster_jobs.find_one({"document_number": NUMBER})
    assert job["status"] == "completed"


def test_pipeline_stage_is_quiet_when_nothing_changed_and_wakes_up_on_new_news():
    db = mongomock.MongoClient().db
    seed(db)
    w = worker(db)
    w.run()
    quiet = w.run()
    assert quiet["discovered"] == 0 and quiet["completed"] == 0  # no job, no work

    db.fact_sheets.update_one({"cluster_id": "news-1"}, {"$set": {"revision": 2}})  # the cited news cluster moved on
    again = w.run()
    assert again["discovered"] == 1 and again["completed"] == 1


def test_pipeline_stage_marks_jobs_failed_and_rediscovers_them():
    db = mongomock.MongoClient().db
    seed(db)
    w = worker(db)
    original = w.service.run

    def boom(**kwargs):
        raise RuntimeError("mongo down")

    w.service.run = boom
    failed = w.run()
    assert failed["failed"] == 1
    assert db.gov_cluster_jobs.find_one({"document_number": NUMBER})["status"] == "failed"
    assert db.story_clusters.count_documents({"origin": "gov"}) == 0

    w.service.run = original
    assert w.run()["completed"] == 1  # the failed job is retried (attempts left)


def test_story_pipeline_worker_runs_the_gov_stage_only_when_enabled():
    from pipeline.story_pipeline_worker import StoryPipelineWorker

    db = mongomock.MongoClient().db
    seed(db)
    assert "gov" not in StoryPipelineWorker(db).process_queued_jobs(limit=5)
    processed = StoryPipelineWorker(db, gov_clusters=True).process_queued_jobs(limit=5)
    assert processed["gov"]["completed"] == 1


GARBLED = "xcfursAncNEANr/dc coNc uda Hop UyNqIA QiyHn dMs " * 40


def test_garbled_pdf_text_is_not_quoted_as_facts():
    db = mongomock.MongoClient().db
    seed(db, text=GARBLED, with_news=False)
    result = service(db).run()
    # only the header facts could be built from the document: wait for readable text or news
    assert result["waiting"] == 1 and db.story_clusters.count_documents({"origin": "gov"}) == 0


def test_garbled_text_with_news_builds_from_header_and_news_facts_only():
    db = mongomock.MongoClient().db
    seed(db, text=GARBLED)
    service(db).run()
    sheet = db.fact_sheets.find_one({"cluster_id": {"$regex": "^gov-"}})
    sentences = [f["sentence"] for f in sheet["confirmed_facts"] + sheet["single_source_facts"]]
    assert not any("xcfurs" in s for s in sentences)
    assert any("trợ cấp" in s for s in sentences)


def _news_facts(db, sentences):
    sheet = db.fact_sheets.find_one({"cluster_id": "news-1"})
    db.fact_sheets.update_one({"_id": sheet["_id"]}, {"$set": {"confirmed_facts": [
        {"fact_id": f"f{i}", "sentence": text, "status": "confirmed", "citation_source_item_ids": ["a1"],
         "independent_source_count": 2, "priority": {"score": 0.5, "level": "important", "reasons": []}}
        for i, text in enumerate(sentences)]}})


def _news_in_gov_sheet(db):
    out = db.fact_sheets.find_one({"cluster_id": {"$regex": "^gov-"}})
    return [f for f in out["confirmed_facts"] + out["single_source_facts"] if f.get("basis") == "news"]


def test_off_topic_news_facts_are_kept_as_context_not_dropped():
    db = mongomock.MongoClient().db
    seed(db)
    _news_facts(db, [
        "Một hộ dân ở Bắc Ninh bị phạt vì mở loa kéo quá giờ quy định tối qua.",
        "Nghị định 335/2026/NĐ-CP tăng mức trợ cấp cho người cao tuổi từ tháng 11.",
    ])
    service(db).run()
    news = _news_in_gov_sheet(db)
    assert [f["relevance"] for f in news] == ["policy", "context"]  # policy facts first, nothing dropped


def test_every_on_topic_news_fact_is_kept_with_no_cap():
    db = mongomock.MongoClient().db
    seed(db)
    _news_facts(db, [f"tu{i}a tu{i}b tu{i}c tu{i}d theo Nghị định 335/2026/NĐ-CP" for i in range(30)])
    service(db).run()
    news = _news_in_gov_sheet(db)
    assert len(news) == 30 and all(f["relevance"] == "policy" for f in news)


def test_a_cluster_without_enough_substantive_facts_is_kept_but_not_video_ready():
    db = mongomock.MongoClient().db
    seed(db, text=GARBLED)  # unreadable document text + one on-topic news fact
    _news_facts(db, [f"Ví dụ thực tế số {i} ở địa phương không nhắc văn bản nào {i * 7919}." for i in range(10)])
    service(db).run()
    cluster = db.story_clusters.find_one({"origin": "gov"})
    assert cluster["video_ready"] is False and "cần" in cluster["video_blocker"]

    db2 = mongomock.MongoClient().db
    seed(db2)  # readable text: scope, beneficiaries, amount, effect
    service(db2).run()
    ready = db2.story_clusters.find_one({"origin": "gov"})
    assert ready["video_ready"] is True and ready["video_blocker"] is None