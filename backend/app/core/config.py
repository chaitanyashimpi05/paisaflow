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

    # --- Sessions ---
    # Absolute lifetime: a session always dies after this, however active it is.
    session_absolute_ttl_hours: int = 24 * 7
    # Idle timeout: a session unused for this long is dead.
    session_idle_timeout_hours: int = 24
    # Only write last_seen_at at most this often, so not every request writes to the DB.
    session_touch_interval_seconds: int = 300
    # Cookies are Secure (HTTPS only). Browsers treat http://localhost as secure, so local dev still works.
    cookie_secure: bool = True

    # --- CSRF ---
    # Browsers send an Origin header on cross-site POSTs. Any origin not listed here is rejected.
    allowed_origins: list[str] = ["http://localhost:5173", "http://localhost:8000"]

    # --- Rate limits (count, window in seconds) ---
    login_limit_per_ip_and_email: int = 5
    login_window_ip_and_email_seconds: int = 60
    # Per account, across all IPs: stops slow credential stuffing from many machines.
    login_limit_per_email: int = 10
    login_window_per_email_seconds: int = 15 * 60
    signup_limit_per_ip: int = 10
    signup_window_per_ip_seconds: int = 60 * 60


@lru_cache
def get_settings() -> Settings:
    return Settings()
