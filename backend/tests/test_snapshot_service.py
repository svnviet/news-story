"""SnapshotService.clean_text() feeds pipeline/facts/local_fact_extractor.py
(via fact_sheet_service.py) and pipeline/clustering (similarity/enrich) --
a photo caption embedded inline in text_content used to survive into both,
producing "facts" that are really just image captions ("Chủ tịch Quốc hội
Trần Thanh Mẫn phát biểu tại phiên họp (Ảnh: Media Quốc hội)."). Captions
still feed image selection via pipeline/images/collector.py's own read of
extracted_blocks (unaffected by this -- it never goes through clean_text)."""

import mongomock

from services.snapshot_service import SnapshotService


def test_clean_text_strips_an_inline_caption_from_text_content():
    db = mongomock.MongoClient().db
    service = SnapshotService(db)
    snapshot = {
        "text_content": (
            "Chiều 3/9, Ủy ban Thường vụ Quốc hội họp tổng kết kỳ họp.\n"
            "Chủ tịch Quốc hội Trần Thanh Mẫn phát biểu tại phiên họp (Ảnh: Media Quốc hội).\n"
            "Ông đề nghị các cơ quan khẩn trương hoàn thiện hồ sơ."
        ),
        "extracted_blocks": [
            {
                "type": "image",
                "src": "https://example.test/anh1.jpg",
                "caption": "Chủ tịch Quốc hội Trần Thanh Mẫn phát biểu tại phiên họp (Ảnh: Media Quốc hội).",
            }
        ],
    }

    cleaned = service.clean_text(snapshot)

    assert "Chủ tịch Quốc hội Trần Thanh Mẫn phát biểu tại phiên họp" not in cleaned
    assert "Chiều 3/9, Ủy ban Thường vụ Quốc hội họp tổng kết kỳ họp." in cleaned
    assert "Ông đề nghị các cơ quan khẩn trương hoàn thiện hồ sơ." in cleaned


def test_clean_text_strips_multiple_captions_with_whitespace_differences():
    db = mongomock.MongoClient().db
    service = SnapshotService(db)
    snapshot = {
        "text_content": "Nội dung chính của bài viết.\nTổng thư ký   Lê Quang Mạnh.\nCòn tiếp.",
        "extracted_blocks": [
            {"type": "image", "src": "a.jpg", "caption": "Tổng thư ký Lê Quang Mạnh."},
        ],
    }

    cleaned = service.clean_text(snapshot)

    assert "Tổng thư ký" not in cleaned
    assert "Nội dung chính của bài viết." in cleaned
    assert "Còn tiếp." in cleaned


def test_clean_text_without_captions_is_unchanged_content():
    db = mongomock.MongoClient().db
    service = SnapshotService(db)
    snapshot = {"text_content": "Câu một. Câu hai.", "extracted_blocks": []}

    assert service.clean_text(snapshot) == "Câu một. Câu hai."


def test_clean_text_fallback_path_still_skips_non_text_blocks():
    """Pre-existing behavior (no text_content at all) -- untouched by this
    change, still only assembles from type=="text" blocks."""
    db = mongomock.MongoClient().db
    service = SnapshotService(db)
    snapshot = {
        "extracted_blocks": [
            {"type": "text", "content": "<p>Đoạn văn thật.</p>"},
            {"type": "image", "src": "a.jpg", "caption": "Chú thích ảnh."},
        ]
    }

    cleaned = service.clean_text(snapshot)

    assert cleaned == "Đoạn văn thật."


def test_clean_text_handles_missing_snapshot():
    db = mongomock.MongoClient().db
    service = SnapshotService(db)
    assert service.clean_text(None) == ""
