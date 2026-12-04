"""SSRF guard for tenant-supplied controller URLs.

A controller URL is typed by a tenant and then fetched BY OUR SERVER, so
without this check a tenant could make Infinity Billing call its own
internal services, the database, or a cloud metadata endpoint. Every
controller connection must call `validate_controller_url` first and then
connect only to the addresses it returned (so a DNS answer that changes
between check and use — DNS rebinding — cannot slip through).

Rules:
* https only, a real hostname, no embedded user:password;
* EVERY address the name resolves to must be public — loopback, private
  (RFC 1918 / ULA), link-local, CGNAT, multicast, reserved and
  unspecified addresses are refused;
* cloud metadata addresses are refused unconditionally, even when private
  ranges are allowed;
* private ranges are allowed only when the deployment explicitly opts in
  (`allow_private=True`), for an approved topology such as a controller
  reached over the platform's own WireGuard tunnel.
"""

import ipaddress
import socket
from collections.abc import Callable
from dataclasses import dataclass
from urllib.parse import urlparse

_METADATA = {
    ipaddress.ip_address("169.254.169.254"),  # AWS / GCP / Azure / most clouds
    ipaddress.ip_address("169.254.170.2"),  # AWS ECS task metadata
    ipaddress.ip_address("100.100.100.200"),  # Alibaba Cloud
    ipaddress.ip_address("fd00:ec2::254"),  # AWS IPv6
}
_CGNAT = ipaddress.ip_network("100.64.0.0/10")

Resolver = Callable[[str, int], list[str]]


class UnsafeControllerUrlError(ValueError):
    pass


@dataclass(frozen=True)
class SafeTarget:
    url: str
    hostname: str
    port: int
    addresses: tuple[str, ...]


def _default_resolver(host: str, port: int) -> list[str]:
    infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    return [str(info[4][0]) for info in infos]


def _is_public(address: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped is not None:
        return _is_public(address.ipv4_mapped)
    return not (
        address.is_private
        or address.is_loopback
        or address.is_link_local
        or address.is_multicast
        or address.is_reserved
        or address.is_unspecified
        or (isinstance(address, ipaddress.IPv4Address) and address in _CGNAT)
    )


def validate_controller_url(
    url: str, *, allow_private: bool = False, resolver: Resolver | None = None
) -> SafeTarget:
    parsed = urlparse(url.strip())
    if parsed.scheme != "https":
        raise UnsafeControllerUrlError("Controller URL must use https://")
    if not parsed.hostname:
        raise UnsafeControllerUrlError("Controller URL must include a host name")
    if parsed.username or parsed.password:
        raise UnsafeControllerUrlError("Controller URL may not contain credentials")
    try:
        port = parsed.port or 443
    except ValueError as exc:
        raise UnsafeControllerUrlError("Controller URL has an invalid port") from exc

    host = parsed.hostname
    if host.lower() in {"localhost", "localhost.localdomain"} or host.lower().endswith(
        ".localhost"
    ):
        raise UnsafeControllerUrlError("Controller URL may not point at this server")

    try:
        addresses = (resolver or _default_resolver)(host, port)
    except OSError as exc:
        raise UnsafeControllerUrlError("Controller host name could not be resolved") from exc
    if not addresses:
        raise UnsafeControllerUrlError("Controller host name could not be resolved")

    for raw in addresses:
        address = ipaddress.ip_address(raw.split("%", 1)[0])
        mapped = (
            address.ipv4_mapped
            if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped
            else address
        )
        if mapped in _METADATA or address in _METADATA:
            raise UnsafeControllerUrlError("Controller URL points at a blocked address")
        if mapped.is_loopback or mapped.is_unspecified or mapped.is_multicast:
            raise UnsafeControllerUrlError("Controller URL points at a blocked address")
        if not _is_public(address) and not allow_private:
            raise UnsafeControllerUrlError(
                "Controller URL points at a private network address"
            )

    return SafeTarget(url=url.strip(), hostname=host, port=port, addresses=tuple(addresses))
