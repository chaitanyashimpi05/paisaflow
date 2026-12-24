"""The two cookies PaisaFlow uses, and how they are set and cleared."""

from fastapi import Response

from app.core.config import get_settings

SESSION_COOKIE = "pf_session"  # httpOnly: JavaScript can't read it, so XSS can't steal it
CSRF_COOKIE = "pf_csrf"  # readable by JavaScript on our own site, which copies it into a header
CSRF_HEADER = "X-CSRF-Token"


def set_session_cookie(response: Response, token: str) -> None:
    settings = get_settings()
    response.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=settings.session_absolute_ttl_hours * 3600,
        path="/",
        secure=settings.cookie_secure,
        httponly=True,
        samesite="lax",
    )


def set_csrf_cookie(response: Response, token: str) -> None:
    settings = get_settings()
    response.set_cookie(
        CSRF_COOKIE,
        token,
        max_age=settings.session_absolute_ttl_hours * 3600,
        path="/",
        secure=settings.cookie_secure,
        httponly=False,  # on purpose: the frontend must read it
        samesite="lax",
    )


def clear_auth_cookies(response: Response) -> None:
    settings = get_settings()
    for name, http_only in ((SESSION_COOKIE, True), (CSRF_COOKIE, False)):
        response.delete_cookie(name, path="/", secure=settings.cookie_secure, httponly=http_only, samesite="lax")
