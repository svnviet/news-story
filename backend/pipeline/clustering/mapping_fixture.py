"""Reset Story Intelligence data and seed a 50-article mapping fixture."""

import argparse
import hashlib
import json
from datetime import datetime, timedelta, timezone

from repositories import ensure_indexes
from settings.db import get_db

RESET_COLLECTIONS = (
    "source_items",
    "source_snapshots",
    "cluster_jobs",
    "story_clusters",
    "cluster_memberships",
    "verification_jobs",
    "context_jobs",
    "fact_sheets",
    "script_plans",
    "media_jobs",
    "media_projects",
    # Not sync_runs -- that's core's crawl-run history, not story-owned;
    # story_intelligence's own audit records live in story_runs.
    "story_runs",
    "cluster_recompute_runs",
)

STORIES = [
    (
        "ring-road",
        "thoi-su",
        [
            "Hà Nội tạm đóng một đoạn Vành đai 3 để sửa chữa",
            "Đoạn Vành đai 3 tại Hà Nội sẽ hạn chế phương tiện",
            "Hà Nội phân luồng giao thông khi sửa đường Vành đai 3",
            "Phương tiện đi thế nào khi Vành đai 3 tạm đóng?",
            "Sửa chữa Vành đai 3, Hà Nội công bố lộ trình thay thế",
        ],
    ),
    (
        "storm-3",
        "thien-tai",
        [
            "Bão số 3 tiến gần Quảng Ninh, biển động mạnh",
            "Quảng Ninh cấm biển để ứng phó bão số 3",
            "Bão số 3 mạnh lên, Quảng Ninh sơ tán người dân",
            "Tàu thuyền Quảng Ninh tìm nơi trú trước bão số 3",
            "Quảng Ninh kích hoạt phương án phòng chống bão số 3",
        ],
    ),
    (
        "pm-meeting",
        "chinh-tri",
        [
            "Thủ tướng Phạm Minh Chính chủ trì phiên họp Chính phủ",
            "Thủ tướng Phạm Minh Chính yêu cầu đẩy nhanh giải ngân",
            "Thủ tướng Phạm Minh Chính chỉ đạo tháo gỡ vướng mắc đầu tư",
            "Phiên họp Chính phủ dưới sự chủ trì của Thủ tướng Phạm Minh Chính",
            "Thủ tướng Phạm Minh Chính giao nhiệm vụ thúc đẩy tăng trưởng",
        ],
    ),
    (
        "football-final",
        "the-thao",
        [
            "Việt Nam thắng Thái Lan trong trận chung kết",
            "Đội tuyển Việt Nam vô địch sau chiến thắng trước Thái Lan",
            "Thắng Thái Lan 2-1, Việt Nam nâng cúp vô địch",
            "Cầu thủ Việt Nam ăn mừng chức vô địch trước Thái Lan",
            "Chung kết Việt Nam - Thái Lan khép lại với tỷ số 2-1",
        ],
    ),
    (
        "factory-fire",
        "thoi-su",
        [
            "Cháy lớn tại nhà máy gỗ ở Bình Dương",
            "Bình Dương huy động nhiều xe chữa cháy đến nhà máy gỗ",
            "Công nhân thoát nạn trong vụ cháy nhà máy tại Bình Dương",
            "Khống chế đám cháy nhà máy gỗ ở Bình Dương",
            "Điều tra nguyên nhân cháy lớn tại nhà máy Bình Dương",
        ],
    ),
    (
        "gold-price",
        "kinh-doanh",
        [
            "Giá vàng SJC tăng mạnh lên mức kỷ lục",
            "Vàng miếng SJC lập đỉnh mới trong sáng nay",
            "Giá vàng trong nước bật tăng, SJC xác lập kỷ lục",
            "Người mua xếp hàng khi giá vàng SJC tăng cao",
            "Chênh lệch giá vàng SJC nới rộng sau phiên tăng mạnh",
        ],
    ),
    (
        "cho-ray",
        "suc-khoe",
        [
            "Bệnh viện Chợ Rẫy thực hiện ca ghép tim thành công",
            "Ca ghép tim xuyên đêm tại Bệnh viện Chợ Rẫy",
            "Bệnh nhân hồi phục sau ghép tim ở Bệnh viện Chợ Rẫy",
            "Bệnh viện Chợ Rẫy công bố thành công ca ghép tim khó",
            "Hành trình vận chuyển tạng cho ca ghép tim tại Chợ Rẫy",
        ],
    ),
    (
        "exam-score",
        "giao-duc",
        [
            "Bộ Giáo dục công bố điểm thi tốt nghiệp THPT",
            "Điểm thi tốt nghiệp THPT được công bố trên toàn quốc",
            "Thí sinh bắt đầu tra cứu điểm thi tốt nghiệp THPT",
            "Phổ điểm thi tốt nghiệp THPT có nhiều thay đổi",
            "Sau khi biết điểm thi THPT, thí sinh cần làm gì?",
        ],
    ),
    (
        "metro",
        "thoi-su",
        [
            "TP HCM vận hành thử tuyến metro số 1",
            "Metro số 1 TP HCM chạy thử toàn tuyến",
            "Người dân trải nghiệm chuyến thử nghiệm metro số 1",
            "TP HCM kiểm tra an toàn trước ngày khai thác metro số 1",
            "Tuyến metro số 1 hoàn tất đợt vận hành thử tại TP HCM",
        ],
    ),
    (
        "tech-launch",
        "cong-nghe",
        [
            "Công ty Sao Việt ra mắt điện thoại Nova X",
            "Nova X chính thức được Công ty Sao Việt giới thiệu",
            "Công ty Sao Việt công bố giá bán điện thoại Nova X",
            "Điện thoại Nova X mở bán sau sự kiện của Sao Việt",
            "Sao Việt giới thiệu các tính năng mới trên Nova X",
        ],
    ),
]

SOURCES = ("vnexpress", "tuoitre", "thanhnien", "nld", "dantri")


def reset_and_seed(db) -> dict:
    deleted = {
        name: db[name].delete_many({}).deleted_count for name in RESET_COLLECTIONS
    }
    ensure_indexes(db)
    # Keep every story inside the same compact news cycle while staggering
    # individual articles enough to exercise temporal ordering.
    base = datetime.now(timezone.utc) - timedelta(hours=2)
    items, snapshots, jobs = [], [], []
    for story_index, (story_id, category, titles) in enumerate(STORIES):
        story_time = base + timedelta(minutes=story_index * 7)
        for variant, (source, title) in enumerate(zip(SOURCES, titles), 1):
            item_id = f"fixture-{story_id}-{variant}"
            source_key = f"fixture:{story_id}:{variant}"
            published_at = story_time + timedelta(minutes=variant * 3)
            digest = hashlib.sha256(title.encode("utf-8")).hexdigest()
            items.append(
                {
                    "_id": item_id,
                    "source_item_key": source_key,
                    "source_id": source,
                    "canonical_url": f"https://fixture.test/{story_id}/{variant}",
                    "title_raw": title,
                    "summary_raw": f"Nguồn {source} cập nhật các diễn biến và dữ kiện mới nhất của sự kiện này.",
                    "category_id": category,
                    "published_at": published_at,
                    "first_seen_at": published_at,
                    "expected_story_id": story_id,
                    "fixture": True,
                }
            )
            snapshots.append(
                {
                    "source_item_id": source_key,
                    "normalization": {
                        "version": "extract-normalize-v1",
                        "status": "valid",
                        "content_hash": digest,
                    },
                    "extracted_blocks": [],
                    "crawled_at": published_at,
                    "fixture": True,
                }
            )
            jobs.append(
                {
                    "source_item_id": item_id,
                    "source_item_key": source_key,
                    "source_id": source,
                    "normalization_version": "extract-normalize-v1",
                    "normalized_content_hash": digest,
                    "status": "pending",
                    "attempts": 0,
                    "queued_at": published_at,
                    "updated_at": published_at,
                    "fixture": True,
                }
            )
    db.source_items.insert_many(items)
    db.source_snapshots.insert_many(snapshots)
    db.cluster_jobs.insert_many(jobs)
    return {
        "deleted": deleted,
        "seeded_articles": len(items),
        "expected_stories": len(STORIES),
    }


def evaluate(db) -> dict:
    memberships = list(db.cluster_memberships.find({"active": True}))
    item_map = {item["_id"]: item for item in db.source_items.find({"fixture": True})}
    predicted, expected = {}, {}
    for membership in memberships:
        item = item_map.get(membership["source_item_id"])
        if item:
            predicted[item["_id"]] = membership["cluster_id"]
            expected[item["_id"]] = item["expected_story_id"]
    ids = sorted(expected)
    tp = fp = fn = 0
    for index, left in enumerate(ids):
        for right in ids[index + 1 :]:
            same_expected = expected[left] == expected[right]
            same_predicted = predicted.get(left) == predicted.get(right)
            tp += int(same_expected and same_predicted)
            fp += int(not same_expected and same_predicted)
            fn += int(same_expected and not same_predicted)
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    return {
        "mapped_articles": len(predicted),
        "expected_story_count": len(set(expected.values())),
        "actual_cluster_count": len(set(predicted.values())),
        "pair_precision": round(precision, 4),
        "pair_recall": round(recall, 4),
        "pair_f1": (
            round(2 * precision * recall / (precision + recall), 4)
            if precision + recall
            else 0.0
        ),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Required because this deletes current Story Intelligence data",
    )
    parser.add_argument(
        "--evaluate",
        action="store_true",
        help="Only evaluate the fixture currently in MongoDB",
    )
    args = parser.parse_args()
    db = get_db("core")
    if args.evaluate:
        print(json.dumps(evaluate(db), ensure_ascii=False, indent=2))
        return
    if not args.apply:
        parser.error("--apply is required")
    print(json.dumps(reset_and_seed(db), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
