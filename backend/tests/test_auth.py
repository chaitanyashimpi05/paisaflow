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


def _with_cookie(name: str, value: str) -> dict[str, str]:
    """Send exactly this cookie, ignoring the client's cookie jar (an explicit Cookie header wins).

    Used to replay a stolen or planted cookie. Tests that use it also check the cookie WORKS when it
    should, so we know it really reached the server.
    """
    return {"Cookie": f"{name}={value}"}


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
    stolen = _with_cookie(SESSION_COOKIE, client.cookies.get(SESSION_COOKIE))
    assert client.get("/api/auth/me", headers=stolen).status_code == 200  # the copied cookie works... for now

    assert logout(client).status_code == 204
    assert client.get("/api/auth/me").status_code == 401

    # Someone who copied the cookie before logout can't use it either.
    assert client.get("/api/auth/me", headers=stolen).status_code == 401
    assert db.scalar(text("SELECT revoked_at IS NOT NULL FROM sessions")) is True


def test_logging_in_as_someone_else_kills_the_previous_session(client: TestClient) -> None:
    """Review finding #4: on a shared computer, A's session must die when B logs in, not just be overwritten."""
    signup(client, "first@example.com")
    first = _with_cookie(SESSION_COOKIE, client.cookies.get(SESSION_COOKIE))
    assert client.get("/api/auth/me", headers=first).status_code == 200  # control: the cookie really works

    signup(client, "second@example.com")  # same browser, new account
    assert client.get("/api/auth/me", headers=first).status_code == 401

    client.cookies.clear()
    signup(client, "third@example.com")
    third = _with_cookie(SESSION_COOKIE, client.cookies.get(SESSION_COOKIE))
    assert login(client, "second@example.com").status_code == 200  # third's browser now logs in as second
    assert client.get("/api/auth/me", headers=third).status_code == 401
    assert client.get("/api/auth/me").json()["email"] == "second@example.com"


def test_logout_twice_is_safe(client: TestClient) -> None:
    signup(client, "twice@example.com")
    assert logout(client).status_code == 204
    assert logout(client).status_code == 204


def test_a_made_up_session_cookie_is_rejected(client: TestClient) -> None:
    signup(client, "real-session@example.com")
    assert client.get("/api/auth/me", headers=_with_cookie(SESSION_COOKIE, "guessed-token")).status_code == 401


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


def test_csrf_endpoint_never_adopts_a_planted_token(client: TestClient) -> None:
    """Review finding #5: if someone planted a known CSRF cookie, /csrf must replace it, not keep it."""
    res = client.get("/api/auth/csrf", headers=_with_cookie(CSRF_COOKIE, "attacker-knows-this"))
    new_token = res.json()["csrf_token"]
    assert new_token != "attacker-knows-this"
    # The server overwrites the browser's cookie with the new value.
    assert _set_cookie_header(res, CSRF_COOKIE).startswith(f"{CSRF_COOKIE}={new_token}".lower())


def test_cookies_use_the_host_prefix_and_no_domain(client: TestClient) -> None:
    """__Host- cookies must be Secure, Path=/ and have no Domain, so subdomains can't plant or overwrite them."""
    res = signup(client, "hostprefix@example.com")
    for name in (SESSION_COOKIE, CSRF_COOKIE):
        assert name.startswith("__Host-")
        header = _set_cookie_header(res, name)
        assert "secure" in header and "path=/" in header and "domain=" not in header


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


def _from_ip(ip: str) -> dict[str, str]:
    """Pretend the request came through our proxy from `ip` (needs trusted_proxy_count=1)."""
    return {"X-Forwarded-For": ip}


def _login_from(client: TestClient, ip: str, email: str, password: str = DEFAULT_PASSWORD):
    return client.post(
        "/api/auth/login",
        json={"email": email, "password": password},
        headers={**csrf_headers(client), **_from_ip(ip)},
    )


@pytest.fixture
def behind_proxy(monkeypatch: pytest.MonkeyPatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "trusted_proxy_count", 1)
    return settings


@pytest.fixture
def under_attack_rules(behind_proxy, monkeypatch: pytest.MonkeyPatch):
    """Small numbers so the tests stay quick: 3 failures = under attack, 2 tries per IP, 6 in total."""
    monkeypatch.setattr(behind_proxy, "login_limit_per_ip_and_email", 1000)  # isolate the per-account rules
    monkeypatch.setattr(behind_proxy, "login_failure_limit_per_email", 3)
    monkeypatch.setattr(behind_proxy, "login_attack_tries_per_ip", 2)
    monkeypatch.setattr(behind_proxy, "login_attack_cap_per_email", 6)
    return behind_proxy


def _put_under_attack(client: TestClient, email: str) -> None:
    for i in range(3):
        assert _login_from(client, f"6.6.6.{i}", email, "guess-12345").status_code == 401


def test_under_attack_the_attackers_ip_runs_out_of_tries(client: TestClient, under_attack_rules) -> None:
    signup(client, "target@example.com")
    client.cookies.clear()
    _put_under_attack(client, "target@example.com")

    codes = [_login_from(client, "6.6.6.0", "target@example.com", "guess-x").status_code for _ in range(3)]
    assert codes == [401, 401, 429]  # 2 tries, then blocked


def test_attacker_cannot_lock_the_real_owner_out(client: TestClient, under_attack_rules) -> None:
    """Failing on purpose must not stop the owner logging in from their own device."""
    signup(client, "victim@example.com")
    client.cookies.clear()
    _put_under_attack(client, "victim@example.com")

    assert _login_from(client, "203.0.113.7", "victim@example.com").status_code == 200


def test_owner_can_mistype_once_during_an_attack(client: TestClient, under_attack_rules) -> None:
    """PR #2 review: one typo from the owner's IP must not block them for the rest of the window."""
    signup(client, "typo@example.com")
    client.cookies.clear()
    _put_under_attack(client, "typo@example.com")

    assert _login_from(client, "203.0.113.7", "typo@example.com", "oops-typo").status_code == 401
    assert _login_from(client, "203.0.113.7", "typo@example.com").status_code == 200


def test_botnet_with_many_ips_hits_a_total_cap(client: TestClient, under_attack_rules) -> None:
    """PR #2 review: one guess from each of 10,000 IPs must still be bounded per account."""
    _put_under_attack(client, "rich@example.com")
    codes = [_login_from(client, f"10.1.0.{i}", "rich@example.com", "guess-x").status_code for i in range(8)]
    assert codes.count(401) == 6  # the cap
    assert codes[6:] == [429, 429]


def test_parallel_requests_cannot_slip_past_the_per_ip_tries(under_attack_rules) -> None:
    """PR #2 review: the under-attack counters must be atomic, not read-then-write."""
    with TestClient(app, base_url="https://testserver") as setup_client:
        _put_under_attack(setup_client, "parallel@example.com")

    def attempt(_: int) -> int:
        with TestClient(app, base_url="https://testserver") as c:
            return _login_from(c, "8.8.8.8", "parallel@example.com", "guess-x").status_code

    with ThreadPoolExecutor(max_workers=6) as pool:
        codes = list(pool.map(attempt, range(6)))
    assert codes.count(401) == 2 and codes.count(429) == 4


def test_one_ip_cannot_spray_passwords_across_many_accounts(client: TestClient, monkeypatch) -> None:
    """A per-IP limit on failures that doesn't depend on the email."""
    monkeypatch.setattr(get_settings(), "login_failure_limit_per_ip", 3)
    for i in range(3):
        assert login(client, f"user{i}@example.com", "Password1!").status_code == 401
    assert login(client, "user99@example.com", "Password1!").status_code == 429


def test_many_real_users_behind_one_shared_ip_can_log_in(client: TestClient, monkeypatch) -> None:
    """PR #2 review: successful logins don't use up the per-IP limit (mobile NAT, office, campus Wi-Fi)."""
    monkeypatch.setattr(get_settings(), "login_failure_limit_per_ip", 3)
    for i in range(6):
        signup(client, f"nat{i}@example.com")
    client.cookies.clear()
    assert [login(client, f"nat{i}@example.com").status_code for i in range(6)] == [200] * 6


def test_forwarded_for_is_ignored_without_a_trusted_proxy(client: TestClient, monkeypatch) -> None:
    """Otherwise an attacker could dodge the per-IP limit by sending a fake X-Forwarded-For each time."""
    monkeypatch.setattr(get_settings(), "login_failure_limit_per_ip", 2)
    codes = [_login_from(client, f"10.0.0.{i}", f"u{i}@example.com", "Password1!").status_code for i in range(3)]
    assert codes == [401, 401, 429]


def test_forwarded_for_is_used_behind_a_trusted_proxy(client: TestClient, behind_proxy, monkeypatch) -> None:
    """Behind a proxy, users must not all share the proxy's IP bucket."""
    monkeypatch.setattr(behind_proxy, "login_failure_limit_per_ip", 2)
    codes = [_login_from(client, f"10.0.0.{i}", f"u{i}@example.com", "Password1!").status_code for i in range(3)]
    assert codes == [401, 401, 401]


def test_only_the_proxy_added_hop_is_trusted(client: TestClient, behind_proxy, monkeypatch) -> None:
    """With one proxy, the client can prepend fake hops; only the right-most (added by our proxy) counts."""
    monkeypatch.setattr(behind_proxy, "login_failure_limit_per_ip", 2)
    codes = [_login_from(client, f"1.1.1.{i}, 9.9.9.9", f"v{i}@example.com", "Password1!").status_code for i in range(3)]
    assert codes == [401, 401, 429]  # all three really came from 9.9.9.9


def test_failed_attempts_still_count_after_the_request_fails(client: TestClient, db: Session) -> None:
    """Counters commit in their own transaction, so a failed login can't roll back its own count."""
    for _ in range(3):
        login(client, "ghost@example.com", "wrong-password-1")
    rows = db.execute(select(RateLimitBucket.key, RateLimitBucket.count)).all()
    # Sum per scope: if the 3 attempts straddle a window boundary (e.g. 12:05:59 / 12:06:00),
    # the count is split across two rows, and that's correct behaviour, not a lost attempt.
    counts: dict[str, int] = {}
    for key, count in rows:
        scope = key.split(":")[0]
        counts[scope] = counts.get(scope, 0) + count
    assert counts == {"login_ip_email": 3, "login_fail_email": 3, "login_fail_ip": 3}


def test_old_rate_limit_rows_are_cleaned_up(client: TestClient, db: Session) -> None:
    """Review finding #7: rows for keys never seen again must not pile up forever."""
    db.execute(
        text(
            "INSERT INTO rate_limit_buckets (key, window_start, count) "
            "SELECT 'stale:' || g, now() - interval '2 days', 1 FROM generate_series(1, 50) g"
        )
    )
    db.commit()
    login(client, "someone@example.com", "wrong-password-1")
    assert db.scalar(text("SELECT count(*) FROM rate_limit_buckets WHERE key LIKE 'stale:%'")) == 0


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
