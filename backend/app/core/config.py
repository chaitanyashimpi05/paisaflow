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
    # (Cookies are always Secure + __Host- prefixed. Browsers treat http://localhost as secure, so local dev works.)

    # --- Client IP ---
    # How many reverse proxies (nginx, a load balancer) sit in front of the app.
    # 0 = clients connect directly: ignore X-Forwarded-For, because anyone can fake that header.
    # 1 = one proxy: trust the LAST address it added to X-Forwarded-For.
    trusted_proxy_count: int = 0

    # --- CSRF ---
    # Browsers send an Origin header on cross-site POSTs. Any origin not listed here is rejected.
    allowed_origins: list[str] = ["http://localhost:5173", "http://localhost:8000"]

    # --- Rate limits (count, window in seconds) ---
    # FAILED logins from one IP, whatever the email: stops one machine spraying passwords at many accounts.
    # Only failures count, and the limit is high, because thousands of real users can share one IP (mobile NAT).
    login_failure_limit_per_ip: int = 100
    login_failure_window_per_ip_seconds: int = 60
    # Every login attempt for one (IP, account) pair.
    login_limit_per_ip_and_email: int = 5
    login_window_ip_and_email_seconds: int = 60
    # FAILED logins for one account from anywhere. At this many, the account is "under attack" (see below).
    login_failure_limit_per_email: int = 10
    login_failure_window_per_email_seconds: int = 15 * 60
    # While under attack: each IP gets this many attempts for the account (the owner can survive a typo)...
    login_attack_tries_per_ip: int = 3
    # ...and the account accepts at most this many attempts in total, from all IPs (bounds a botnet).
    login_attack_cap_per_email: int = 100
    # --- Money (all in paise: ₹1 = 100 paise) ---
    topup_daily_limit_paise: int = 50_000_00  # ₹50,000 per user per day (India time)
    max_topup_paise: int = 50_000_00  # one top-up can't exceed the daily limit anyway
    max_transfer_paise: int = 2_00_000_00  # ₹2,00,000 per transfer
    preview_limit_per_user: int = 30  # recipient look-ups per minute (stops scraping who has an account)
    # Sending also reveals whether an email has an account (404 vs 422), so it needs a limit of its own.
    transfer_limit_per_user: int = 10  # transfer attempts per minute

    # Fraud flags: they never block a transfer, they only queue it for an admin to look at.
    fraud_velocity_count: int = 5  # this many transfers (including the current one)...
    fraud_velocity_window_seconds: int = 60  # ...inside this window
    fraud_large_amount_paise: int = 50_000_00  # ₹50,000
    fraud_new_receiver_amount_paise: int = 10_000_00  # ₹10,000 to someone you've never paid before

    signup_limit_per_ip: int = 10
    signup_window_per_ip_seconds: int = 60 * 60


@lru_cache
def get_settings() -> Settings:
    return Settings()
