"""Caps the size of every request body.

Without a cap, one request can make the API buffer and parse an
arbitrarily large JSON document (memory and CPU) or store megabytes in a
text column. No endpoint needs more than 1 MiB: JSON bodies are small and
the largest upload, a captive-portal logo, is capped at 512 KiB by its own
route (app.core.images.MAX_LOGO_BYTES).

A declared Content-Length over the cap is refused before the app runs. A
chunked body without a length is counted as it streams and refused as
soon as it passes the cap.
"""

from __future__ import annotations

from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.errors import ApiError

MAX_REQUEST_BODY_BYTES = 1024 * 1024


class RequestBodyTooLargeError(ApiError):
    def __init__(self) -> None:
        super().__init__(
            code="payload_too_large",
            message="The request body is too large.",
            status_code=413,
        )


def _too_large_response() -> JSONResponse:
    return JSONResponse(
        status_code=413,
        content={
            "success": False,
            "error": {"code": "payload_too_large", "message": "The request body is too large."},
        },
    )


class BodySizeLimitMiddleware:
    def __init__(self, app: ASGIApp, *, max_bytes: int = MAX_REQUEST_BODY_BYTES) -> None:
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        for name, value in scope.get("headers", []):
            if name == b"content-length":
                try:
                    declared = int(value)
                except ValueError:
                    declared = -1
                if declared < 0 or declared > self.max_bytes:
                    await _too_large_response()(scope, receive, send)
                    return

        received = 0

        async def limited_receive() -> Message:
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > self.max_bytes:
                    raise RequestBodyTooLargeError()
            return message

        await self.app(scope, limited_receive, send)
