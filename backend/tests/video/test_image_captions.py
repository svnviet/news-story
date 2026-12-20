import pytest
from pydantic import ValidationError

from clients.dto.vimo import ImageSource
from pipeline.video.image_captions import build_image_entries, split_caption


def test_credit_is_split_off():
    assert split_caption("Diễn viên Quách Ngọc Tuyên làm việc với cơ quan điều tra - Ảnh: Công an cung cấp") == (
        "Diễn viên Quách Ngọc Tuyên làm việc với cơ quan điều tra",
        "Công an cung cấp",
    )
    assert split_caption("Toàn cảnh buổi làm việc (Ảnh: QUANG THÁI)") == ("Toàn cảnh buổi làm việc", "QUANG THÁI")


@pytest.mark.parametrize("raw", [None, "", "Ảnh minh họa", "Ảnh: TTXVN", "abc", "Hình ảnh"])
def test_empty_or_generic_caption_is_dropped(raw):
    assert split_caption(raw)[0] == ""


def test_long_caption_is_cut_at_a_word():
    caption, _ = split_caption("từ " * 200)
    assert len(caption) <= 200 and caption.endswith("…")


def test_entries_dedupe_keep_order():
    rows = [
        {"image_url": "u1", "description": "Các bị can tại phiên họp - Ảnh: A"},
        {"image_url": "u1", "description": "Các bị can tại phiên họp"},  # same url
        {"image_url": "u2", "description": "Các bị can tại phiên họp"},  # same caption, re-hosted
        {"image_url": "u3", "description": "Ảnh minh họa"},  # no caption kept, url kept
        {"image_url": "", "description": "x"},
    ]
    assert build_image_entries(rows) == [
        {"url": "u1", "caption": "Các bị can tại phiên họp", "credit": "A"},
        {"url": "u3"},
    ]


def test_dto_requires_images_to_match_urls():
    ok = ImageSource(source_id="s", image_urls=["a"], images=[{"url": "a", "caption": "x" * 9}])
    assert ok.images[0].caption
    with pytest.raises(ValidationError):
        ImageSource(source_id="s", image_urls=["a", "b"], images=[{"url": "a"}])


def test_legacy_source_still_valid():
    assert ImageSource(source_id="s", image_urls=["a"]).images is None
