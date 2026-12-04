"""Public captive-portal voucher redemption shapes."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

VoucherRedeemStatus = Literal[
    "active",  # redeemed AND access provisioned — the only "connected" state
    "activation_failed",  # redeemed, access not yet switched on; same code+phone retries
    "invalid",  # unknown code (including another tenant's) — deliberately one message
    "used",  # already redeemed by someone else, or its access has ended
    "rate_limited",
    "session_expired",
]


class CaptiveVoucherRedeemRequest(BaseModel):
    intent_token: str = Field(max_length=2048)
    code: str = Field(min_length=1, max_length=64)
    phone: str = Field(min_length=9, max_length=20)


class CaptiveVoucherRedeemResult(BaseModel):
    status: VoucherRedeemStatus
    message: str | None = None
    package_name: str | None = None
    duration_minutes: int | None = None
    expires_at: datetime | None = None
    # Present only when status == "active".
    login_username: str | None = None
    login_password: str | None = None
