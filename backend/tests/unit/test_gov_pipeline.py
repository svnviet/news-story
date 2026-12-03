from datetime import datetime

from policy.gov_clustering import MAX_GROUP_SIZE, group_documents
from policy.gov_facts import extract_facts
from policy.gov_nlp import normalize_number, number_key, parse_title


def doc(number, title, day=1, **extra):
    return {"_id": f"id-{number}-{day}", "document_number": number, "title": title,
            "issue_date": datetime(2026, 10, day), **extra}


def test_number_normalization():
    assert normalize_number(" 397 / 2026 / nđ-cp ") == "397/2026/NĐ-CP"
    assert number_key("397/2026/NĐ-CP") == "397/2026"
    assert normalize_number("không có số") is None


def test_title_relation_and_targets_exclude_the_documents_own_number():
    parsed = parse_title(
        "Sửa đổi, bổ sung một số điều của Nghị định số 101/2022/NĐ-CP ngày 08 tháng 12 năm 2022 "
        "của Chính phủ quy định về điều kiện đầu tư kinh doanh quân trang",
        own_number="397/2026/NĐ-CP",
    )
    assert parsed.relation == "amends"
    assert [t.number_year for t in parsed.targets] == ["101/2022"]
    assert "quân" in " ".join(parsed.subject) and "101" not in parsed.subject


def test_same_number_cites_and_same_base_are_joined_with_reasons():
    docs = [
        doc("397/2026/NĐ-CP", "Sửa đổi Nghị định số 101/2022/NĐ-CP về quân trang", 1),
        doc("397/2026/NĐ-CP", "Sửa đổi Nghị định số 101/2022/NĐ-CP về quân trang", 2),  # republished copy
        doc("12/2026/TT-BQP", "Hướng dẫn Nghị định số 397/2026/NĐ-CP", 5),  # cites the first
        doc("30/2026/QĐ-TTg", "Sửa đổi Nghị định số 101/2022/NĐ-CP về trang phục", 9),  # same base
        doc("500/2026/NĐ-CP", "Quy định mức lương cơ sở đối với cán bộ công chức viên chức", 20),
    ]
    groups = group_documents(docs)
    sizes = sorted(len(g.members) for g in groups)
    assert sizes == [1, 4]  # the unrelated salary decree stays a cluster of its own
    big = next(g for g in groups if g.merged)
    assert {r["code"] for r in big.reasons} >= {"same_number", "cites_document", "same_base"}


def test_similar_subject_needs_closeness_in_time_and_a_unique_document_stays_single():
    title = "Quy định chi tiết chế độ trợ cấp ưu đãi người có công với cách mạng đối tượng thanh niên xung phong"
    near = group_documents([doc("1/2026/NĐ-CP", title, 1), doc("2/2026/NĐ-CP", title, 10)])
    assert len(near) == 1 and near[0].reasons[0]["code"] == "similar_subject"
    far = group_documents([
        doc("1/2026/NĐ-CP", title, 1),
        {**doc("2/2026/NĐ-CP", title, 1), "issue_date": datetime(2026, 1, 1)},
    ])
    assert len(far) == 2
    assert len(group_documents([doc("9/2026/NĐ-CP", "Một văn bản duy nhất không liên quan")])) == 1


def test_a_chain_of_matches_cannot_grow_a_group_without_bound():
    docs = [doc(f"{i}/2026/NĐ-CP", "Sửa đổi Nghị định số 101/2022/NĐ-CP về quân trang", 1) for i in range(1, 20)]
    assert max(len(g.members) for g in group_documents(docs)) <= MAX_GROUP_SIZE


TEXT = (
    "Điều 1. Phạm vi điều chỉnh. Nghị định này quy định về điều kiện đầu tư kinh doanh quân trang. "
    "Điều 2. Đối tượng áp dụng. Tổ chức, cá nhân có liên quan. "
    "Điều 3. Mức hỗ trợ. Người có công được hỗ trợ 2.000.000 đồng mỗi năm. "
    "Điều 4. Hiệu lực thi hành. Nghị định này có hiệu lực từ ngày 01/11/2026. Các đơn vị báo cáo chậm nhất 15/12/2026."
)


def test_gov_facts_are_always_confirmed_cited_and_quoted_from_the_document():
    item = {"_id": "g1", "document_number": "397/2026/NĐ-CP", "title": "Sửa đổi Nghị định 101/2022/NĐ-CP",
            "status": "chua_hieu_luc",
            "extraction": {"issuing_body": "Chính phủ", "effective_date": datetime(2026, 11, 1)}}
    facts = extract_facts(item, TEXT)
    predicates = {f["predicate"] for f in facts}
    assert {"co_quan_ban_hanh", "trang_thai_hieu_luc", "pham_vi", "doi_tuong", "hieu_luc", "muc_tien", "thoi_han"} <= predicates
    assert all(f["status"] == "confirmed" and f["basis"] == "primary_document" for f in facts)
    assert all(f["citation_source_item_ids"] == ["g1"] for f in facts)
    assert all(f["independent_source_count"] == 1 for f in facts)  # never inflated
    money = next(f for f in facts if f["predicate"] == "muc_tien")
    assert "2.000.000 đồng" in money["sentence"] and money["sentence"] in TEXT.replace("  ", " ")
    status = next(f for f in facts if f["predicate"] == "trang_thai_hieu_luc")
    assert status["normalized_value"] == "01/11/2026"


def test_gov_facts_without_text_still_give_the_header_facts_and_no_duplicates():
    item = {"_id": "g2", "document_number": "1/2026/QĐ-TTg", "title": "Quyết định",
            "status": "hieu_luc", "extraction": {"issuing_body": "Thủ tướng Chính phủ"}}
    facts = extract_facts(item, "")
    assert [f["predicate"] for f in facts] == ["co_quan_ban_hanh", "trang_thai_hieu_luc"]
    keys = [(f["predicate"], f["sentence"]) for f in extract_facts(item, TEXT)]
    assert len(keys) == len(set(keys))
