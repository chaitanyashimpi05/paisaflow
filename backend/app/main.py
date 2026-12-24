"""FastAPI app factory: logging, request IDs, security headers, CSRF, error handlers, routers."""

import logging
import re
import time
import uuid
from collections.abc import Awaitable, Callable

from fastapi import FastAPI, Request, Response

from app.api.routes import admin, auth, health, transactions, transfers, wallet
from app.core.config import get_settings
from app.core.csrf import csrf_middleware
from app.core.errors import register_error_handlers
from app.core.logging import configure_logging, request_id_var

access_logger = logging.getLogger("paisaflow.access")

# Accept a caller-supplied request ID only if it looks safe (stops log injection).
_SAFE_REQUEST_ID = re.compile(r"^[A-Za-z0-9\-]{8,64}$")

NextCall = Callable[[Request], Awaitable[Response]]


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_level)

    app = FastAPI(
        title="PaisaFlow API",
        version="0.4.0",
        description="Demo-money digital wallet. No real payments.",
        docs_url="/api/docs",
        openapi_url="/api/openapi.json",
        redoc_url=None,
    )

    # Middleware order: the LAST one added runs FIRST (outermost).
    # A request passes: request_context → security_headers → csrf → route.

    app.middleware("http")(csrf_middleware)

    @app.middleware("http")
    async def security_headers(request: Request, call_next: NextCall) -> Response:
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["X-Frame-Options"] = "DENY"
        if request.url.path.startswith("/api/") and not request.url.path.startswith("/api/docs"):
            # JSON API responses: never cache (they hold personal data) and never render as a page.
            response.headers["Cache-Control"] = "no-store"
            response.headers["Content-Security-Policy"] = "default-src 'none'; frame-ancestors 'none'"
        if settings.app_env == "production":
            response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        return response

    @app.middleware("http")
    async def request_context(request: Request, call_next: NextCall) -> Response:
        incoming = request.headers.get("x-request-id", "")
        request_id = incoming if _SAFE_REQUEST_ID.match(incoming) else uuid.uuid4().hex
        token = request_id_var.set(request_id)
        start = time.perf_counter()
        status = 500
        try:
            response = await call_next(request)
            status = response.status_code
            response.headers["X-Request-ID"] = request_id
            return response
        finally:
            access_logger.info(
                "request",
                extra={
                    "fields": {
                        "method": request.method,
                        "path": request.url.path,
                        "status": status,
                        "duration_ms": round((time.perf_counter() - start) * 1000, 1),
                    }
                },
            )
            request_id_var.reset(token)

    register_error_handlers(app)
    app.include_router(health.router, prefix="/api")
    app.include_router(auth.router, prefix="/api")
    app.include_router(wallet.router, prefix="/api")
    app.include_router(transfers.router, prefix="/api")
    app.include_router(transactions.router, prefix="/api")
    app.include_router(admin.router, prefix="/api")
    return app


app = create_app()
