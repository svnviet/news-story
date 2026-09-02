import hashlib

from pipeline.preprocessing.evidence_builder import EvidenceUnitBuilder


def _sha256(text: str) -> str:
    return f"sha256:{hashlib.sha256(text.encode()).hexdigest()}"


def _joined(sections):
    return "\n".join(text for _, text in sections if text)


def test_evidence_offsets_reference_stable_unicode_article_text():
    sections = [
        ("title", "Chính phủ công bố kế hoạch mới."),
        ("summary", "Bộ Nội vụ sẽ triển khai trong tháng tám."),
        ("body", "Đoạn đầu có tiếng Việt ổn định.\nĐoạn sau giữ nguyên khoảng trắng."),
    ]
    article_text = "\n".join(text for _, text in sections)

    units = EvidenceUnitBuilder().build(
        source_item_id="article-1",
        article_extraction_id="extraction-1",
        cluster_id="cluster-1",
        sections=sections,
    )

    assert units
    assert all(
        article_text[unit.start_offset : unit.end_offset] == unit.text for unit in units
    )
    assert all(unit.article_content_hash == _sha256(article_text) for unit in units)
    assert all(unit.content_hash == _sha256(unit.text) for unit in units)
    assert all(unit.cluster_id == "cluster-1" for unit in units)
    assert [unit.previous_evidence_id for unit in units] == [
        None,
        *[unit.evidence_id for unit in units[:-1]],
    ]
    assert [unit.next_evidence_id for unit in units] == [
        *[unit.evidence_id for unit in units[1:]],
        None,
    ]


def test_long_sentence_chunks_keep_sentence_identity_and_stable_ids():
    sentence = " ".join(f"token{index}" for index in range(205))
    builder = EvidenceUnitBuilder()
    first = builder.build(source_item_id="article-2", sections=[("body", sentence)])
    second = builder.build(source_item_id="article-2", sections=[("body", sentence)])

    assert len(first) == 3
    assert {unit.sentence_index for unit in first} == {0}
    assert [unit.chunk_index for unit in first] == [0, 1, 2]
    assert [unit.evidence_id for unit in first] == [unit.evidence_id for unit in second]
    assert all(
        sentence[unit.start_offset : unit.end_offset] == unit.text for unit in first
    )


def test_offsets_reconstruct_exact_text_across_sections():
    sections = [
        ("title", "Chính phủ ban hành nghị quyết mới về đầu tư công."),
        ("summary", "Nghị quyết có hiệu lực từ ngày 1 tháng 8."),
        (
            "body",
            "Đoạn đầu tiên nói về bối cảnh ban hành chính sách đầu tư công năm nay.\n"
            "Đoạn thứ hai nêu chi tiết các mốc triển khai trong quý tới.",
        ),
    ]
    article_text = _joined(sections)
    units = EvidenceUnitBuilder().build(source_item_id="item-1", sections=sections)
    assert units
    for unit in units:
        assert article_text[unit.start_offset : unit.end_offset] == unit.text


def test_short_or_ad_sentences_are_dropped_without_shifting_later_offsets():
    sections = [
        ("title", ""),
        ("summary", ""),
        (
            "body",
            "Quá ngắn.\nXem thêm các bài viết liên quan tại đây.\n"
            "Đây là một câu đủ dài và đủ ý nghĩa để được giữ lại làm evidence hợp lệ.",
        ),
    ]
    article_text = _joined(sections)
    units = EvidenceUnitBuilder().build(source_item_id="item-2", sections=sections)
    assert len(units) == 1
    assert units[0].text.startswith("Đây là một câu")
    assert article_text[units[0].start_offset : units[0].end_offset] == units[0].text


def test_paragraph_and_sentence_indices_track_structure():
    sections = [
        ("title", ""),
        ("summary", ""),
        (
            "body",
            "Câu một của đoạn đầu tiên nói khá nhiều điều đáng chú ý hôm nay.  "
            "Câu hai của đoạn đầu tiên tiếp tục bổ sung thêm thông tin chi tiết.\n"
            "Câu một của đoạn thứ hai mở ra một hướng nội dung hoàn toàn khác biệt.",
        ),
    ]
    units = EvidenceUnitBuilder().build(source_item_id="item-3", sections=sections)
    assert [(unit.paragraph_index, unit.sentence_index) for unit in units] == [
        (0, 0),
        (0, 1),
        (1, 0),
    ]
    assert all(unit.section == "body" for unit in units)


def test_long_sentence_is_chunked_with_valid_offsets():
    long_sentence = " ".join(f"từkhóa{index}" for index in range(150)) + "."
    sections = [("title", ""), ("summary", ""), ("body", long_sentence)]
    article_text = _joined(sections)
    units = EvidenceUnitBuilder().build(source_item_id="item-4", sections=sections)
    assert len(units) > 1
    for unit in units:
        assert article_text[unit.start_offset : unit.end_offset] == unit.text


def test_evidence_id_is_stable_across_reruns_and_chained_in_order():
    sections = [
        ("title", "Bộ Tài chính công bố báo cáo ngân sách năm nay."),
        ("summary", ""),
        ("body", ""),
    ]
    first = EvidenceUnitBuilder().build(source_item_id="item-5", sections=sections)
    second = EvidenceUnitBuilder().build(source_item_id="item-5", sections=sections)
    assert [unit.evidence_id for unit in first] == [unit.evidence_id for unit in second]
    assert first[0].previous_evidence_id is None
    assert first[-1].next_evidence_id is None
    for left, right in zip(first, first[1:]):
        assert left.next_evidence_id == right.evidence_id
        assert right.previous_evidence_id == left.evidence_id


def test_empty_sections_are_skipped_without_phantom_joiner_offset():
    sections = [
        ("title", "Tiêu đề bài viết có đủ độ dài để được giữ lại làm evidence hợp lệ."),
        ("summary", ""),
        ("body", ""),
    ]
    article_text = _joined(sections)
    units = EvidenceUnitBuilder().build(source_item_id="item-6", sections=sections)
    assert len(units) == 1
    assert units[0].start_offset == 0
    assert article_text[units[0].start_offset : units[0].end_offset] == units[0].text
