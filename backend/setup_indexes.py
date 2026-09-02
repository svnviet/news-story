from repositories import ensure_indexes
from settings.db import get_db

if __name__ == "__main__":
    db = get_db("core")
    ensure_indexes(db)
    print("story_intelligence indexes are ready")
