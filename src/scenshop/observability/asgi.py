"""One span per API request: method, route template, status and timing. Nothing else.

Logfire ships a FastAPI integration, but it patches FastAPI's dependency solver and breaks
FastAPI's lifespan dependencies at start-up, and it records request arguments, which for this API
means dialogue text. This middleware sees only what it needs: it never reads the body, headers or
query string, and failures go through :func:`scenshop.observability.tracing.span`, so exceptions
are recorded sanitized.
"""

from typing import Any

from scenshop.observability.tracing import span


class RequestSpans:
    """Pure ASGI middleware (not ``BaseHTTPMiddleware``, so streaming responses stay streaming)."""

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        # SSE streams stay open for minutes: one endless span would be useless
        if scope["type"] != "http" or str(scope.get("path", "")).endswith("/events"):
            await self.app(scope, receive, send)
            return
        status = 0

        async def capture(message: dict[str, Any]) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = int(message["status"])
            await send(message)

        with span("http {method}", method=scope["method"]) as current:
            try:
                await self.app(scope, receive, capture)
            except BaseException:
                if status == 0:  # the 500 page is produced further out, after this exception
                    status = 500
                raise
            finally:
                route = scope.get("route")
                current.set_attribute("http.route", getattr(route, "path", "unmatched"))
                current.set_attribute("http.status_code", status)
                if status >= 500:
                    current.set_level("error")
