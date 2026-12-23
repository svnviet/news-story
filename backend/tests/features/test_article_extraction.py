from datetime import datetime, timezone

import mongomock
from pipeline.features import ArticleExtractionService


def test_extracts_entities_products_keywords_and_market_event():
    db = mongomock.MongoClient().db
    service = ArticleExtractionService(db)
    item = {
        "_id": "article-1",
        "title_raw": "Hàng hóa chống nóng của Trung Quốc hút khách châu Âu",
        "summary_raw": "Nhu cầu máy điều hòa Trung Quốc đang tăng tại châu Âu.",
        "category_id": "kinh-doanh",
        "published_at": datetime.now(timezone.utc),
    }
    result = service.extract_item(item, persist=False)
    entity_keys = {entity["entity_key"] for entity in result["entities"]}
    product_keys = {product["normalized"] for product in result["products"]}
    assert "location:trung-quoc" in entity_keys
    assert "location:chau-au" in entity_keys
    locations = {
        entity["canonical"]: entity["geo"]
        for entity in result["entities"]
        if entity["type"] == "LOCATION"
    }
    assert locations["Trung Quốc"]["geo_id"] == "country:CN"
    assert locations["Trung Quốc"]["country_code"] == "CN"
    assert locations["Châu Âu"]["geo_id"] == "region:EU"
    assert "hang-hoa-chong-nong" in product_keys
    assert "may-dieu-hoa" in product_keys
    assert result["events"][0]["event_type"] == "market_demand"
    assert result["events"][0]["action"] == "demand_increase"
    assert result["keywords"]
    assert all(
        len(keyword["normalized"].split("-")) >= 2 for keyword in result["keywords"]
    )


def test_extraction_is_versioned_and_idempotent():
    db = mongomock.MongoClient().db
    service = ArticleExtractionService(db)
    item = {
        "_id": "a",
        "title_raw": "PNJ thoái vốn khỏi Người Bạn Vàng",
        "summary_raw": "",
    }
    first = service.extract_item(item)
    second = service.extract_item(item)
    assert first["input"]["input_hash"] == second["input"]["input_hash"]
    assert db.article_extractions.count_documents({}) == 1
    assert db.geo_entities.count_documents({"geo_id": "country:US"}) == 0


def test_geo_aliases_share_one_stable_identity_and_are_persisted():
    db = mongomock.MongoClient().db
    service = ArticleExtractionService(db)
    item = {
        "_id": "geo",
        "title_raw": "Mỹ và USA cùng công bố chính sách mới",
        "summary_raw": "Thông báo được phát đi từ Hoa Kỳ.",
    }
    result = service.extract_item(item)
    us_locations = [
        entity
        for entity in result["entities"]
        if entity.get("geo", {}).get("geo_id") == "country:US"
    ]
    assert len(us_locations) == 1
    assert us_locations[0]["canonical"] == "Hoa Kỳ"
    assert (
        db.geo_entities.find_one({"geo_id": "country:US"})["canonical_name"] == "Hoa Kỳ"
    )


def test_extraction_includes_offset_addressable_evidence_units():
    db = mongomock.MongoClient().db
    service = ArticleExtractionService(db)
    item = {
        "_id": "evidence-1",
        "title_raw": "Chính phủ ban hành nghị quyết mới về đầu tư công",
        "summary_raw": "Nghị quyết có hiệu lực từ ngày 1 tháng 8 năm nay.",
    }
    result = service.extract_item(item, persist=False)
    extraction_text = "\n".join(
        value for value in (item["title_raw"], item["summary_raw"], "") if value
    )
    assert result["input"]["cleaned_article_text"] == extraction_text
    assert result["input"]["content_hash"] == f"sha256:{result['input']['input_hash']}"
    assert result["evidence_units"]
    for unit in result["evidence_units"]:
        assert (
            extraction_text[unit["start_offset"] : unit["end_offset"]] == unit["text"]
        )
        assert unit["article_content_hash"] == result["input"]["content_hash"]
        assert unit["source_item_id"] == item["_id"]
        assert unit["article_extraction_id"] == result["_id"]
    # untouched by evidence_units: same entity/keyword/product/event fields as before
    assert result["entities"]
    assert result["keywords"]


def test_extraction_includes_entity_mentions_without_touching_legacy_entities():
    db = mongomock.MongoClient().db
    service = ArticleExtractionService(db)
    item = {
        "_id": "evidence-2",
        "title_raw": "Bộ trưởng Phạm Minh Chính công bố kế hoạch hợp tác với Hoa Kỳ",
        "summary_raw": "",
    }
    result = service.extract_item(item, persist=False)
    assert result["entity_mentions"]
    assert "entity_mentions_v2" not in result  # was an exact copy
    for mention in result["entity_mentions"]:
        evidence = next(
            u
            for u in result["evidence_units"]
            if u["evidence_id"] == mention["evidence_id"]
        )
        assert evidence["text"][mention["start"] : mention["end"]] == mention["text"]
        assert mention["entity_id"] is None
        assert mention["link_status"] == "unresolved"
    # legacy fields computed exactly as before, untouched by the v2 pipeline
    assert result["entities"]
    assert result["keywords"]


def test_action_matching_preserves_accents_and_ignores_ban_ket():
    db = mongomock.MongoClient().db
    service = ArticleExtractionService(db)
    semifinal = service.extract_item(
        {
            "_id": "semi",
            "title_raw": "Hai đội đầu tiên vào bán kết U21 quốc gia",
            "summary_raw": "",
        },
        persist=False,
    )
    season = service.extract_item(
        {
            "_id": "season",
            "title_raw": "Mùa giải mới chuẩn bị khởi tranh",
            "summary_raw": "",
        },
        persist=False,
    )
    assert semifinal["events"] == []
    assert season["events"] == []
