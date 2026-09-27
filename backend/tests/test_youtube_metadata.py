from pipeline.video.youtube_metadata import _tag_join_cost, build_youtube_metadata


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


def test_tag_length_cap_is_measured_in_utf8_bytes_not_characters():
    """Regression for the 2026-09-15 incident: a real cluster's 28
    Vietnamese diacritic-heavy tags measured well under the 450-character
    safety margin by len(tag) alone, but came out to 643 UTF-8 bytes --
    over YouTube's real ~500-byte cap on the combined tags property --
    and every upload for that cluster was rejected outright with a generic
    400 "invalid video keywords" error. Diacritics are 2-3 bytes each in
    UTF-8, so byte length must be what's capped, not character count."""
    diacritic_heavy_tags = [
        "hội nghị Trung ương",
        "Trụ sở Trung ương Đảng",
        "lý luận Đảng",
        "đổi mới tư duy",
        "kinh tế tư nhân",
        "phạm vi điều chỉnh",
        "kinh tế hợp pháp",
        "nhóm đảng viên",
        "giới hạn kinh doanh",
        "nghĩa vụ thuế",
        "an toàn lao động",
        "trách nhiệm xã hội",
        "quyền lợi người lao động",
        "nguồn gốc tài sản",
        "đối xử lao động",
        "tiềm lực quốc gia",
        "đội ngũ doanh nhân",
        "bản lĩnh chính trị",
        "kinh doanh trung thực",
        "rủi ro nghiên cứu",
        "phân biệt vụ lợi",
    ]

    _, tags = build_youtube_metadata(_job(), trend_keywords=diacritic_heavy_tags)

    total_cost = sum(_tag_join_cost(tag) for tag in tags)
    assert total_cost <= 450
    # The old character-counting bug would have let all of these through.
    assert len(tags) < len(diacritic_heavy_tags) + 2  # +2 for category/scene keyword


def test_tag_length_cap_accounts_for_quoting_overhead_on_multi_word_tags():
    """YouTube wraps any tag containing whitespace in quotes when it
    comma-joins the tags property (otherwise the space would read as a
    delimiter between two separate tags) -- those 2 quote bytes count
    against the ~500-byte cap same as the tag's own bytes, so a run of
    multi-word tags must be capped tighter than single-word tags of the
    same total character count."""
    single_word = "x" * 20
    multi_word = "y" * 9 + " " + "y" * 10  # same length as single_word, one space

    assert _tag_join_cost(multi_word) == _tag_join_cost(single_word) + 2

    # Distinct (deduping collapses repeats before length even matters) and
    # each over the 30-char per-tag cap, so every one costs the max: 30
    # bytes + 2 quotes + 1 comma = 33. 20 of them is 660 bytes uncapped,
    # well past the 450 safety margin, so the cap must kick in before all
    # 20 fit.
    distinct_multi_word_tags = [
        f"unique tag {i} " + "x" * 20 for i in range(20)  # index within the
        # first 30 chars (build_youtube_metadata truncates each tag there)
        # so distinct tags stay distinct after truncation instead of all
        # colliding on an identical prefix and deduping to one.
    ]
    _, tags = build_youtube_metadata(_job(), trend_keywords=distinct_multi_word_tags)

    total_cost = sum(_tag_join_cost(tag) for tag in tags)
    assert total_cost <= 450
    assert len(tags) < len(distinct_multi_word_tags) + 2  # +2 for category/scene keyword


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


def test_video_title_for_prefers_vimo_ais_seo_title():
    from pipeline.video.youtube_metadata import video_title_for

    cluster = {"canonical_title": "Nguyên văn tiêu đề báo gốc"}
    job = {"script_snapshot": {"video_title": "Đà Nẵng mưa lớn diện rộng, cảnh báo lốc xoáy"}}

    assert video_title_for(cluster, job) == "Đà Nẵng mưa lớn diện rộng, cảnh báo lốc xoáy"


def test_video_title_for_falls_back_to_canonical_title():
    from pipeline.video.youtube_metadata import video_title_for

    cluster = {"canonical_title": "Nguyên văn tiêu đề báo gốc"}

    assert video_title_for(cluster, {}) == "Nguyên văn tiêu đề báo gốc"
    assert video_title_for(cluster, {"script_snapshot": {}}) == "Nguyên văn tiêu đề báo gốc"
    assert video_title_for({}, {}) == "Untitled"


def test_video_title_for_truncates_to_youtube_limit():
    from pipeline.video.youtube_metadata import video_title_for

    long_title = "X" * 150
    job = {"script_snapshot": {"video_title": long_title}}

    assert len(video_title_for({}, job)) == 100


def test_refresh_thumbnail_from_script_stores_the_late_arriving_fields():
    from unittest.mock import Mock

    from pipeline.video.youtube_metadata import refresh_thumbnail_from_script

    vimo_client = Mock()
    vimo_client.get_script.return_value = {
        "scenes": [],
        "thumbnail_text": "Mưa lớn diện rộng",
        "thumbnail_image_id": "src-1:0",
        "thumbnail_image_url": "https://im.example/late.jpg",
    }
    jobs = Mock()

    refresh_thumbnail_from_script(vimo_client, jobs, "cluster-1", "project-1", "video-1")

    vimo_client.get_script.assert_called_once_with("project-1")
    jobs.record_script.assert_called_once_with(
        "cluster-1", vimo_client.get_script.return_value, "video-1"
    )


def test_refresh_thumbnail_from_script_does_not_clobber_a_good_snapshot_with_an_all_null_one():
    from unittest.mock import Mock

    from pipeline.video.youtube_metadata import refresh_thumbnail_from_script

    vimo_client = Mock()
    vimo_client.get_script.return_value = {
        "scenes": [],
        "thumbnail_text": None,
        "thumbnail_image_id": None,
        "thumbnail_image_url": None,
    }
    jobs = Mock()

    refresh_thumbnail_from_script(vimo_client, jobs, "cluster-1", "project-1", "video-1")

    jobs.record_script.assert_not_called()


def test_refresh_thumbnail_from_script_ignores_a_missing_script():
    from unittest.mock import Mock

    from pipeline.video.youtube_metadata import refresh_thumbnail_from_script

    vimo_client = Mock()
    vimo_client.get_script.return_value = None
    jobs = Mock()

    refresh_thumbnail_from_script(vimo_client, jobs, "cluster-1", "project-1", "video-1")

    jobs.record_script.assert_not_called()


def test_refresh_thumbnail_from_script_swallows_a_get_script_failure():
    from unittest.mock import Mock

    from pipeline.video.youtube_metadata import refresh_thumbnail_from_script

    vimo_client = Mock()
    vimo_client.get_script.side_effect = Exception("404 project not found")
    jobs = Mock()

    # Must not raise -- a retried render-assemble's project id was never the
    # one SCRIPT_GENERATION ran on, and 404ing here must not fail the whole
    # COMPLETED transition.
    refresh_thumbnail_from_script(vimo_client, jobs, "cluster-1", "project-1", "video-1")

    jobs.record_script.assert_not_called()
