"""CSRF protection for every state-changing request (POST, PUT, PATCH, DELETE).

The attack: a malicious site makes your browser POST to PaisaFlow. The browser attaches your
session cookie automatically, so the server would think you sent it.

Three layers stop it:
1. SameSite=Lax cookies: browsers don't send them on cross-site POSTs.
2. Origin check: if the browser says the request came from another site, reject it.
3. Double-submit token: the request must carry an X-CSRF-Token header equal to the pf_csrf
   cookie. Another site can't read our cookie, so it can't build that header.

This runs as middleware, so a new endpoint is protected automatically and can't forget it.
"""

import hmac
import logging
from collections.abc import Awaitable, Callable

from fastapi import Request, Response

from app.core.config import get_settings
from app.core.cookies import CSRF_COOKIE, CSRF_HEADER
from app.core.errors import error_response

logger = logging.getLogger("paisaflow.csrf")
SAFE_METHODS = {"GET", "HEAD", "OPTIONS", "TRACE"}


def _tokens_match(cookie: str | None, header: str | None) -> bool:
    if not cookie or not header:
        return False
    # Constant-time compare, so the check doesn't leak how many characters matched.
    return hmac.compare_digest(cookie.encode(), header.encode())


async def csrf_middleware(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
    if request.method not in SAFE_METHODS and request.url.path.startswith("/api/"):
        origin = request.headers.get("origin")
        if origin is not None and origin not in get_settings().allowed_origins:
            logger.warning("csrf_rejected", extra={"fields": {"reason": "origin", "path": request.url.path}})
            return error_response(403, "CSRF_FAILED", "This request came from a site we don't trust.")
        if not _tokens_match(request.cookies.get(CSRF_COOKIE), request.headers.get(CSRF_HEADER)):
            logger.warning("csrf_rejected", extra={"fields": {"reason": "token", "path": request.url.path}})
            return error_response(403, "CSRF_FAILED", "Your security token is missing or out of date. Refresh the page and try again.")
    return await call_next(request)
