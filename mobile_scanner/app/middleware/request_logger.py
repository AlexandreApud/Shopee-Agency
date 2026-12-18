"""
ASGI/Starlette HTTP middleware that logs every incoming request, response status,
client IP address, execution latency in milliseconds, and unhandled exceptions
into the Docker log stream and persistent log files.
"""

import time
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

from app.utils.logging_setup import record_event


class RequestLoggingMiddleware(BaseHTTPMiddleware):
    """Captures request/response telemetry and unexpected server errors."""

    async def dispatch(self, request: Request, call_next) -> Response:
        start_time = time.perf_counter()
        client_ip = request.client.host if request.client else "unknown"
        path = request.url.path
        method = request.method

        try:
            response = await call_next(request)
        except Exception as exc:
            elapsed_ms = round((time.perf_counter() - start_time) * 1000.0, 2)
            record_event(
                event_type="http_exception",
                message=f"{method} {path} raised unhandled {type(exc).__name__}: {exc}",
                level="ERROR",
                details={
                    "method": method,
                    "path": path,
                    "client_ip": client_ip,
                    "latency_ms": elapsed_ms,
                    "error_type": type(exc).__name__,
                },
            )
            raise

        elapsed_ms = round((time.perf_counter() - start_time) * 1000.0, 2)
        # Prevent iOS Safari from serving stale cached JS/CSS modules after container updates
        if path == "/" or path.startswith("/static/"):
            response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
            response.headers["Pragma"] = "no-cache"

        # Skip noisy static asset 200 OK entries to keep operational logs clean, but always log errors
        is_static_ok = path.startswith("/static/") and response.status_code < 400
        if not is_static_ok:
            severity = "ERROR" if response.status_code >= 500 else ("WARNING" if response.status_code >= 400 else "INFO")
            record_event(
                event_type="http_request",
                message=f"{method} {path} -> {response.status_code} ({elapsed_ms} ms)",
                level=severity,
                details={
                    "method": method,
                    "path": path,
                    "status_code": response.status_code,
                    "client_ip": client_ip,
                    "latency_ms": elapsed_ms,
                },
            )

        return response
