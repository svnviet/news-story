from pipeline.video.youtube_metadata import build_youtube_metadata


def _job(**overrides):
    job = {
        "story_plan_preview": {
            "story_plan": {
                "category": "phap-luat",
                "sources": [{"article_url": "https://example.test/bai-viet"}],
            }
        },
        "script_snapshot": {
            "scenes": [
                {"headline": "Một tiêu đề", "visual_intent": {"keywords": ["ha-noi"]}},
            ]
        },
    }
    job.update(overrides)
    return job


def test_description_has_no_cta_line_when_no_link_given():
    description, _ = build_youtube_metadata(_job())

    assert "Đọc chi tiết trên Tin360" not in description


def test_description_places_cta_line_before_hashtag_footer():
    description, _ = build_youtube_metadata(_job(), cta_link="https://lnkfl.sbs/abc123")

    cta_index = description.index("Đọc chi tiết trên Tin360: https://lnkfl.sbs/abc123")
    hashtag_index = description.index("#Shorts")
    assert cta_index < hashtag_index


def test_description_excludes_external_source_links():
    description, _ = build_youtube_metadata(_job(), cta_link="https://lnkfl.sbs/abc123")

    assert "example.test" not in description
    assert "Nguồn" not in description


def test_trend_keywords_are_appended_to_platform_tags_without_replacing_script_keywords():
    _, tags = build_youtube_metadata(
        _job(), trend_keywords=["cao tốc Long Thành", "ha-noi"]
    )

    assert tags[:2] == ["phap-luat", "ha-noi"]
    assert "cao tốc Long Thành" in tags
    assert tags.count("ha-noi") == 1


def test_article_and_trend_keywords_are_both_uploaded_without_duplicates():
    _, tags = build_youtube_metadata(
        _job(),
        article_keywords=["VinFuture", "trí tuệ nhân tạo"],
        trend_keywords=["TIME100 AI", "VinFuture"],
    )

    assert "VinFuture" in tags
    assert "trí tuệ nhân tạo" in tags
    assert "TIME100 AI" in tags
    assert tags.count("VinFuture") == 1
