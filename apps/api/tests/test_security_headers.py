"""Every API response carries the security headers, with exact values —
success, 404, 401, validation errors, uncaught-exception 500s, CORS
preflights and webhooks — without duplicating a header a route set itself
or touching CORS."""

from __future__ import annotations

from collections.abc import AsyncIterator

import pytest
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response, StreamingResponse
from fastapi.testclient import TestClient
from httpx import Response as HttpxResponse

from app.core.errors import register_exception_handlers
from app.main import app
from app.middleware.security_headers import SECURITY_HEADERS, SecurityHeadersMiddleware

client = TestClient(app)

EXPECTED = {
    "strict-transport-security": "max-age=31536000; includeSubDomains",
    "x-content-type-options": "nosniff",
    "referrer-policy": "strict-origin-when-cross-origin",
    "x-frame-options": "DENY",
    "content-security-policy": "default-src 'none'; frame-ancestors 'none'",
}


def assert_security_headers(response: HttpxResponse, *, csp: bool = True) -> None:
    for name, value in EXPECTED.items():
        if name == "content-security-policy" and not csp:
            assert name not in response.headers
            continue
        assert response.headers.get_list(name) == [value], name
    permissions = response.headers["permissions-policy"]
    for feature in ("camera", "microphone", "geolocation", "usb", "payment"):
        assert f"{feature}=()" in permissions
    assert "*" not in permissions


def test_values_are_strict() -> None:
    hsts = SECURITY_HEADERS["Strict-Transport-Security"]
    assert "preload" not in hsts
    assert "includeSubDomains" in hsts
    assert int(hsts.split(";")[0].split("=")[1]) >= 31536000
    assert SECURITY_HEADERS["Referrer-Policy"] != "unsafe-url"
    assert "*" not in SECURITY_HEADERS["Content-Security-Policy"]


def test_success_response() -> None:
    response = client.get("/")
    assert response.status_code == 200
    assert_security_headers(response)


def test_health_response() -> None:
    response = client.get("/api/v1/system/health")
    assert response.status_code == 200
    assert_security_headers(response)


def test_unknown_route_404() -> None:
    response = client.get("/no-such-route")
    assert response.status_code == 404
    assert_security_headers(response)


def test_unauthenticated_401() -> None:
    response = client.get("/api/v1/customers")
    assert response.status_code == 401
    assert_security_headers(response)


def test_validation_error_422() -> None:
    response = client.post("/api/v1/public/captive-portal/payments/initiate", json={})
    assert response.status_code == 422
    assert_security_headers(response)


def test_webhook_response_keeps_its_status_and_body() -> None:
    response = client.post(
        "/api/v1/webhooks/payment-gateways/snippe/no-such-reference",
        content=b"{}",
        headers={"Content-Type": "application/json"},
    )
    # The webhook handler's own answer for an unknown integration (a 404 in
    # its error envelope), not the router's "no such route".
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"
    assert response.json()["error"]["message"] != "Not Found"
    assert_security_headers(response)
    assert "access-control-allow-origin" not in response.headers


def test_docs_page_is_exempt_from_the_api_csp_only() -> None:
    if app.docs_url is None:
        pytest.skip("docs are disabled in this environment")
    response = client.get(app.docs_url)
    assert response.status_code == 200
    assert_security_headers(response, csp=False)


# -- The mechanics, on a minimal app wired exactly like app.main -----------


def _mini_app() -> FastAPI:
    mini = FastAPI()
    register_exception_handlers(mini)
    mini.add_middleware(
        CORSMiddleware,
        allow_origins=["https://www.infinitybilling.co.tz"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    mini.add_middleware(SecurityHeadersMiddleware)

    @mini.get("/boom")
    async def boom() -> None:
        raise RuntimeError("unexpected")

    @mini.get("/own-header")
    async def own_header() -> Response:
        return Response(b"x", media_type="image/png", headers={"X-Content-Type-Options": "nosniff"})

    @mini.get("/stream")
    async def stream() -> StreamingResponse:
        async def chunks() -> AsyncIterator[bytes]:
            yield b"data: one\n\n"
            yield b"data: two\n\n"

        return StreamingResponse(chunks(), media_type="text/event-stream")

    return mini


def test_uncaught_exception_500_still_carries_the_headers() -> None:
    response = TestClient(_mini_app(), raise_server_exceptions=False).get("/boom")
    assert response.status_code == 500
    assert response.json()["error"]["code"] == "internal_error"
    assert_security_headers(response)


def test_route_set_header_is_not_duplicated() -> None:
    response = TestClient(_mini_app()).get("/own-header")
    assert response.headers.get_list("x-content-type-options") == ["nosniff"]


def test_streaming_body_passes_through() -> None:
    response = TestClient(_mini_app()).get("/stream")
    assert response.text == "data: one\n\ndata: two\n\n"
    assert_security_headers(response)


def test_cors_preflight_is_untouched_and_never_wildcard() -> None:
    origin = "https://www.infinitybilling.co.tz"
    response = TestClient(_mini_app()).options(
        "/stream",
        headers={"Origin": origin, "Access-Control-Request-Method": "GET"},
    )
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == origin
    assert response.headers["access-control-allow-credentials"] == "true"
    assert_security_headers(response)


def test_disallowed_origin_gets_no_cors_grant() -> None:
    response = TestClient(_mini_app()).get("/stream", headers={"Origin": "https://evil.example"})
    assert "access-control-allow-origin" not in response.headers
    assert_security_headers(response)
