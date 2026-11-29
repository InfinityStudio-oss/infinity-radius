"""Provider status -> internal CollectionStatus.

Reuses the existing CollectionStatus vocabulary rather than adding another
status system. The raw provider status is always stored separately; this
only decides what WE treat it as. Unknown or missing statuses become
AMBIGUOUS — never assumed to be success or failure, because guessing
either way can credit money that never arrived or abandon money that did.
"""

from collections.abc import Mapping

from app.core.enums import CollectionStatus


def normalize_provider_status(
    raw_status: str | None, status_map: Mapping[str, CollectionStatus]
) -> CollectionStatus:
    if raw_status is None:
        return CollectionStatus.AMBIGUOUS
    key = raw_status.strip().upper()
    if not key:
        return CollectionStatus.AMBIGUOUS
    for provider_status, internal in status_map.items():
        if provider_status.strip().upper() == key:
            return internal
    return CollectionStatus.AMBIGUOUS
