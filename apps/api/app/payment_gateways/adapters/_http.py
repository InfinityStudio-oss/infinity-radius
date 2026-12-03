"""Outbound HTTP for adapters: short timeouts, no redirects, and a
transport hook so tests never reach a real provider."""

from __future__ import annotations

from typing import ClassVar

import httpx

DEFAULT_TIMEOUT = httpx.Timeout(15.0, connect=5.0)


class AdapterHttpMixin:
    # Tests set this to an httpx.MockTransport. Never set in production.
    transport: ClassVar[httpx.AsyncBaseTransport | None] = None

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            timeout=DEFAULT_TIMEOUT, follow_redirects=False, transport=self.transport
        )
