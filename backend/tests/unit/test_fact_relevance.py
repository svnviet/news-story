from policy.fact_relevance import cites_document, is_policy_fact

DOC = {"document_number": "412/2026/NĐ-CP", "title": "Quy định về xử phạt vi phạm hành chính trong lĩnh vực bảo vệ môi trường"}
DOCS = [DOC]


def test_cites_document_by_number_or_kind_and_serial():
    assert cites_document("Chính phủ ban hành Nghị định 412/2026/NĐ-CP", "412/2026/NĐ-CP")
    assert cites_document("theo Nghị định số 412 vừa có hiệu lực", "412/2026/NĐ-CP")
    assert cites_document("quy định tại 412/2026", "412/2026/NĐ-CP")
    assert not cites_document("Nghị định 4120 quy định", "412/2026/NĐ-CP")  # not the same serial
    assert not cites_document("Thông tư 412 của Bộ", "412/2026/NĐ-CP")  # other kind


def test_off_topic_sentences_from_a_passing_mention_are_dropped():
    assert not is_policy_fact("Không ít vụ việc đáng tiếc đã xảy ra chỉ vì những bất đồng liên quan đến tiếng ồn karaoke.", DOCS)
    assert not is_policy_fact("Tất cả người dân hát karaoke tại nhà chú ý quy định mới nhất có hiệu lực từ 14/11", DOCS)
    assert not is_policy_fact("", DOCS)


def test_sentences_about_the_document_are_kept():
    # names the document
    assert is_policy_fact("Chính phủ đã ban hành Nghị định 412/2026/NĐ-CP ngày 14/11.", DOCS)
    # restates the title and carries a figure
    assert is_policy_fact("Mức xử phạt vi phạm trong bảo vệ môi trường tối đa 2 tỷ đồng với tổ chức.", DOCS)
    # restates the title and a normative cue, no digits
    assert is_policy_fact("Hành vi vi phạm về bảo vệ môi trường bị phạt tiền theo mức quy định mới.", DOCS)
    # title words but nothing normative or numeric: not a fact about the rule
    assert not is_policy_fact("Chúng ta cần bảo vệ môi trường để sống xanh hơn mỗi ngày.", DOCS)
