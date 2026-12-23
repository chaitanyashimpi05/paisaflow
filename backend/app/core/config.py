"""App settings, read from environment variables (and a .env file when running locally)."""

from functools import lru_cache
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    # Real environment variables always win over values in .env.
    # "../.env" is the repo root when you run commands from backend/.
    model_config = SettingsConfigDict(
        env_file=("../.env", ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_env: Literal["development", "test", "production"] = "development"
    log_level: str = "INFO"

    # Required: the app refuses to start without a database URL.
    database_url: str

    # Connection pool. Phase 4's concurrency test uses ~20 threads, so keep pool_size + max_overflow above that.
    db_pool_size: int = 10
    db_max_overflow: int = 20


@lru_cache
def get_settings() -> Settings:
    return Settings()
