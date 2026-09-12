import mongomock

from repositories import ScriptImageMappingRepository


SCRIPT = {
    "scenes": [
        {"scene_id": "scene-1", "headline": "One", "narration": "First"},
        {"scene_id": "scene-2", "headline": "Two", "narration": "Second"},
    ]
}


def test_replace_for_script_creates_project_scoped_scene_image_mappings():
    db = mongomock.MongoClient().db
    repository = ScriptImageMappingRepository(db)
    repository.ensure_indexes()

    mappings = repository.replace_for_script(
        cluster_id="cluster-1",
        vimo_project_id="project-1",
        video_generation_id="video-1",
        script=SCRIPT,
        selections=[{"scene_id": "scene-2", "image_url": "https://images.test/two.jpg"}],
    )

    assert len(mappings) == 1
    mapping = mappings[0]
    assert mapping["cluster_id"] == "cluster-1"
    assert mapping["video_generation_id"] == "video-1"
    assert mapping["scene_id"] == "scene-2"
    assert mapping["image_url"] == "https://images.test/two.jpg"
    assert mapping["script_scene"] == SCRIPT["scenes"][1]
    assert mapping["script_hash"]


def test_replace_for_script_removes_selections_no_longer_present():
    db = mongomock.MongoClient().db
    repository = ScriptImageMappingRepository(db)
    repository.ensure_indexes()
    common = {
        "cluster_id": "cluster-1",
        "vimo_project_id": "project-1",
        "video_generation_id": "video-1",
        "script": SCRIPT,
    }
    repository.replace_for_script(
        **common,
        selections=[
            {"scene_id": "scene-1", "image_url": "https://images.test/one.jpg"},
            {"scene_id": "scene-2", "image_url": "https://images.test/two.jpg"},
        ],
    )
    mappings = repository.replace_for_script(
        **common,
        selections=[{"scene_id": "scene-2", "image_url": "https://images.test/replacement.jpg"}],
    )

    assert [(m["scene_id"], m["image_url"]) for m in mappings] == [
        ("scene-2", "https://images.test/replacement.jpg")
    ]
