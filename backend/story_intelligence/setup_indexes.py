from story_intelligence.settings.db import get_db
from story_intelligence.repositories import ensure_indexes

if __name__ == "__main__":
    db = get_db("core")
    ensure_indexes(db)
    print("story_intelligence indexes are ready")
