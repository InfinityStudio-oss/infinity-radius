"""The API's HTTP security headers — one list, applied to every response.

A pure ASGI middleware (not BaseHTTPMiddleware): it only adds headers to
``http.response.start``, never reads or buffers a body, so streaming (the
AI chat stream), webhooks and file responses pass through untouched.

* A header a route already set (e.g. nosniff on logo images) is kept, never
  duplicated; CORS headers are never touched.
* Starlette sends the 500 for an uncaught exception from outside every user
  middleware, so app.core.errors' unhandled-exception handler attaches
  ``SECURITY_HEADERS`` itself — the same list, not a copy.

This is a JSON API: nothing it serves should render as a page or be
framed, and it uses no browser features, hence the deny-all CSP,
X-Frame-Options and Permissions-Policy. The interactive docs (non-production
only) load their UI from a CDN and are exempt from the CSP.
"""

from __future__ import annotations

from collections.abc import Iterable

from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

API_CONTENT_SECURITY_POLICY = "default-src 'none'; frame-ancestors 'none'"

SECURITY_HEADERS: dict[str, str] = {
    # No `preload` — a separate, hard-to-reverse decision.
    "Strict-Transport-Security": "max-age=31536000; includeSubDomains",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "Permissions-Policy": (
        "camera=(), microphone=(), geolocation=(), usb=(), accelerometer=(), "
        "gyroscope=(), magnetometer=(), payment=(), fullscreen=()"
    ),
    "X-Frame-Options": "DENY",
    "Content-Security-Policy": API_CONTENT_SECURITY_POLICY,
}


class SecurityHeadersMiddleware:
    def __init__(self, app: ASGIApp, *, csp_exempt_paths: Iterable[str] = ()) -> None:
        self.app = app
        self.csp_exempt_paths = frozenset(csp_exempt_paths)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        exempt_csp = scope.get("path", "") in self.csp_exempt_paths

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                for name, value in SECURITY_HEADERS.items():
                    if exempt_csp and name == "Content-Security-Policy":
                        continue
                    if name not in headers:
                        headers[name] = value
            await send(message)

        await self.app(scope, receive, send_with_headers)
