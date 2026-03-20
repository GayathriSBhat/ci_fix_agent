"""
ci_fix_agent/config.py — Settings loaded from environment / .env file.
"""

from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
    )

    # ── Required ──────────────────────────────
    github_token: str
    gemini_api_key: str

    # ── ChromaDB ──────────────────────────────
    chroma_persist_dir: str = "./chroma_db"


@lru_cache
def get_settings() -> Settings:
    return Settings()