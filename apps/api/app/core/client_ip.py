"""The visitor's IP address, for rate limiting and security logs.

Behind Railway's edge proxy the TCP peer (`request.client.host`) is the
proxy, not the visitor: keying limits on it would put every user in one
bucket, so one abuser could throttle everyone. Railway documents
`X-Real-IP` as the header carrying the client's IP
(https://docs.railway.com/networking/public-networking/specs-and-limits),
so in staging/production that header is used.

The value is accepted only if it parses as an IP address; anything else
falls back to the socket address. It is used for throttling and logs
only, never for authorization: a spoofed value could at worst move a
caller into a different rate-limit bucket, and the per-phone, per-session,
per-router and per-email limits apply regardless.
"""

from __future__ import annotations

import ipaddress

from starlette.requests import HTTPConnection
from starlette.types import Scope

from app.core.config import get_settings

_DEFAULT_PROXY_HEADER = "x-real-ip"


def _header_name() -> str | None:
    settings = get_settings()
    if settings.client_ip_header is not None:
        return settings.client_ip_header.strip().lower() or None
    if settings.environment in ("staging", "production"):
        return _DEFAULT_PROXY_HEADER
    return None


def _valid_ip(value: str | None) -> str | None:
    if not value:
        return None
    candidate = value.split(",")[0].strip()
    try:
        return str(ipaddress.ip_address(candidate))
    except ValueError:
        return None


def client_ip_from_scope(scope: Scope) -> str:
    connection = HTTPConnection(scope)
    header = _header_name()
    if header:
        forwarded = _valid_ip(connection.headers.get(header))
        if forwarded:
            return forwarded
    return connection.client.host if connection.client else "unknown"


def client_ip(connection: HTTPConnection) -> str:
    return client_ip_from_scope(connection.scope)
