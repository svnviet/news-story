"""Persistent, per-Vimo-project image assignments for generated scripts."""

import hashlib
import json
from datetime import datetime, timezone


class ScriptImageMappingRepository:
    """Stores an editor's ``scene_id -> image_url`` choices for one script.

    Unlike ``cluster_image_selections`` (a reusable hint for a future
    StoryPlan), these rows are tied to the exact Vimo project and script
    snapshot the editor was reviewing. A regenerated script gets a new Vimo
    project and therefore a separate set of mappings.
    """

    def __init__(self, db):
        self.collection = db.video_script_image_mappings

    def ensure_indexes(self):
        self.collection.create_index(
            [("vimo_project_id", 1), ("scene_id", 1)], unique=True
        )
        self.collection.create_index([("cluster_id", 1), ("created_at", -1)])
        self.collection.create_index("video_generation_id")

    @staticmethod
    def _script_hash(script):
        payload = json.dumps(script, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    def replace_for_script(
        self, *, cluster_id, vimo_project_id, video_generation_id, script, selections
    ):
        """Replace the saved mapping set for one project/script atomically per row."""
        now = datetime.now(timezone.utc)
        scene_by_id = {scene["scene_id"]: scene for scene in script["scenes"]}
        selected_scene_ids = [selection["scene_id"] for selection in selections]

        # A save represents the whole current editor selection, including an
        # intentional clear of a previously selected scene.
        self.collection.delete_many(
            {
                "vimo_project_id": vimo_project_id,
                "scene_id": {"$nin": selected_scene_ids},
            }
        )

        script_hash = self._script_hash(script)
        for selection in selections:
            scene = scene_by_id[selection["scene_id"]]
            self.collection.update_one(
                {
                    "vimo_project_id": vimo_project_id,
                    "scene_id": selection["scene_id"],
                },
                {
                    "$set": {
                        "cluster_id": cluster_id,
                        "video_generation_id": video_generation_id,
                        "image_url": selection["image_url"],
                        "script_hash": script_hash,
                        "script_scene": {
                            "scene_id": scene["scene_id"],
                            "headline": scene.get("headline"),
                            "narration": scene.get("narration"),
                        },
                        "updated_at": now,
                    },
                    "$setOnInsert": {"created_at": now},
                },
                upsert=True,
            )
        return list(
            self.collection.find({"vimo_project_id": vimo_project_id}).sort(
                "script_scene.scene_id", 1
            )
        )

    def list_for_project(self, vimo_project_id):
        return list(
            self.collection.find({"vimo_project_id": vimo_project_id}).sort(
                "script_scene.scene_id", 1
            )
        )
