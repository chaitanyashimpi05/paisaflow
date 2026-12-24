"""Authentication: signup, login, logout, sessions, CSRF, rate limiting.

Each test checks one promise a real attacker would try to break.
"""

import hashlib
from concurrent.futures import ThreadPoolExecutor

import pytest
from argon2 import PasswordHasher
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.api.deps import CurrentUser, require_admin
from app.core.config import get_settings
from app.core.cookies import CSRF_COOKIE, CSRF_HEADER, SESSION_COOKIE
from app.core.errors import AppError
from app.main import app
from app.models import RateLimitBucket, User, UserSession, Wallet
from tests.helpers import DEFAULT_PASSWORD, csrf_headers, login, logout, signup


def _set_cookie_header(res, name: str) -> str:
    matches = [h for h in res.headers.get_list("set-cookie") if h.startswith(f"{name}=")]
    assert len(matches) == 1, f"expected exactly one Set-Cookie for {name}"
    return matches[0].lower()


# ---------------------------------------------------------------- signup


def test_signup_creates_user_wallet_and_session(client: TestClient, db: Session) -> None:
    res = signup(client, "asha@example.com")
    assert res.status_code == 201
    body = res.json()
    assert body["email"] == "asha@example.com" and body["role"] == "user" and body["name"] == "Asha Rao"

    user = db.scalars(select(User).where(User.email == "asha@example.com")).one()
    assert user.password_hash.startswith("$argon2id$")
    assert DEFAULT_PASSWORD not in user.password_hash

    wallet = db.scalars(select(Wallet).where(Wallet.user_id == user.id)).one()
    assert wallet.balance_paise == 0

    # Only the SHA-256 of the cookie is stored, never the cookie itself.
    cookie = client.cookies.get(SESSION_COOKIE)
    session_row = db.scalars(select(UserSession).where(UserSession.user_id == user.id)).one()
    assert session_row.token_hash == hashlib.sha256(cookie.encode()).hexdigest()
    assert session_row.token_hash != cookie


def test_cookies_have_secure_flags(client: TestClient) -> None:
    res = signup(client, "flags@example.com")
    session_cookie = _set_cookie_header(res, SESSION_COOKIE)
    assert "httponly" in session_cookie and "secure" in session_cookie
    assert "samesite=lax" in session_cookie and "path=/" in session_cookie

    csrf_cookie = _set_cookie_header(res, CSRF_COOKIE)
    assert "secure" in csrf_cookie and "samesite=lax" in csrf_cookie
    assert "httponly" not in csrf_cookie  # the frontend must be able to read this one


def test_signup_rejects_duplicate_email_ignoring_case(client: TestClient) -> None:
    assert signup(client, "dup@example.com").status_code == 201
    res = signup(client, "DUP@Example.COM")
    assert res.status_code == 409
    assert res.json()["error"]["code"] == "EMAIL_TAKEN"


def test_signup_cannot_choose_its_own_role(client: TestClient, db: Session) -> None:
    res = client.post(
        "/api/auth/signup",
        json={"name": "Mallory", "email": "m@example.com", "password": DEFAULT_PASSWORD, "role": "admin"},
        headers=csrf_headers(client),
    )
    assert res.status_code == 422
    assert db.scalar(select(User).where(User.email == "m@example.com")) is None


@pytest.mark.parametrize(
    ("payload", "bad_field"),
    [
        ({"name": "A", "email": "a@example.com", "password": "short7!"}, "password"),
        ({"name": "A", "email": "a@example.com", "password": "x" * 129}, "password"),
        ({"name": "   ", "email": "a@example.com", "password": DEFAULT_PASSWORD}, "name"),
        ({"name": "A", "email": "not-an-email", "password": DEFAULT_PASSWORD}, "email"),
    ],
)
def test_signup_validation(client: TestClient, payload: dict, bad_field: str) -> None:
    res = client.post("/api/auth/signup", json=payload, headers=csrf_headers(client))
    assert res.status_code == 422
    error = res.json()["error"]
    assert error["code"] == "VALIDATION_ERROR"
    assert [d["field"] for d in error["details"]] == [bad_field]
    assert payload["password"] not in res.text  # never echo the password back


def test_two_simultaneous_signups_with_same_email(client: TestClient, db: Session) -> None:
    """Both pass any 'does it exist?' check at the same moment; the UNIQUE constraint must still let only one win."""

    def attempt(_: int) -> int:
        with TestClient(app, base_url="https://testserver") as c:
            return signup(c, "race@example.com").status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        codes = sorted(pool.map(attempt, range(2)))
    assert codes == [201, 409]
    assert db.scalar(text("SELECT count(*) FROM users WHERE email = 'race@example.com'")) == 1


# ---------------------------------------------------------------- login / me / logout


def test_login_then_me(client: TestClient) -> None:
    signup(client, "lee@example.com")
    client.cookies.clear()

    res = login(client, "LEE@example.com")  # email is case-insensitive
    assert res.status_code == 200
    me = client.get("/api/auth/me")
    assert me.status_code == 200
    assert me.json()["email"] == "lee@example.com"


def test_wrong_password_and_unknown_email_look_identical(client: TestClient) -> None:
    signup(client, "real@example.com")
    client.cookies.clear()
    wrong_password = login(client, "real@example.com", "wrong-password-1")
    unknown_email = login(client, "nobody@example.com", "wrong-password-1")
    assert wrong_password.status_code == unknown_email.status_code == 401
    assert wrong_password.json() == unknown_email.json()


def test_me_requires_login(client: TestClient) -> None:
    res = client.get("/api/auth/me")
    assert res.status_code == 401
    assert res.json()["error"]["code"] == "UNAUTHENTICATED"


def test_logout_kills_the_session_on_the_server(client: TestClient, db: Session) -> None:
    signup(client, "out@example.com")
    stolen_cookie = client.cookies.get(SESSION_COOKIE)

    assert logout(client).status_code == 204
    assert client.get("/api/auth/me").status_code == 401

    # Someone who copied the cookie before logout can't use it either.
    with TestClient(app, base_url="https://testserver", cookies={SESSION_COOKIE: stolen_cookie}) as attacker:
        assert attacker.get("/api/auth/me").status_code == 401
    assert db.scalar(text("SELECT revoked_at IS NOT NULL FROM sessions")) is True


def test_logout_twice_is_safe(client: TestClient) -> None:
    signup(client, "twice@example.com")
    assert logout(client).status_code == 204
    assert logout(client).status_code == 204


def test_a_made_up_session_cookie_is_rejected(client: TestClient) -> None:
    client.cookies.set(SESSION_COOKIE, "guessed-token", domain="testserver")
    assert client.get("/api/auth/me").status_code == 401


# ---------------------------------------------------------------- session expiry


def test_absolutely_expired_session_is_rejected(client: TestClient, db: Session) -> None:
    signup(client, "old@example.com")
    db.execute(text("UPDATE sessions SET created_at = now() - interval '8 days', expires_at = now() - interval '1 day'"))
    db.commit()
    assert client.get("/api/auth/me").status_code == 401


def test_idle_session_is_rejected(client: TestClient, db: Session) -> None:
    signup(client, "idle@example.com")
    db.execute(text("UPDATE sessions SET last_seen_at = now() - interval '25 hours'"))
    db.commit()
    assert client.get("/api/auth/me").status_code == 401


def test_activity_slides_the_idle_timeout(client: TestClient, db: Session) -> None:
    signup(client, "active@example.com")
    db.execute(text("UPDATE sessions SET last_seen_at = now() - interval '10 minutes'"))
    db.commit()
    assert client.get("/api/auth/me").status_code == 200
    assert db.scalar(text("SELECT last_seen_at > now() - interval '1 minute' FROM sessions")) is True


# ---------------------------------------------------------------- CSRF


def test_post_without_csrf_token_is_rejected(client: TestClient, db: Session) -> None:
    res = client.post(
        "/api/auth/signup", json={"name": "A", "email": "nocsrf@example.com", "password": DEFAULT_PASSWORD}
    )
    assert res.status_code == 403
    assert res.json()["error"]["code"] == "CSRF_FAILED"
    assert db.scalar(select(User).where(User.email == "nocsrf@example.com")) is None


def test_post_with_wrong_csrf_token_is_rejected(client: TestClient) -> None:
    signup(client, "csrf@example.com")
    res = client.post("/api/auth/logout", headers={CSRF_HEADER: "not-the-cookie-value"})
    assert res.status_code == 403
    assert client.get("/api/auth/me").status_code == 200  # logout did NOT happen


def test_post_from_a_foreign_origin_is_rejected_even_with_a_valid_token(client: TestClient) -> None:
    signup(client, "origin@example.com")
    headers = {**csrf_headers(client), "Origin": "https://evil.example"}
    assert client.post("/api/auth/logout", headers=headers).status_code == 403


def test_post_from_our_own_origin_is_allowed(client: TestClient) -> None:
    signup(client, "ours@example.com")
    headers = {**csrf_headers(client), "Origin": get_settings().allowed_origins[0]}
    assert client.post("/api/auth/logout", headers=headers).status_code == 204


def test_login_needs_csrf_too(client: TestClient) -> None:
    """Stops 'login CSRF', where an attacker silently logs the victim into the attacker's account."""
    signup(client, "lcsrf@example.com")
    client.cookies.clear()
    res = client.post("/api/auth/login", json={"email": "lcsrf@example.com", "password": DEFAULT_PASSWORD})
    assert res.status_code == 403


def test_login_rotates_the_csrf_token(client: TestClient) -> None:
    before = csrf_headers(client)[CSRF_HEADER]
    signup(client, "rotate@example.com")
    assert client.cookies.get(CSRF_COOKIE) != before


# ---------------------------------------------------------------- rate limiting


def test_login_is_rate_limited_per_ip_and_email(client: TestClient) -> None:
    signup(client, "brute@example.com")
    client.cookies.clear()
    for _ in range(5):
        assert login(client, "brute@example.com", "wrong-password-1").status_code == 401

    res = login(client, "brute@example.com")  # even the CORRECT password is refused now
    assert res.status_code == 429
    assert res.json()["error"]["code"] == "RATE_LIMITED"
    assert int(res.headers["Retry-After"]) >= 1


def test_login_is_rate_limited_per_account_across_ips(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    """Simulates many IPs by lifting the per-IP limit; the per-account limit must still stop it."""
    settings = get_settings()
    monkeypatch.setattr(settings, "login_limit_per_ip_and_email", 1000)
    monkeypatch.setattr(settings, "login_limit_per_email", 3)
    for _ in range(3):
        assert login(client, "target@example.com", "guess-12345").status_code == 401
    assert login(client, "target@example.com", "guess-12345").status_code == 429


def test_failed_attempts_still_count_after_the_request_fails(client: TestClient, db: Session) -> None:
    """The counter commits in its own transaction, so a failed login can't roll back its own count."""
    for _ in range(3):
        login(client, "ghost@example.com", "wrong-password-1")
    counts = db.scalars(select(RateLimitBucket.count)).all()
    assert sorted(counts) == [3, 3]  # one bucket per IP+email, one per email


def test_rate_limit_table_stores_no_personal_data(client: TestClient, db: Session) -> None:
    login(client, "private@example.com", "wrong-password-1")
    keys = db.scalars(select(RateLimitBucket.key)).all()
    assert keys and all("private@example.com" not in k and "testclient" not in k for k in keys)


# ---------------------------------------------------------------- authorization basics


def test_role_change_takes_effect_on_the_next_request(client: TestClient, db: Session) -> None:
    signup(client, "promote@example.com")
    assert client.get("/api/auth/me").json()["role"] == "user"
    db.execute(text("UPDATE users SET role = 'admin' WHERE email = 'promote@example.com'"))
    db.commit()
    assert client.get("/api/auth/me").json()["role"] == "admin"


def test_require_admin_blocks_normal_users() -> None:
    user = CurrentUser(id=1, name="U", email="u@example.com", role="user", session_id=1)
    with pytest.raises(AppError) as err:
        require_admin(user)
    assert err.value.status_code == 403
    admin = CurrentUser(id=2, name="A", email="a@example.com", role="admin", session_id=2)
    assert require_admin(admin) is admin


def test_weak_old_hash_is_upgraded_on_login(client: TestClient, db: Session) -> None:
    signup(client, "legacy@example.com")
    weak_hash = PasswordHasher(time_cost=1, memory_cost=8192, parallelism=1).hash(DEFAULT_PASSWORD)
    db.execute(text("UPDATE users SET password_hash = :h"), {"h": weak_hash})
    db.commit()
    client.cookies.clear()

    assert login(client, "legacy@example.com").status_code == 200
    new_hash = db.scalar(text("SELECT password_hash FROM users"))
    assert new_hash != weak_hash and "m=65536" in new_hash


# ---------------------------------------------------------------- security headers


def test_security_headers_on_api_responses(client: TestClient) -> None:
    res = client.get("/api/health")
    assert res.headers["X-Content-Type-Options"] == "nosniff"
    assert res.headers["X-Frame-Options"] == "DENY"
    assert res.headers["Cache-Control"] == "no-store"
    assert "default-src 'none'" in res.headers["Content-Security-Policy"]
