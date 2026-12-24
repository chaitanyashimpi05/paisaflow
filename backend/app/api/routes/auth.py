from fastapi import APIRouter, Depends, Request, Response, status
from sqlalchemy.orm import Session

from app.api.deps import CurrentUser, get_current_user
from app.core.config import get_settings
from app.core.cookies import CSRF_COOKIE, SESSION_COOKIE, clear_auth_cookies, set_csrf_cookie, set_session_cookie
from app.core.db import get_db
from app.core.security import new_token
from app.schemas.auth import CsrfOut, LoginRequest, SignupRequest, UserOut
from app.services import auth_service, rate_limit

router = APIRouter(prefix="/auth", tags=["auth"])


def _client_ip(request: Request) -> str:
    # Behind a reverse proxy this would come from a trusted X-Forwarded-For (see the deployment guide).
    return request.client.host if request.client else "unknown"


def _start_session(response: Response, session_token: str) -> None:
    set_session_cookie(response, session_token)
    # A fresh CSRF token for the new session.
    set_csrf_cookie(response, new_token())


@router.get("/csrf", response_model=CsrfOut)
def get_csrf_token(request: Request, response: Response) -> CsrfOut:
    """The frontend calls this once on page load, before the first POST (even before login)."""
    token = request.cookies.get(CSRF_COOKIE) or new_token()
    set_csrf_cookie(response, token)
    return CsrfOut(csrf_token=token)


@router.post("/signup", response_model=UserOut, status_code=status.HTTP_201_CREATED)
def signup(body: SignupRequest, request: Request, response: Response, db: Session = Depends(get_db)) -> UserOut:
    s = get_settings()
    rate_limit.hit("signup", rate_limit.rate_key(_client_ip(request)), s.signup_limit_per_ip, s.signup_window_per_ip_seconds)

    user, token = auth_service.signup(
        db, name=body.name, email=body.email, password=body.password, user_agent=request.headers.get("user-agent")
    )
    _start_session(response, token)
    return UserOut(id=user.id, name=user.name, email=user.email, role=user.role)


@router.post("/login", response_model=UserOut)
def login(body: LoginRequest, request: Request, response: Response, db: Session = Depends(get_db)) -> UserOut:
    s = get_settings()
    # Two limits: one per (IP + account), and one per account from anywhere (stops attacks spread over many IPs).
    rate_limit.hit(
        "login_ip_email",
        rate_limit.rate_key(_client_ip(request), body.email),
        s.login_limit_per_ip_and_email,
        s.login_window_ip_and_email_seconds,
    )
    rate_limit.hit("login_email", rate_limit.rate_key(body.email), s.login_limit_per_email, s.login_window_per_email_seconds)

    user, token = auth_service.login(
        db, email=body.email, password=body.password, user_agent=request.headers.get("user-agent")
    )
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
