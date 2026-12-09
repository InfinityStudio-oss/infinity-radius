"""Global search and notifications for the workspace top bar.

Both carry only display fields the caller could already read through the
corresponding list endpoint (masked phone, never the raw number), plus
machine-readable `type`/`status` the client localizes — never pre-
rendered English sentences.
"""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel

from app.core.money import Money

SearchType = Literal["customer", "payment", "voucher", "router", "package"]


class SearchHit(BaseModel):
    type: SearchType
    id: UUID
    title: str
    subtitle: str | None = None
    status: str | None = None
    amount: Money | None = None
    currency: str | None = None


class SearchResults(BaseModel):
    query: str
    hits: list[SearchHit]


NotificationType = Literal[
    "payment_failed",
    "payment_completed",
    "withdrawal_updated",
    "subscription_expiring",
    "gateway_attention",
    # Infinity Billing's own subscription (never a customer package).
    "platform_trial_ending",
    "platform_trial_expired",
    "platform_subscription_expiring",
    "platform_subscription_expired",
    "platform_payment_success",
    # A Platform Admin changed the subscription (never shows the reason).
    "platform_subscription_updated",
    "platform_plan_scheduled",
]


class NotificationItem(BaseModel):
    # Stable per event (type + row + state) so read-state survives refreshes.
    id: str
    type: NotificationType
    occurred_at: datetime
    amount: Money | None = None
    currency: str | None = None
    status: str | None = None
    name: str | None = None
    customer: str | None = None
    expires_at: datetime | None = None


class NotificationFeed(BaseModel):
    items: list[NotificationItem]
