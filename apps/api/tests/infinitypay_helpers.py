"""Shared fake InfinityPay for tenant-gateway collection tests. Registered
in conftest.py's pytest_plugins, so the `ipay` fixture is available to any
test module as a plain parameter.

Every request is recorded; nothing ever reaches the real InfinityPay, and
the fixture makes any Selcom contact fail the test.
"""

from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any

import httpx
import pytest
from cryptography.fernet import Fernet

from app.core.config import get_settings
from app.payment_gateways.adapters.infinitypay import InfinityPayAdapter


@dataclass
class FakeInfinityPay:
    """Scripted InfinityPay. `push` answers wallet-push; `collections`
    answers status lookups by collection_id (verification probes get 404)."""

    push: tuple[int, dict[str, Any]] | Exception = (
        202,
        {"success": True, "data": {"collection_id": "col_1", "status": "processing"}},
    )
    collections: dict[str, dict[str, Any]] = field(default_factory=dict)
    requests: list[httpx.Request] = field(default_factory=list)

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if request.method == "POST" and request.url.path == "/v1/collections/wallet-push":
            if isinstance(self.push, Exception):
                raise self.push
            code, body = self.push
            return httpx.Response(code, json=body)
        if request.method == "GET" and request.url.path.startswith("/v1/collections/"):
            collection_id = request.url.path.rsplit("/", 1)[1]
            data = self.collections.get(collection_id)
            if data is None:
                return httpx.Response(404, json={"detail": "Collection not found"})
            return httpx.Response(200, json={"success": True, "data": data})
        return httpx.Response(500)

    @property
    def pushes(self) -> list[httpx.Request]:
        return [r for r in self.requests if r.method == "POST"]


@pytest.fixture
def ipay(monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeInfinityPay]:
    fake = FakeInfinityPay()
    monkeypatch.setattr(InfinityPayAdapter, "transport", httpx.MockTransport(fake.handler))
    settings = get_settings()
    monkeypatch.setattr(
        settings, "payment_credentials_encryption_key", Fernet.generate_key().decode()
    )
    monkeypatch.setattr(settings, "public_api_domain", "api.example.test")
    monkeypatch.setattr(settings, "tenant_gateway_collections_enabled", True)
    # Selcom fully "on": proves the tenant route never touches it anyway.
    monkeypatch.setattr(settings, "selcom_collection_enabled", True)
    monkeypatch.setattr(settings, "selcom_collection_production_enabled", True)

    def no_selcom(*args: object, **kwargs: object) -> None:  # pragma: no cover
        raise AssertionError("Selcom must never be contacted on the tenant-gateway route")

    monkeypatch.setattr("app.services.selcom_payment_provider.SelcomCollectionClient", no_selcom)
    yield fake
