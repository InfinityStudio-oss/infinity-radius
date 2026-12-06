"""Captive Portal Studio: draft/publish, validation, logo safety, tenant
isolation, and the public projection hotspot customers receive."""

import struct
import zlib
from collections.abc import Iterator
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.core.images import ImageValidationError, inspect_logo
from app.main import app
from tests.auth_helpers import auth_header
from tests.db_fixtures import SeededContext
from tests.test_captive_portal_payments import _create_router_and_package

client = TestClient(app)
STUDIO = "/api/v1/captive-portal/studio"


def _png(width: int = 64, height: int = 32) -> bytes:
    def chunk(kind: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data))
            + kind
            + data
            + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
        )

    raw = b"".join(b"\x00" + b"\x00\x00\x00" * width for _ in range(height))
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw))
        + chunk(b"IEND", b"")
    )


def _jpeg(width: int = 100, height: int = 50) -> bytes:
    sof = b"\xff\xc0" + struct.pack(">HBHHB", 11, 8, height, width, 1) + b"\x01\x11\x00"
    return b"\xff\xd8" + b"\xff\xe0" + struct.pack(">H", 16) + b"JFIF\x00" + b"\x00" * 9 + sof


def _draft(**overrides: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "template": "signal",
        "branding": {
            "business_name": "Mwanga WiFi",
            "accent_color": "#0E7490",
            "welcome_message": "Karibu! Fast WiFi for everyone.",
            "footer_text": "Mwanga Networks Ltd",
        },
        "support": {
            "phone": "0712 345 678",
            "whatsapp": "+255 754 000 111",
            "email": "help@mwanga.example",
            "terms_url": "https://mwanga.example/terms",
            "privacy_url": "https://mwanga.example/privacy",
        },
        "packages": {"layout": "cards", "show_speed": True, "show_description": True},
        "voucher": {"enabled": True},
        "payments": {"enabled": True},
        "language": {"default": "sw", "allow_switch": True},
        "advanced": {"show_site_name": True},
    }
    body.update(overrides)
    return body


@pytest.fixture
def shop() -> Iterator[tuple[SeededContext, UUID, dict[str, str], str, str]]:
    """A tenant admin with one router and one active package; yields
    (ctx, tenant_id, headers, router_token, package_id)."""
    with SeededContext() as ctx:
        tenant_id = ctx.new_tenant(name="Mwanga Networks")
        headers = auth_header(user_id=ctx.new_user(role_code="TENANT_ADMIN", tenant_id=tenant_id))
        router_id, package_id = _create_router_and_package(headers)
        token = client.get(
            f"/api/v1/routers/{router_id}/provisioning/public-token", headers=headers
        ).json()["data"]["router_token"]
        yield ctx, tenant_id, headers, token, package_id


# --- validation -------------------------------------------------------------


def test_draft_is_normalized_and_validated(shop: Any) -> None:
    _, _, headers, _, _ = shop
    response = client.put(f"{STUDIO}/draft", headers=headers, json=_draft())
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    support = data["draft"]["support"]
    # Phone numbers are normalized server-side.
    assert support["phone"] == "255712345678"
    assert support["whatsapp"] == "255754000111"
    assert data["draft"]["branding"]["accent_color"] == "#0e7490"
    assert data["has_unpublished_changes"] is True
    assert data["version"] == 0


@pytest.mark.parametrize(
    ("path", "value"),
    [
        (("branding", "business_name"), "<script>alert(1)</script>"),
        (("branding", "welcome_message"), "Hi <b>there</b>"),
        (("branding", "accent_color"), "red"),
        (("support", "terms_url"), "javascript:alert(1)"),
        (("support", "privacy_url"), "http://insecure.example/privacy"),
        (("support", "terms_url"), "https://user:pass@evil.example/"),
        (("support", "phone"), "12345"),
    ],
)
def test_unsafe_or_invalid_values_are_rejected(
    shop: Any, path: tuple[str, str], value: str
) -> None:
    _, _, headers, _, _ = shop
    body = _draft()
    body[path[0]][path[1]] = value
    response = client.put(f"{STUDIO}/draft", headers=headers, json=body)
    assert response.status_code == 422


def test_unknown_fields_and_raw_html_keys_are_rejected(shop: Any) -> None:
    _, _, headers, _, _ = shop
    body = _draft()
    body["custom_html"] = "<script>steal()</script>"
    assert client.put(f"{STUDIO}/draft", headers=headers, json=body).status_code == 422


def test_control_characters_are_stripped(shop: Any) -> None:
    _, _, headers, _, _ = shop
    body = _draft()
    body["branding"]["business_name"] = "Mwanga\x00\x07 WiFi"
    data = client.put(f"{STUDIO}/draft", headers=headers, json=body).json()["data"]
    assert data["draft"]["branding"]["business_name"] == "Mwanga WiFi"


# --- draft vs published -----------------------------------------------------


def test_draft_never_reaches_the_live_portal_until_published(shop: Any) -> None:
    _, _, headers, token, _ = shop
    before = client.get("/api/v1/public/captive-portal/config", params={"router": token}).json()
    # Before any publish the portal uses the tenant's existing branding.
    assert before["version"] == 0
    assert before["template"] == "standard"
    assert before["branding"]["business_name"] == "Mwanga Networks"

    client.put(f"{STUDIO}/draft", headers=headers, json=_draft())
    still = client.get("/api/v1/public/captive-portal/config", params={"router": token}).json()
    assert still["template"] == "standard"

    published = client.post(f"{STUDIO}/publish", headers=headers).json()["data"]
    assert published["version"] == 1
    assert published["has_unpublished_changes"] is False
    assert published["published_at"] is not None

    live = client.get("/api/v1/public/captive-portal/config", params={"router": token}).json()
    assert live["version"] == 1
    assert live["template"] == "signal"
    assert live["branding"]["business_name"] == "Mwanga WiFi"
    assert live["language"]["default"] == "sw"

    # A further draft edit is again invisible until the next publish.
    client.put(f"{STUDIO}/draft", headers=headers, json=_draft(template="night"))
    assert (
        client.get("/api/v1/public/captive-portal/config", params={"router": token}).json()[
            "template"
        ]
        == "signal"
    )
    reverted = client.post(f"{STUDIO}/discard", headers=headers).json()["data"]
    assert reverted["draft"]["template"] == "signal"
    assert reverted["has_unpublished_changes"] is False


def test_publish_is_audited_with_the_version(shop: Any) -> None:
    ctx, tenant_id, headers, _, _ = shop
    client.put(f"{STUDIO}/draft", headers=headers, json=_draft())
    client.post(f"{STUDIO}/publish", headers=headers)
    with ctx._conn.cursor() as cur:
        cur.execute(
            "SELECT metadata FROM audit_logs WHERE tenant_id = %s "
            "AND action = 'captive_portal.published'",
            (tenant_id,),
        )
        rows = cur.fetchall()
    assert len(rows) == 1 and rows[0][0]["version"] == 1


def test_public_config_never_exposes_tenant_or_gateway_ids(shop: Any) -> None:
    _, tenant_id, headers, token, _ = shop
    client.put(f"{STUDIO}/draft", headers=headers, json=_draft())
    client.post(f"{STUDIO}/publish", headers=headers)
    raw = client.get("/api/v1/public/captive-portal/config", params={"router": token}).text
    assert str(tenant_id) not in raw
    assert "gateway_id" not in raw


def test_public_config_rejects_a_forged_router_token() -> None:
    response = client.get(
        "/api/v1/public/captive-portal/config", params={"router": "not-a-real-token"}
    )
    assert response.status_code == 401


# --- packages ---------------------------------------------------------------


def test_hidden_packages_disappear_from_the_live_portal(shop: Any) -> None:
    _, _, headers, token, package_id = shop
    second = client.post(
        "/api/v1/packages",
        headers=headers,
        json={
            "name": "Weekly",
            "price_tzs": "7000",
            "duration_minutes": 10080,
            "activation_type": "immediate",
            "status": "active",
        },
    ).json()["data"]["id"]
    body = _draft()
    body["packages"] = {"layout": "list", "hidden_package_ids": [package_id],
                        "featured_package_id": second}
    assert client.put(f"{STUDIO}/draft", headers=headers, json=body).status_code == 200
    client.post(f"{STUDIO}/publish", headers=headers)

    listed = client.get(
        "/api/v1/public/captive-portal/packages", params={"router": token}
    ).json()["items"]
    assert [p["id"] for p in listed] == [second]
    # Prices come from the package table, never the config.
    assert listed[0]["price_tzs"] == "7000.00"


def test_featured_package_cannot_also_be_hidden(shop: Any) -> None:
    _, _, headers, _, package_id = shop
    body = _draft()
    body["packages"] = {"hidden_package_ids": [package_id], "featured_package_id": package_id}
    assert client.put(f"{STUDIO}/draft", headers=headers, json=body).status_code == 422


def test_cannot_reference_another_tenants_package_or_logo(shop: Any) -> None:
    ctx, _, headers, _, _ = shop
    other_tenant = ctx.new_tenant(name="Other ISP")
    other_headers = auth_header(
        user_id=ctx.new_user(role_code="TENANT_ADMIN", tenant_id=other_tenant)
    )
    _, other_package = _create_router_and_package(other_headers)
    other_logo = client.post(
        f"{STUDIO}/logo", headers={**other_headers, "Content-Type": "image/png"}, content=_png()
    ).json()["data"]["logo_id"]

    body = _draft()
    body["packages"] = {"featured_package_id": other_package}
    assert client.put(f"{STUDIO}/draft", headers=headers, json=body).status_code == 422

    body = _draft()
    body["branding"]["logo_id"] = other_logo
    assert client.put(f"{STUDIO}/draft", headers=headers, json=body).status_code == 422

    body = _draft()
    body["packages"] = {"hidden_package_ids": [str(uuid4())]}
    assert client.put(f"{STUDIO}/draft", headers=headers, json=body).status_code == 422


# --- tenant isolation & RBAC -------------------------------------------------


def test_tenants_only_ever_see_their_own_portal(shop: Any) -> None:
    ctx, _, headers, token, _ = shop
    client.put(f"{STUDIO}/draft", headers=headers, json=_draft())
    client.post(f"{STUDIO}/publish", headers=headers)

    other_tenant = ctx.new_tenant(name="Other ISP")
    other_headers = auth_header(
        user_id=ctx.new_user(role_code="TENANT_ADMIN", tenant_id=other_tenant)
    )
    theirs = client.get(STUDIO, headers=other_headers).json()["data"]
    assert theirs["version"] == 0
    assert theirs["draft"]["branding"]["business_name"] == "Other ISP"
    assert theirs["packages"] == []
    # Publishing their own draft cannot touch the first tenant's live portal.
    client.post(f"{STUDIO}/publish", headers=other_headers)
    live = client.get("/api/v1/public/captive-portal/config", params={"router": token}).json()
    assert live["branding"]["business_name"] == "Mwanga WiFi"


@pytest.mark.parametrize("role", ["NETWORK_TECHNICIAN"])
def test_network_staff_can_preview_but_not_publish(shop: Any, role: str) -> None:
    ctx, tenant_id, _, _, _ = shop
    headers = auth_header(user_id=ctx.new_user(role_code=role, tenant_id=tenant_id))
    state = client.get(STUDIO, headers=headers)
    assert state.status_code == 200
    assert state.json()["data"]["can_edit"] is False
    assert client.put(f"{STUDIO}/draft", headers=headers, json=_draft()).status_code == 403
    assert client.post(f"{STUDIO}/publish", headers=headers).status_code == 403


@pytest.mark.parametrize("role", ["CASHIER", "ACCOUNTANT"])
def test_other_staff_cannot_open_the_studio(shop: Any, role: str) -> None:
    ctx, tenant_id, _, _, _ = shop
    headers = auth_header(user_id=ctx.new_user(role_code=role, tenant_id=tenant_id))
    assert client.get(STUDIO, headers=headers).status_code == 403


# --- logos ------------------------------------------------------------------


def test_logo_upload_is_validated_from_bytes_and_served_safely(shop: Any) -> None:
    _, _, headers, token, _ = shop
    upload = client.post(
        f"{STUDIO}/logo",
        # The declared type is deliberately wrong — only the bytes count.
        headers={**headers, "Content-Type": "application/octet-stream"},
        content=_png(120, 40),
    )
    assert upload.status_code == 201, upload.text
    logo = upload.json()["data"]
    assert logo["content_type"] == "image/png"
    assert (logo["width"], logo["height"]) == (120, 40)

    served = client.get(logo["url"])
    assert served.status_code == 200
    assert served.headers["content-type"] == "image/png"
    assert served.headers["x-content-type-options"] == "nosniff"
    assert "sandbox" in served.headers["content-security-policy"]

    body = _draft()
    body["branding"]["logo_id"] = logo["logo_id"]
    client.put(f"{STUDIO}/draft", headers=headers, json=body)
    client.post(f"{STUDIO}/publish", headers=headers)
    live = client.get("/api/v1/public/captive-portal/config", params={"router": token}).json()
    assert live["branding"]["logo_url"] == logo["url"]


@pytest.mark.parametrize(
    "payload",
    [
        b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>',
        b"MZ\x90\x00\x03 executable",
        b"<html><script>alert(1)</script></html>",
        b"",
    ],
)
def test_non_raster_uploads_are_refused(shop: Any, payload: bytes) -> None:
    _, _, headers, _, _ = shop
    response = client.post(
        f"{STUDIO}/logo", headers={**headers, "Content-Type": "image/png"}, content=payload
    )
    assert response.status_code == 422


def test_oversized_logo_is_cut_off(shop: Any) -> None:
    _, _, headers, _, _ = shop
    response = client.post(
        f"{STUDIO}/logo",
        headers={**headers, "Content-Type": "image/png"},
        content=_png() + b"\x00" * (600 * 1024),
    )
    assert response.status_code == 413


def test_image_inspector_dimensions_and_formats() -> None:
    assert inspect_logo(_jpeg(300, 120)).content_type == "image/jpeg"
    assert (inspect_logo(_jpeg(300, 120)).width, inspect_logo(_jpeg(300, 120)).height) == (
        300,
        120,
    )
    with pytest.raises(ImageValidationError):
        inspect_logo(_png(4, 4))  # too small
    with pytest.raises(ImageValidationError):
        inspect_logo(_png(4000, 20))  # too large


# --- payment route honesty ---------------------------------------------------


def test_payment_offered_only_when_the_configured_gateway_can_collect(
    shop: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, _, headers, token, _ = shop
    # Every collection switch off (the production default).
    monkeypatch.setenv("SELCOM_COLLECTION_ENABLED", "false")
    monkeypatch.setenv("TENANT_GATEWAY_COLLECTIONS_ENABLED", "false")
    get_settings.cache_clear()
    try:
        state = client.get(STUDIO, headers=headers).json()["data"]
        assert state["payment"]["state"] == "unavailable"
        live = client.get("/api/v1/public/captive-portal/config", params={"router": token}).json()
        assert live["payments_enabled"] is False
        assert live["payment_provider_label"] is None

        monkeypatch.setenv("SELCOM_COLLECTION_ENABLED", "true")
        monkeypatch.setenv("SELCOM_COLLECTION_PRODUCTION_ENABLED", "true")
        get_settings.cache_clear()
        state = client.get(STUDIO, headers=headers).json()["data"]
        assert state["payment"] == {
            "state": "available",
            "route": "infinity_billing",
            "provider_label": None,
            "reason": None,
            "requires_customer_details": False,
        }
        live = client.get("/api/v1/public/captive-portal/config", params={"router": token}).json()
        assert live["payments_enabled"] is True
        assert live["requires_customer_details"] is False

        # The tenant turned purchases off in the studio: never offered.
        body = _draft()
        body["payments"] = {"enabled": False}
        client.put(f"{STUDIO}/draft", headers=headers, json=body)
        client.post(f"{STUDIO}/publish", headers=headers)
        live = client.get("/api/v1/public/captive-portal/config", params={"router": token}).json()
        assert live["payments_enabled"] is False
    finally:
        get_settings.cache_clear()
