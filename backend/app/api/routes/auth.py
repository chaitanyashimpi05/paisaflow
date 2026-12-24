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

    # 1. Every attempt counts, BEFORE checking the password (so parallel guesses can't all slip through):
    #    - per IP, whatever the email: stops one machine trying a few passwords on thousands of accounts
    #    - per (IP, account)
    rate_limit.hit("login_ip", rate_limit.rate_key(ip), s.login_limit_per_ip, s.login_window_per_ip_seconds)
    rate_limit.hit("login_ip_email", pair, s.login_limit_per_ip_and_email, s.login_window_ip_and_email_seconds)

    # 2. Account under attack? (many FAILED logins from anywhere). Block IPs that already failed for it,
    #    but let a new IP try: an attacker can't lock the real owner out just by guessing wrong on purpose.
    window = s.login_failure_window_per_email_seconds
    if (
        rate_limit.peek("login_fail_email", account, window) >= s.login_failure_limit_per_email
        and rate_limit.peek("login_fail_ip_email", pair, window) >= 1
    ):
        raise rate_limit.too_many(window)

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
            rate_limit.record("login_fail_email", account, window)
            rate_limit.record("login_fail_ip_email", pair, window)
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
