"""The two cookies PaisaFlow uses, and how they are set and cleared.

The "__Host-" name prefix is enforced by browsers: such a cookie must be Secure, Path=/, and have NO
Domain attribute. So a sibling subdomain (or a plain-HTTP page) can't plant or overwrite it.
"""

from fastapi import Response

from app.core.config import get_settings

SESSION_COOKIE = "__Host-pf_session"  # httpOnly: JavaScript can't read it, so XSS can't steal it
CSRF_COOKIE = "__Host-pf_csrf"  # readable by JavaScript on our own site, which copies it into a header
CSRF_HEADER = "X-CSRF-Token"


def _set(response: Response, name: str, value: str, *, http_only: bool) -> None:
    response.set_cookie(
        name,
        value,
        max_age=get_settings().session_absolute_ttl_hours * 3600,
        path="/",
        secure=True,
        httponly=http_only,
        samesite="lax",
    )


def set_session_cookie(response: Response, token: str) -> None:
    _set(response, SESSION_COOKIE, token, http_only=True)


def set_csrf_cookie(response: Response, token: str) -> None:
    _set(response, CSRF_COOKIE, token, http_only=False)  # on purpose: the frontend must read it


def clear_auth_cookies(response: Response) -> None:
    for name, http_only in ((SESSION_COOKIE, True), (CSRF_COOKIE, False)):
        response.delete_cookie(name, path="/", secure=True, httponly=http_only, samesite="lax")
