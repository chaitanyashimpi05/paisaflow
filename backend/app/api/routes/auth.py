from fastapi import APIRouter, Depends, Request, Response, status
from sqlalchemy.orm import Session

from app.api.deps import CurrentUser, client_ip, get_current_user
from app.core.config import get_settings
from app.core.cookies import SESSION_COOKIE, clear_auth_cookies, set_csrf_cookie, set_session_cookie
from app.core.db import get_db
from app.core.errors import AppError
from app.core.security import new_token
from app.schemas.auth import CsrfOut, LoginRequest, SignupRequest, UserOut
from app.services import auth_service, rate_limit

router = APIRouter(prefix="/auth", tags=["auth"])


def _start_session(response: Response, session_token: str) -> None:
    set_session_cookie(response, session_token)
    # A fresh CSRF token for the new session.
    set_csrf_cookie(response, new_token())


@router.get("/csrf", response_model=CsrfOut)
def get_csrf_token(response: Response) -> CsrfOut:
    """The frontend calls this once on page load, before the first POST (even before login).

    Always a NEW token: we never adopt a value the browser sends us, because someone else may have planted it.
    """
    token = new_token()
    set_csrf_cookie(response, token)
    return CsrfOut(csrf_token=token)


@router.post("/signup", response_model=UserOut, status_code=status.HTTP_201_CREATED)
def signup(body: SignupRequest, request: Request, response: Response, db: Session = Depends(get_db)) -> UserOut:
    s = get_settings()
    rate_limit.hit("signup", rate_limit.rate_key(client_ip(request)), s.signup_limit_per_ip, s.signup_window_per_ip_seconds)

    user, token = auth_service.signup(
        db,
        name=body.name,
        email=body.email,
        password=body.password,
        user_agent=request.headers.get("user-agent"),
        previous_token=request.cookies.get(SESSION_COOKIE),
    )
    _start_session(response, token)
    return UserOut(id=user.id, name=user.name, email=user.email, role=user.role)


@router.post("/login", response_model=UserOut)
def login(body: LoginRequest, request: Request, response: Response, db: Session = Depends(get_db)) -> UserOut:
    s = get_settings()
    ip = client_ip(request)
    pair = rate_limit.rate_key(ip, body.email)
    account = rate_limit.rate_key(body.email)
    ip_key = rate_limit.rate_key(ip)
    account_window = s.login_failure_window_per_email_seconds

    # 1. Per (IP, account): every attempt counts, atomically, BEFORE the password check.
    rate_limit.hit("login_ip_email", pair, s.login_limit_per_ip_and_email, s.login_window_ip_and_email_seconds)

    # 2. Per IP, any account: only FAILED logins count (real users behind one shared IP log in fine).
    #    Checked before and counted after the password check, so a burst of parallel requests can overshoot
    #    by however many are in flight. Fine for a soft, high limit; the strict limits below are atomic.
    if rate_limit.peek("login_fail_ip", ip_key, s.login_failure_window_per_ip_seconds) >= s.login_failure_limit_per_ip:
        raise rate_limit.too_many(s.login_failure_window_per_ip_seconds)

    # 3. Account under attack (many failed logins from anywhere)? Then two stricter limits apply, both
    #    counted atomically BEFORE the password check, so parallel requests can't slip past:
    #    - each IP gets a few tries: the owner can mistype and still get in, an attacker's IP can't keep guessing
    #    - a total cap for the account: even 10,000 botnet IPs get only this many guesses per window
    #    Known trade-off: an attacker who spends the whole cap can block the account until the window ends.
    #    Real systems add a CAPTCHA or an email unlock link here.
    if rate_limit.peek("login_fail_email", account, account_window) >= s.login_failure_limit_per_email:
        rate_limit.hit("login_attack_email", account, s.login_attack_cap_per_email, account_window)
        rate_limit.hit("login_attack_ip_email", pair, s.login_attack_tries_per_ip, account_window)

    try:
        user, token = auth_service.login(
            db,
            email=body.email,
            password=body.password,
            user_agent=request.headers.get("user-agent"),
            previous_token=request.cookies.get(SESSION_COOKIE),
        )
    except AppError as exc:
        if exc.code == "INVALID_CREDENTIALS":
            # Committed in their own transactions, so they stick even though this request fails.
            rate_limit.record("login_fail_email", account, account_window)
            rate_limit.record("login_fail_ip", ip_key, s.login_failure_window_per_ip_seconds)
        raise

    _start_session(response, token)
    return UserOut(id=user.id, name=user.name, email=user.email, role=user.role)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(request: Request, db: Session = Depends(get_db)) -> Response:
    """Safe to call twice. Revokes the session server-side, then clears both cookies."""
    auth_service.logout(db, request.cookies.get(SESSION_COOKIE))
    response = Response(status_code=status.HTTP_204_NO_CONTENT)
    clear_auth_cookies(response)
    return response


@router.get("/me", response_model=UserOut)
def me(user: CurrentUser = Depends(get_current_user)) -> UserOut:
    return UserOut(id=user.id, name=user.name, email=user.email, role=user.role)
