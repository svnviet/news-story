import mongomock
from pipeline.video.story_plan import build_story_plan


def test_story_plan_is_a_lossless_editorial_plan_projection(monkeypatch):
    # the default payload, whatever this host's SI_STORY_PLAN_IMAGE_CAPTIONS says
    monkeypatch.setattr("pipeline.video.story_plan.STORY_PLAN_IMAGE_CAPTIONS", False)
    db = mongomock.MongoClient().db
    db.source_items.insert_many(
        [
            {
                "_id": "source-a",
                "canonical_url": "https://example.com/a",
                "title_raw": "Nguồn A",
            },
            {
                "_id": "source-b",
                "canonical_url": "https://example.com/b",
                "title_raw": "Nguồn B",
            },
        ]
    )
    db.cluster_images.insert_one(
        {
            "cluster_id": "cluster-1",
            "source_item_id": "source-b",
            "position": 1,
            "image_url": "https://example.com/b.jpg",
        }
    )
    long_statement = "  " + "Nội dung nguyên bản " * 20 + "  "
    main_item = {
        "fact_id": "fact-1",
        "sentence_raw": long_statement,
        "certainty": "corroborated",
        "source_ids": ["source-a", "source-b"],
    }
    plan = {
        "fact_sheet_revision": 7,
        "category_id": "phap-luat",
        "duration": {"preferred_seconds": 60, "recommended_seconds": 73},
        "sections": [
            {
                "section": "hook",
                "instruction": "Nêu ngay diễn biến chính",
                "items": [dict(main_item)],
            },
            {"section": "main_event", "items": [main_item]},
            {
                "section": "timeline",
                "items": [
                    {
                        "fact_id": None,
                        "sentence_raw": "17-8: Sự kiện diễn ra",
                        "certainty": "single_source",
                        "source_ids": ["source-b"],
                    }
                ],
            },
            {
                "section": "unknown",
                "items": [
                    {
                        "fact_id": "unknown-1",
                        "sentence_raw": "Chi tiết nào chưa rõ?",
                        "certainty": "uncertain",
                        "source_ids": ["source-a"],
                    }
                ],
            },
            # Closing references the same selected uncertainty, so it is not
            # duplicated in the transport contract.
            {
                "section": "closing",
                "items": [
                    {
                        "fact_id": "unknown-1",
                        "sentence_raw": "Chi tiết nào chưa rõ?",
                        "certainty": "uncertain",
                        "source_ids": ["source-a"],
                    }
                ],
            },
        ],
    }

    result = build_story_plan(
        db,
        {
            "cluster_id": "cluster-1",
            "canonical_title": "Tiêu đề",
            "category_id": "phap-luat",
        },
        plan,
    )["story_plan"]

    assert result["story_plan_version"] == 7
    assert result["target_duration_seconds"] == 73
    assert [fact["fact_id"] for fact in result["facts"]] == [
        "fact-1",
        "timeline_01",
        "unknown-1",
    ]
    assert [fact["fact_type"] for fact in result["facts"]] == [
        "main_event",
        "timeline",
        "unknown",
    ]
    assert result["facts"][0] == {
        "fact_id": "fact-1",
        "fact_type": "main_event",
        "statement": long_statement,
        "certainty": "confirmed",
    }
    assert result["facts"][1]["certainty"] == "probable"
    # Only sources that actually have images are sent.
    assert result["image_sources"] == [
        {"source_id": "source-b", "image_urls": ["https://example.com/b.jpg"]}
    ]
    assert "hook" not in result  # framing is vimo-ai's LLM-side decision


def test_story_plan_never_sends_hook_even_with_empty_instruction():
    db = mongomock.MongoClient().db
    db.source_items.insert_one(
        {
            "_id": "source-a",
            "canonical_url": "https://example.com/a",
            "title_raw": "Nguồn A",
        }
    )
    main_item = {
        "fact_id": "fact-1",
        "sentence_raw": "Nội dung",
        "certainty": "corroborated",
        "source_ids": ["source-a"],
    }
    plan = {
        "fact_sheet_revision": 1,
        "duration": {"preferred_seconds": 30},
        "sections": [
            {"section": "hook", "instruction": "", "items": [dict(main_item)]},
            {"section": "main_event", "items": [main_item]},
        ],
    }

    result = build_story_plan(
        db,
        {
            "cluster_id": "cluster-1",
            "canonical_title": "Tiêu đề",
            "category_id": "phap-luat",
        },
        plan,
    )["story_plan"]

    assert "hook" not in result


def test_story_plan_sends_only_the_v2_keys():
    db = mongomock.MongoClient().db
    main_item = {
        "fact_id": "fact-1",
        "sentence_raw": "Nội dung",
        "certainty": "corroborated",
        "source_ids": ["source-a"],
    }
    plan = {
        "fact_sheet_revision": 1,
        "duration": {"recommended_seconds": 30},
        "article_type": "in_depth_feature",
        "sections": [{"section": "main_event", "items": [main_item]}],
        "narrative_template": {"template_id": "x", "sections": []},
    }

    result = build_story_plan(
        db, {"cluster_id": "cluster-1", "canonical_title": "Tiêu đề"}, plan
    )["story_plan"]

    assert set(result) == {
        "story_plan_id",
        "story_plan_version",
        "language",
        "category",
        "headline",
        "target_duration_seconds",
        "facts",
        "image_sources",
    }
    assert set(result["facts"][0]) == {"fact_id", "fact_type", "statement", "certainty"}


def _target(duration):
    plan = {
        "fact_sheet_revision": 1,
        "duration": duration,
        "sections": [
            {
                "section": "main_event",
                "items": [
                    {
                        "fact_id": "fact-1",
                        "sentence_raw": "Nội dung",
                        "certainty": "corroborated",
                        "source_ids": [],
                    }
                ],
            }
        ],
    }
    return build_story_plan(
        mongomock.MongoClient().db,
        {"cluster_id": "c", "canonical_title": "Tiêu đề"},
        plan,
    )["story_plan"]["target_duration_seconds"]


def test_enforced_duration_clamps_the_target_into_the_template_window():
    window = {"enforce": True, "min_seconds": 40, "max_seconds": 50}

    assert _target({**window, "recommended_seconds": 25}) == 40
    assert _target({**window, "recommended_seconds": 45}) == 45
    assert _target({**window, "recommended_seconds": 90}) == 50


def test_unenforced_duration_keeps_the_estimate():
    assert _target({"min_seconds": 40, "max_seconds": 50, "recommended_seconds": 90}) == 90


def test_story_plan_prepends_manual_image_urls_as_an_uncited_source():
    db = mongomock.MongoClient().db
    db.source_items.insert_one(
        {
            "_id": "source-a",
            "canonical_url": "https://example.com/a",
            "title_raw": "Nguồn A",
        }
    )
    main_item = {
        "fact_id": "fact-1",
        "sentence_raw": "Nội dung",
        "certainty": "corroborated",
        "source_ids": ["source-a"],
    }
    plan = {
        "fact_sheet_revision": 1,
        "duration": {"preferred_seconds": 30},
        "sections": [
            {"section": "hook", "instruction": "", "items": [dict(main_item)]},
            {"section": "main_event", "items": [main_item]},
        ],
    }

    result = build_story_plan(
        db,
        {
            "cluster_id": "cluster-1",
            "canonical_title": "Tiêu đề",
            "category_id": "phap-luat",
        },
        plan,
        ["https://images.pexels.com/1.jpg", "https://images.pexels.com/2.jpg"],
    )["story_plan"]

    assert result["image_sources"] == [
        {
            "source_id": "manual-image-selection",
            "image_urls": [
                "https://images.pexels.com/1.jpg",
                "https://images.pexels.com/2.jpg",
            ],
        }
    ]


def test_story_plan_omits_manual_image_source_when_none_saved():
    db = mongomock.MongoClient().db
    db.source_items.insert_one(
        {
            "_id": "source-a",
            "canonical_url": "https://example.com/a",
            "title_raw": "Nguồn A",
        }
    )
    main_item = {
        "fact_id": "fact-1",
        "sentence_raw": "Nội dung",
        "certainty": "corroborated",
        "source_ids": ["source-a"],
    }
    plan = {
        "fact_sheet_revision": 1,
        "duration": {"preferred_seconds": 30},
        "sections": [{"section": "main_event", "items": [main_item]}],
    }

    result = build_story_plan(
        db,
        {
            "cluster_id": "cluster-1",
            "canonical_title": "Tiêu đề",
            "category_id": "phap-luat",
        },
        plan,
    )["story_plan"]

    assert result["image_sources"] == []


def test_story_plan_labels_questions_and_answers_by_section():
    db = mongomock.MongoClient().db

    def item(fact_id, text):
        return {
            "fact_id": fact_id,
            "sentence_raw": text,
            "certainty": "corroborated",
            "source_ids": ["source-a"],
        }

    plan = {
        "fact_sheet_revision": 1,
        "duration": {"preferred_seconds": 600},
        "sections": [
            {"section": "main_event", "items": [item("f1", "Sự kiện chính.")]},
            {"section": "qa_question", "items": [item("q_why_prompt", "Vì sao?")]},
            {"section": "q_why", "items": [item("f2", "Vì lý do A.")]},
        ],
    }

    result = build_story_plan(
        db, {"cluster_id": "cluster-1", "canonical_title": "Tiêu đề"}, plan
    )["story_plan"]

    assert [(f["fact_id"], f["fact_type"]) for f in result["facts"]] == [
        ("f1", "main_event"),
        ("q_why_prompt", "question"),
        ("f2", "key_detail"),
    ]


def test_story_plan_rejects_missing_editorial_plan_instead_of_inventing_a_fact():
    db = mongomock.MongoClient().db

    try:
        build_story_plan(
            db, {"cluster_id": "cluster-1", "canonical_title": "Tiêu đề"}, None
        )
    except ValueError as exc:
        assert "Editorial Plan is required" in str(exc)
    else:
        raise AssertionError("Expected missing Editorial Plan to be rejected")


def test_headline_over_vimos_limit_is_shortened_not_rejected():
    """Policy clusters are titled after a legal document (200+ chars).
    Rejecting them made auto-publish skip every one, so the policy channel
    almost never published."""
    db = mongomock.MongoClient().db
    db.source_items.insert_one(
        {"_id": "source-a", "canonical_url": "https://example.com/a", "title_raw": "A"}
    )
    title = (
        "Sửa đổi, bổ sung một số điều của Nghị định số 112/2017/NĐ-CP ngày 06 "
        "tháng 10 năm 2017 của Chính phủ quy định về quản lý, sử dụng và khai "
        "thác tài sản kết cấu hạ tầng đường thủy nội địa và đường bộ"
    )
    assert len(title) > 160
    item = {
        "fact_id": "fact-1",
        "sentence_raw": "Nội dung",
        "certainty": "corroborated",
        "source_ids": ["source-a"],
    }
    plan = {
        "duration": {"preferred_seconds": 40, "recommended_seconds": 45},
        "sections": [{"section": "main_event", "items": [item]}],
    }

    result = build_story_plan(db, {"cluster_id": "c1", "canonical_title": title}, plan)

    headline = result["story_plan"]["headline"]
    assert len(headline) <= 160
    assert title.startswith(headline.rstrip("…"))
    assert headline.endswith("…")
