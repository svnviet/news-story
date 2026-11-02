import mongomock
from pipeline.video.story_plan import build_story_plan


def test_story_plan_is_a_lossless_editorial_plan_projection():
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
    assert result["facts"][0] == {
        "fact_id": "fact-1",
        "statement": long_statement,
        "source_ids": ["source-a", "source-b"],
        "certainty": "confirmed",
    }
    assert result["facts"][1]["certainty"] == "probable"
    assert [source["source_id"] for source in result["sources"]] == [
        "source-a",
        "source-b",
    ]
    assert result["sources"][1]["image_urls"] == ["https://example.com/b.jpg"]
    assert "hook" not in result  # framing is vimo-ai's LLM-side decision
    assert "editorial_profile" not in result  # template sets no article_type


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


def test_story_plan_keeps_article_type_and_strips_legacy_section_keys():
    """A plan stored before instruction_type/framing_instruction left the
    contract still has them in narrative_template; they must not reach
    vimo-ai (strict schema, 400 on unknown fields)."""
    db = mongomock.MongoClient().db
    db.source_items.insert_one(
        {"_id": "source-a", "canonical_url": "https://example.com/a", "title_raw": "Nguồn A"}
    )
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
        "narrative_template": {
            "template_id": "extended-news-qa",
            "sections": [
                {
                    "section_id": "q_why",
                    "role": "analysis",
                    "fact_ids": ["fact-1"],
                    "instruction_type": "explainer",
                    "framing_instruction": "x",
                }
            ],
        },
    }

    result = build_story_plan(
        db, {"cluster_id": "cluster-1", "canonical_title": "Tiêu đề"}, plan
    )["story_plan"]

    assert result["editorial_profile"] == {"article_type": "in_depth_feature"}
    assert result["narrative_template"]["sections"] == [
        {"section_id": "q_why", "role": "analysis", "fact_ids": ["fact-1"]}
    ]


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

    assert result["sources"][0]["source_id"] == "manual-image-selection"
    assert result["sources"][0]["image_urls"] == [
        "https://images.pexels.com/1.jpg",
        "https://images.pexels.com/2.jpg",
    ]
    # Real, cited sources still follow -- nothing dropped.
    assert result["sources"][1]["source_id"] == "source-a"
    # Not cited by any fact -- schema-valid (only fact.source_ids entries
    # must resolve to a real source, extra uncited sources are allowed).
    assert all(
        "manual-image-selection" not in fact["source_ids"] for fact in result["facts"]
    )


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

    assert [source["source_id"] for source in result["sources"]] == ["source-a"]


def test_story_plan_carries_narrative_template_when_the_plan_sets_one():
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
        "duration": {"preferred_seconds": 600},
        "sections": [{"section": "main_event", "items": [main_item]}],
        "narrative_template": {
            "template_id": "qna-news-qa",
            "sections": [
                {"section_id": "main_event", "role": "main_event", "fact_ids": ["fact-1"]}
            ],
        },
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

    assert result["narrative_template"] == plan["narrative_template"]


def test_story_plan_omits_narrative_template_when_the_plan_does_not_set_one():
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

    assert "narrative_template" not in result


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
