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

    # The fixture's only external link is the source article's own URL
    # (see _job() above) -- it must never leak into the description. The
    # fixed sourcing disclaimer legitimately uses the word "Nguồn" itself
    # (see _DISCLAIMER), so that word alone is no longer a useful signal.
    assert "example.test" not in description


def test_hashtags_include_shorts_when_resolution_is_unset():
    # short-news (and any template without its own `resolution:` block)
    # falls back to vimo-ai's vertical default -- #Shorts is correct there.
    description, _ = build_youtube_metadata(_job())

    assert "#Shorts" in description


def test_hashtags_omit_shorts_for_a_landscape_long_form_render():
    # long-news/extended-news request an explicit 1920x1080 frame --
    # tagging that upload #Shorts got it auto-classified as a Short despite
    # being minutes long (confirmed live 2026-10-04).
    job = _job()
    job["story_plan_preview"]["resolution"] = {"width": 1920, "height": 1080}

    description, _ = build_youtube_metadata(job)

    assert "#Shorts" not in description
    assert "#tin360" in description


def test_hashtags_include_shorts_for_a_square_or_vertical_resolution():
    job = _job()
    job["story_plan_preview"]["resolution"] = {"width": 1080, "height": 1080}

    description, _ = build_youtube_metadata(job)

    assert "#Shorts" in description


def test_trend_keywords_are_tags_and_not_duplicated_by_scene_keywords():
    _, tags = build_youtube_metadata(
        _job(), trend_keywords=["cao tốc Long Thành", "ha-noi"]
    )

    assert tags[0] == "cao tốc Long Thành"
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


def test_description_opens_with_video_titles_intro_line():
    job = _job(script_snapshot={
        "scenes": [{"headline": "Một tiêu đề", "visual_intent": {"keywords": ["ha-noi"]}}],
        "video_title": "Hà Nội tăng phụ cấp công vụ lên 55%",
    })

    description, _ = build_youtube_metadata(job)

    assert description.startswith("Hà Nội tăng phụ cấp công vụ lên 55%\n\n")


def test_description_intro_falls_back_to_the_first_scene_headline_without_a_video_title():
    description, _ = build_youtube_metadata(_job())

    assert description.startswith("Một tiêu đề\n\n")


def test_description_includes_the_fixed_channel_blurb_and_disclaimer():
    description, _ = build_youtube_metadata(_job())

    assert "Đăng ký Tin360" in description
    assert "Nguồn thông tin" in description
    assert "công nghệ AI" in description


def test_description_includes_estimated_timestamps_for_three_or_more_scenes():
    job = _job(script_snapshot={
        "scenes": [
            {"headline": "Mở đầu", "target_duration_seconds": 10},
            {"headline": "Diễn biến chính", "target_duration_seconds": 20},
            {"headline": "Kết luận", "target_duration_seconds": 15},
        ]
    })

    description, _ = build_youtube_metadata(job)

    assert "0:00 Mở đầu" in description
    assert "0:10 Diễn biến chính" in description
    assert "0:30 Kết luận" in description


def test_description_omits_timestamps_for_fewer_than_three_scenes():
    job = _job(script_snapshot={
        "scenes": [
            {"headline": "Mở đầu", "target_duration_seconds": 10},
            {"headline": "Kết luận", "target_duration_seconds": 15},
        ]
    })

    description, _ = build_youtube_metadata(job)

    assert "0:00 Mở đầu" not in description


def test_merge_scene_timing_writes_real_start_end_ms_onto_matching_scenes():
    from unittest.mock import Mock

    from pipeline.video.youtube_metadata import merge_scene_timing

    jobs = Mock()
    script_snapshot = {
        "scenes": [
            {"scene_id": "scene_01", "headline": "Mở đầu"},
            {"scene_id": "scene_02", "headline": "Diễn biến"},
        ]
    }
    output = {
        "scenes": [
            {"scene_id": "scene_01", "start_ms": 2000, "end_ms": 10952},
            {"scene_id": "scene_02", "start_ms": 10952, "end_ms": 25880},
        ]
    }

    merge_scene_timing(jobs, "cluster-1", "video-1", script_snapshot, output)

    assert script_snapshot["scenes"][0]["start_ms"] == 2000
    assert script_snapshot["scenes"][0]["end_ms"] == 10952
    assert script_snapshot["scenes"][1]["start_ms"] == 10952
    assert script_snapshot["scenes"][1]["end_ms"] == 25880
    jobs.record_script.assert_called_once_with("cluster-1", script_snapshot, "video-1")


def test_merge_scene_timing_is_a_no_op_without_an_output_scenes_field():
    """Older/in-flight vimo-ai builds may still omit output["scenes"]
    entirely -- must leave the snapshot untouched rather than error, so
    _build_timestamps falls back to the target_duration_seconds estimate."""
    from unittest.mock import Mock

    from pipeline.video.youtube_metadata import merge_scene_timing

    jobs = Mock()
    script_snapshot = {"scenes": [{"scene_id": "scene_01", "headline": "Mở đầu"}]}

    merge_scene_timing(jobs, "cluster-1", "video-1", script_snapshot, {"durationMs": 15000})

    assert "start_ms" not in script_snapshot["scenes"][0]
    jobs.record_script.assert_not_called()


def test_merge_scene_timing_skips_the_write_when_nothing_actually_changed():
    from unittest.mock import Mock

    from pipeline.video.youtube_metadata import merge_scene_timing

    jobs = Mock()
    script_snapshot = {
        "scenes": [{"scene_id": "scene_01", "headline": "Mở đầu", "start_ms": 0, "end_ms": 5000}]
    }
    output = {"scenes": [{"scene_id": "scene_01", "start_ms": 0, "end_ms": 5000}]}

    merge_scene_timing(jobs, "cluster-1", "video-1", script_snapshot, output)

    jobs.record_script.assert_not_called()


def test_timestamps_use_real_scene_timing_and_merge_short_scenes_into_the_preceding_chapter():
    """Grounded in a real vimo-ai GET :id/output response (cluster
    670333ec-4b8b-44df-98cd-09736b297aaf, 2026-10-04): 11 scenes, several
    under the 10s chapter minimum (scene_01 8.95s, scene_03 7.56s, scene_05
    8.38s, scene_09 12.77s -- no, kept -- scene_11 5.57s). Short ones must
    fold into whichever chapter is still open instead of getting their own
    marker, and the first marker must read 0:00 even though the real first
    scene starts at 2s (thumbnail lead-in frame offset)."""
    job = _job(script_snapshot={
        "scenes": [
            {"scene_id": "scene_01", "headline": "Tăng phụ cấp công vụ cấp xã lên 55%", "start_ms": 2000, "end_ms": 10952},
            {"scene_id": "scene_02", "headline": "Ban hành Nghị định 381/2026/NĐ-CP", "start_ms": 10952, "end_ms": 25880},
            {"scene_id": "scene_03", "headline": "Chủ trương được thông qua trước đó", "start_ms": 25880, "end_ms": 33440},
            {"scene_id": "scene_04", "headline": "Áp dụng từ 1/7 và truy lĩnh chênh lệch", "start_ms": 33440, "end_ms": 44984},
            {"scene_id": "scene_05", "headline": "Căn cứ tính phụ cấp công vụ", "start_ms": 44984, "end_ms": 53360},
            {"scene_id": "scene_06", "headline": "Hệ số phụ cấp chức vụ tại Hà Nội, TP.HCM", "start_ms": 53360, "end_ms": 66512},
            {"scene_id": "scene_07", "headline": "Phân loại đối tượng hưởng phụ cấp", "start_ms": 66512, "end_ms": 77888},
            {"scene_id": "scene_08", "headline": "Phương thức chi trả và nguồn kinh phí", "start_ms": 77888, "end_ms": 87656},
            {"scene_id": "scene_09", "headline": "Các thời gian không được tính hưởng", "start_ms": 87656, "end_ms": 100424},
            {"scene_id": "scene_10", "headline": "Thay thế quy định cũ và bối cảnh lương cơ sở", "start_ms": 100424, "end_ms": 116432},
            {"scene_id": "scene_11", "headline": "Trách nhiệm triển khai của Bộ Nội vụ", "start_ms": 116432, "end_ms": 122000},
        ]
    })

    description, _ = build_youtube_metadata(job)

    assert "0:00 Tăng phụ cấp công vụ cấp xã lên 55%" in description
    assert "0:10 Ban hành Nghị định 381/2026/NĐ-CP" in description
    assert "0:25 Chủ trương được thông qua trước đó" in description
    # scene_04, scene_06 and scene_09 each only clear the 10s threshold once
    # merged with the chapter still open before them -- their headline must
    # still appear once (the bullet list), but never with its own timestamp
    # prefix, i.e. exactly once total, not twice.
    assert description.count("Áp dụng từ 1/7 và truy lĩnh chênh lệch") == 1
    assert "0:44 Căn cứ tính phụ cấp công vụ" in description
    assert description.count("Hệ số phụ cấp chức vụ tại Hà Nội, TP.HCM") == 1
    assert "1:06 Phân loại đối tượng hưởng phụ cấp" in description
    assert "1:17 Phương thức chi trả và nguồn kinh phí" in description
    assert description.count("Các thời gian không được tính hưởng") == 1
    assert "1:40 Thay thế quy định cũ và bối cảnh lương cơ sở" in description
    assert "1:56 Trách nhiệm triển khai của Bộ Nội vụ" in description


def test_normalize_seo_overrides_keeps_only_set_fields_and_dedupes_tags():
    from pipeline.video.youtube_metadata import normalize_seo_overrides

    assert normalize_seo_overrides() == {}
    result = normalize_seo_overrides(title=" Hi ", tags=["a", "A", " ", "b"])
    assert result == {"title": "Hi", "tags": ["a", "b"]}


def test_normalize_seo_overrides_rejects_invalid_values():
    import pytest
    from pipeline.video.youtube_metadata import normalize_seo_overrides

    with pytest.raises(ValueError):
        normalize_seo_overrides(title="  ")
    with pytest.raises(ValueError):
        normalize_seo_overrides(title="x" * 101)
    with pytest.raises(ValueError):
        normalize_seo_overrides(tags=["tag%03d" % i for i in range(100)])


def test_apply_seo_overrides_falls_back_to_auto_values():
    from pipeline.video.youtube_metadata import apply_seo_overrides

    assert apply_seo_overrides("t", "d", ["x"], None) == ("t", "d", ["x"])
    assert apply_seo_overrides("t", "d", ["x"], {"title": "T2"}) == ("T2", "d", ["x"])


def test_category_slug_is_neither_a_tag_nor_a_hashtag():
    description, tags = build_youtube_metadata(_job(), article_keywords=["VinFuture"])

    assert "phap-luat" not in tags
    assert "#phapluat" not in description


def test_scene_keywords_drop_english_filler_but_keep_proper_nouns_and_numbers():
    job = _job()
    job["script_snapshot"]["scenes"][0]["visual_intent"]["keywords"] = [
        "rain", "meter", "Agribank", "2030", "USD", "mưa lớn",
    ]

    _, tags = build_youtube_metadata(job)

    assert "rain" not in tags and "meter" not in tags
    assert {"Agribank", "2030", "USD", "mưa lớn"} <= set(tags)


def test_tags_are_capped_and_the_main_entity_gets_an_unaccented_twin():
    keywords = ["Đào Hồng Lan", "lãi suất"] + [f"từ khóa {i}" for i in range(10)]

    _, tags = build_youtube_metadata(_job(), trend_keywords=keywords)

    assert len(tags) <= 8
    assert tags[0] == "Đào Hồng Lan"
    assert "Dao Hong Lan" in tags and "lai suat" in tags


def test_overlong_keyword_is_skipped_not_cut_into_a_junk_tag():
    joined = "2 tỷ USD năm 2030 mục tiêu kinh tế Quốc Tế"

    _, tags = build_youtube_metadata(_job(), article_keywords=[joined, "kinh tế"])

    assert tags[0] == "kinh tế"
    assert not any(tag.startswith("2 tỷ USD") for tag in tags)


def test_hashtags_lead_with_topics_then_brand_then_shorts():
    description, _ = build_youtube_metadata(
        _job(), trend_keywords=["VinFuture", "trí tuệ nhân tạo", "TIME100"]
    )

    footer = [line for line in description.split("\n") if line.startswith("#")][0]
    assert footer == "#VinFuture #trítuệnhântạo #TIME100 #tin360 #Shorts"


def test_oversize_description_drops_chapters_then_bullets_but_keeps_the_footer():
    from pipeline.video.youtube_metadata import _CHANNEL_BLURB, _DISCLAIMER

    job = _job()
    job["script_snapshot"]["scenes"] = [
        {"headline": f"Tiêu đề {i} " + "x" * 400, "target_duration_seconds": 30}
        for i in range(20)
    ]

    description, _ = build_youtube_metadata(job)

    assert len(description) <= 4900
    assert description.endswith(_DISCLAIMER)
    assert _CHANNEL_BLURB in description
    assert "Tiêu đề 0" in description


_NOISY_ENTITIES = {
    "people": ["Tòa", "Nguyễn Thị Xuyến", "TAND"],
    "organizations": ["Cơ quan", "Trung ương Đảng", "Đảng", "UBND"],
    "locations": ["Lâm Đồng", "Hà"],
}


def test_entities_lead_the_tags_and_generic_single_words_are_dropped():
    _, tags = build_youtube_metadata(_job(), entities=_NOISY_ENTITIES)

    assert tags[:5] == ["Nguyễn Thị Xuyến", "TAND", "Trung ương Đảng", "UBND", "Lâm Đồng"]
    for noise in ("Tòa", "Cơ quan", "Đảng", "Hà"):
        assert noise not in tags


def test_article_keywords_are_a_filtered_last_resort_and_never_hashtags():
    fragments = ["Đồng", "Lợi 5", "Ở Ninh", "Gần 1", "Số", "Ba", "Thuốc Giả"]

    description, tags = build_youtube_metadata(
        _job(), article_keywords=fragments + ["Mô Cầu", "Kiểm Soát", "Liên Cầu", "Chùm Ca"]
    )

    assert tags[:3] == ["Thuốc Giả", "Mô Cầu", "Kiểm Soát"]  # topped up to 3, then stop
    assert not {"Đồng", "Lợi 5", "Ở Ninh", "Gần 1", "Số", "Ba"} & set(tags)
    assert "Liên Cầu" not in tags
    footer = [line for line in description.split("\n") if line.startswith("#")][0]
    assert footer == "#tin360 #Shorts"


def test_article_keywords_do_not_pad_out_tags_when_entities_and_scenes_are_enough():
    _, tags = build_youtube_metadata(
        _job(),
        entities=_NOISY_ENTITIES,
        article_keywords=["Thuốc Giả", "Mô Cầu"],
    )

    assert "Thuốc Giả" not in tags and "Mô Cầu" not in tags


def test_entity_names_with_a_glued_extra_word_or_cut_abbreviation_are_dropped():
    from pipeline.video.youtube_metadata import _entity_tags

    tags = _entity_tags(
        {
            "organizations": ["Bệnh viện Bạch Mai Tài", "Bệnh viện Bạch Mai", "Công an TP"],
            "locations": ["Hà Nội"],
        }
    )

    assert tags == ["Bệnh viện Bạch Mai", "Hà Nội"]


def test_channel_blurb_links_the_destination_channel_handle():
    from pipeline.video.youtube_metadata import DEFAULT_CHANNEL_HANDLE, build_youtube_metadata, channel_blurb

    assert "youtube.com/@tin360-chinh-sach" in channel_blurb("@tin360-chinh-sach")
    for fallback in (None, "", "tintuc247p", "@", "@a b"):
        assert f"youtube.com/{DEFAULT_CHANNEL_HANDLE}" in channel_blurb(fallback)
    description, _ = build_youtube_metadata({"script_snapshot": {"scenes": []}}, channel_id="@tin360-chinh-sach")
    assert "youtube.com/@tin360-chinh-sach" in description
    assert "@tin-360-pr" not in description
