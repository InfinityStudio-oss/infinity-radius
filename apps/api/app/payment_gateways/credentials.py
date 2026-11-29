"""Encryption at rest for tenant-owned payment gateway credentials.

Fernet (AES-128-CBC + HMAC-SHA256 authenticated encryption, from the
`cryptography` package — no home-made crypto) under
PAYMENT_CREDENTIALS_ENCRYPTION_KEY, a key that lives only in the
deployment environment, never in the database or Git. MultiFernet lets
the key be rotated: list the new key first, keep the old one after it
until every row has been re-encrypted.

Each gateway's credentials are ONE sealed blob that also records the
tenant, gateway and provider it belongs to. Opening checks that binding,
so a ciphertext copied onto another tenant's row (by a bug or by someone
with database access) fails instead of silently working there.

Plaintext credentials exist only in memory, only inside the server, only
for the duration of one provider call. Nothing here logs them, and no API
response ever carries anything but the masked hints from mask_value().
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from functools import lru_cache
from uuid import UUID

from cryptography.fernet import Fernet, InvalidToken, MultiFernet

from app.core.config import get_settings

_FORMAT_VERSION = 1
_MASK = "••••"


class CredentialStorageNotConfiguredError(RuntimeError):
    """PAYMENT_CREDENTIALS_ENCRYPTION_KEY is unset or invalid."""


class CredentialIntegrityError(RuntimeError):
    """Ciphertext could not be decrypted, or belongs to a different gateway.
    Deliberately carries no detail about the contents."""


@lru_cache
def _cipher_for(raw_keys: str) -> MultiFernet:
    keys = [k.strip() for k in raw_keys.split(",") if k.strip()]
    if not keys:
        raise CredentialStorageNotConfiguredError("No payment credential encryption key configured")
    try:
        return MultiFernet([Fernet(k.encode("utf-8")) for k in keys])
    except (ValueError, TypeError) as exc:
        # Never include the key material in the message.
        raise CredentialStorageNotConfiguredError(
            "PAYMENT_CREDENTIALS_ENCRYPTION_KEY is not a valid Fernet key list"
        ) from exc


def _cipher() -> MultiFernet:
    raw = get_settings().payment_credentials_encryption_key
    if not raw:
        raise CredentialStorageNotConfiguredError("No payment credential encryption key configured")
    return _cipher_for(raw)


def credential_storage_available() -> bool:
    try:
        _cipher()
    except CredentialStorageNotConfiguredError:
        return False
    return True


def seal_credentials(
    *, tenant_id: UUID, gateway_id: UUID, provider: str, values: Mapping[str, str]
) -> str:
    payload = {
        "v": _FORMAT_VERSION,
        "tenant": str(tenant_id),
        "gateway": str(gateway_id),
        "provider": provider,
        "values": dict(values),
    }
    plaintext = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    return _cipher().encrypt(plaintext).decode("utf-8")


def open_credentials(
    *, token: str, tenant_id: UUID, gateway_id: UUID, provider: str
) -> dict[str, str]:
    try:
        plaintext = _cipher().decrypt(token.encode("utf-8"))
        payload = json.loads(plaintext)
    except (InvalidToken, ValueError) as exc:
        raise CredentialIntegrityError("Stored gateway credentials could not be read") from exc

    if (
        not isinstance(payload, dict)
        or payload.get("v") != _FORMAT_VERSION
        or payload.get("tenant") != str(tenant_id)
        or payload.get("gateway") != str(gateway_id)
        or payload.get("provider") != provider
        or not isinstance(payload.get("values"), dict)
    ):
        raise CredentialIntegrityError("Stored gateway credentials do not belong to this gateway")
    return {str(k): str(v) for k, v in payload["values"].items()}


def rotate_ciphertext(token: str) -> str:
    """Re-encrypts under the current primary key (for key rotation)."""
    try:
        return _cipher().rotate(token.encode("utf-8")).decode("utf-8")
    except InvalidToken as exc:
        raise CredentialIntegrityError("Stored gateway credentials could not be read") from exc


def mask_value(value: str) -> str:
    """Last four characters only, and only for values long enough that
    four characters don't reveal most of the secret."""
    if len(value) >= 12:
        return f"{_MASK}{value[-4:]}"
    return _MASK
