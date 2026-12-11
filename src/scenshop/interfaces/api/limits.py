"""Request body size limits, enforced before the body is read into memory or onto disk.

Without this, a client can stream far more than ``max_upload_mb`` and the server would spool all of
it to a temporary file before the upload handler gets to count bytes. The limit is checked on the
declared ``Content-Length`` and again on the bytes that actually arrive (chunked uploads).
"""

import json
from collections.abc import Awaitable, Callable, MutableMapping
from typing import Any

Scope = MutableMapping[str, Any]
Message = MutableMapping[str, Any]
Receive = Callable[[], Awaitable[Message]]
Send = Callable[[Message], Awaitable[None]]
App = Callable[[Scope, Receive, Send], Awaitable[None]]

OVERHEAD_BYTES = 1024 * 1024  # multipart framing and the other form fields
JSON_LIMIT_BYTES = 16 * 1024 * 1024  # the largest legitimate JSON body is a long transcript edit
_PROBLEM = {
    "type": "about:blank",
    "title": "Payload too large",
    "status": 413,
    "code": "upload_too_large",
    "retryable": False,
}


class BodyLimitMiddleware:
    """Pure ASGI middleware: ``POST /v1/media`` may carry an upload, everything else stays small."""

    def __init__(self, app: App, *, upload_limit_bytes: int) -> None:
        self.app = app
        self.upload_limit = upload_limit_bytes + OVERHEAD_BYTES

    def _limit_for(self, scope: Scope) -> int:
        is_upload = scope["method"] == "POST" and scope["path"].rstrip("/") == "/v1/media"
        return self.upload_limit if is_upload else JSON_LIMIT_BYTES

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["method"] in {"GET", "HEAD", "OPTIONS", "DELETE"}:
            await self.app(scope, receive, send)
            return
        limit = self._limit_for(scope)
        declared = dict(scope["headers"]).get(b"content-length")
        if declared is not None and declared.isdigit() and int(declared) > limit:
            await self._reject(send)
            return

        seen = 0
        started = False  # the application began its own response
        refused = False  # we answered 413 ourselves

        async def counting_receive() -> Message:
            nonlocal seen, refused
            message = await receive()
            if message["type"] == "http.request" and not refused:
                seen += len(message.get("body", b""))
                if seen > limit:
                    refused = True
                    if not started:
                        await self._reject(send)
                    return {"type": "http.disconnect"}  # make the application stop reading
            return message

        async def tracking_send(message: Message) -> None:
            nonlocal started
            if refused:
                return  # the 413 has been sent: whatever the application says now is moot
            started = started or message["type"] == "http.response.start"
            await send(message)

        await self.app(scope, counting_receive, tracking_send)

    @staticmethod
    async def _reject(send: Send) -> None:
        body = json.dumps(_PROBLEM).encode()
        await send(
            {
                "type": "http.response.start",
                "status": 413,
                "headers": [
                    (b"content-type", b"application/problem+json"),
                    (b"content-length", str(len(body)).encode()),
                    (b"connection", b"close"),
                ],
            }
        )
        await send({"type": "http.response.body", "body": body})
