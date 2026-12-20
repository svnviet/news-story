"""pipeline/football_publish/metadata.py: sports description/tags in the cluster-upload shape."""

from pipeline.football_publish.metadata import build_description, build_tags
from pipeline.video.youtube_metadata import MAX_TAGS_COST, _tag_join_cost

SPORTS = (
    "Tiêu đề\n\nNội dung trận đấu.\n\n⚽ A - B | Premier League | 13/12/2026\n\n"
    "#A #B #PremierLeague #Shorts"
)


def test_brand_hashtag_goes_before_shorts_and_the_footer_follows():
    text = build_description(SPORTS, "@tin360tt")
    assert "#A #B #PremierLeague #tin360 #Shorts" in text
    body, _, footer = text.partition("#tin360 #Shorts")
    assert body.startswith("Tiêu đề\n\nNội dung trận đấu.\n\n⚽ A - B")
    assert "https://www.youtube.com/@tin360tt" in footer
    assert "Giọng đọc và dựng video: thực hiện bằng công nghệ AI." in footer
    assert "văn bản pháp luật" not in footer  # football's own sourcing line


def test_description_without_hashtags_gets_a_brand_line():
    text = build_description("Chỉ có nội dung.", None)
    assert "\n\n#tin360\n\n" in text and "@tin-360-pr" in text


def test_existing_brand_hashtag_is_not_duplicated():
    assert build_description("x\n\n#a #tin360 #Shorts").count("#tin360") == 1


def test_overlong_body_is_cut_by_paragraph_and_footer_stays():
    body = "\n\n".join(f"Đoạn {i}. " + "chữ " * 400 for i in range(6))
    text = build_description(body + "\n\n#a #Shorts", "@c")
    assert len(text) <= 4900
    assert text.endswith("chính sách YouTube.") and "#tin360 #Shorts" in text


def test_tags_drop_shorts_duplicates_overlong_and_stay_under_the_cap():
    tags = build_tags(["Shorts", "A", "a", "x" * 31, "bóng đá"] + [f"tag số {i}" for i in range(80)])
    assert tags[:2] == ["A", "bóng đá"]
    assert not any(t.casefold() == "shorts" or len(t) > 30 for t in tags)
    assert sum(_tag_join_cost(t) for t in tags) <= MAX_TAGS_COST
    assert build_tags(None) == []
