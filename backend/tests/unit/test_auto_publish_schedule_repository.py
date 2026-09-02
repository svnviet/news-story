import mongomock
from repositories import AutoPublishScheduleRepository


def test_schedule_owns_channel_and_items_own_time_template_and_thresholds():
    db = mongomock.MongoClient().db
    repository = AutoPublishScheduleRepository(db)
    repository.ensure_indexes()

    schedule = repository.create(
        {
            "enabled": True,
            "channel_id": "channel-1",
            "items": [
                {
                    "time": "08:00",
                    "template_id": "short-news",
                    "enabled": True,
                    "min_articles": 5,
                    "min_images": 3,
                }
            ],
        }
    )

    item = schedule["items"][0]
    assert schedule["channel_id"] == "channel-1"
    assert item["schedule_item_id"].startswith("item_")
    assert item["schedule_time_id"].startswith("time_")
    assert item["template_id"] == "short-news"
    assert item["time"] == "08:00"
    assert "channel_id" not in item


def test_updating_item_preserves_its_ids():
    db = mongomock.MongoClient().db
    repository = AutoPublishScheduleRepository(db)
    repository.ensure_indexes()
    schedule = repository.create(
        {
            "enabled": True,
            "channel_id": None,
            "items": [
                {
                    "time": "08:00",
                    "template_id": None,
                    "enabled": True,
                    "min_articles": 4,
                    "min_images": 4,
                }
            ],
        }
    )
    original = schedule["items"][0]

    updated = repository.update(
        schedule["schedule_id"],
        {
            "enabled": True,
            "channel_id": None,
            "items": [{**original, "time": "09:00", "min_articles": 6}],
        },
    )

    item = updated["items"][0]
    assert item["schedule_item_id"] == original["schedule_item_id"]
    assert item["schedule_time_id"] == original["schedule_time_id"]
    assert item["time"] == "09:00"
    assert item["min_articles"] == 6


def test_different_schedules_can_use_the_same_time():
    db = mongomock.MongoClient().db
    repository = AutoPublishScheduleRepository(db)
    repository.ensure_indexes()
    first = repository.create(
        {
            "enabled": True,
            "channel_id": None,
            "items": [
                {
                    "time": "08:00",
                    "template_id": None,
                    "enabled": True,
                    "min_articles": 4,
                    "min_images": 4,
                }
            ],
        }
    )
    second = repository.create(
        {
            "enabled": True,
            "channel_id": None,
            "items": [
                {
                    "time": "08:00",
                    "template_id": None,
                    "enabled": True,
                    "min_articles": 4,
                    "min_images": 4,
                }
            ],
        }
    )

    assert first["items"][0]["time"] == second["items"][0]["time"] == "08:00"
