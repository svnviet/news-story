import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    database_url: str = ""
    api_key: str = ""
    embedding_model: str = ""


def load_settings(env=os.environ) -> Settings:
    return Settings(
        database_url=env.get("KIE_DATABASE_URL", ""),
        api_key=env.get("KIE_API_KEY", ""),
        embedding_model=env.get("KIE_EMBEDDING_MODEL", ""),
    )
