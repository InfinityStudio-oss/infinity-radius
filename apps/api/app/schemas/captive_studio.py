"""Captive Portal Studio: the validated document a tenant edits, and the
public projection a hotspot customer receives.

SAFETY MODEL. The portal is public-facing and renders tenant-supplied
text, so nothing in a PortalConfig is markup:

* every text field is plain text — control characters are removed and
  angle brackets are rejected outright (the web app renders text nodes
  only, so this is defence in depth, not the only line);
* links must be absolute https URLs with no embedded credentials;
* colours are #RRGGBB only;
* the logo is a reference to a validated raster upload, never a URL a
  tenant types (which could point anywhere);
* unknown keys are rejected (`extra="forbid"`), so a stored document can
  only ever contain fields this module defines.
"""

import re
from datetime import datetime
from typing import Annotated, Literal
from urllib.parse import urlparse
from uuid import UUID

from pydantic import AfterValidator, BaseModel, ConfigDict, EmailStr, Field, field_validator

from app.core.money import Money
from app.core.phone import normalize_tz_phone

PortalTemplate = Literal["standard", "signal", "minimal", "night", "voucher_first", "quick_buy"]
PORTAL_TEMPLATES: tuple[str, ...] = (
    "standard",
    "signal",
    "minimal",
    "night",
    "voucher_first",
    "quick_buy",
)
PackageLayout = Literal["cards", "list", "compact"]
PortalLanguageDefault = Literal["en", "sw", "auto"]

_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")
_HEX_COLOR = re.compile(r"^#[0-9a-fA-F]{6}$")


def _plain_text(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = _CONTROL.sub("", value).strip()
    # Collapse runs of spaces/tabs but keep single line breaks.
    cleaned = re.sub(r"[ \t]+", " ", cleaned)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    if "<" in cleaned or ">" in cleaned:
        raise ValueError("Text may not contain < or > characters")
    return cleaned or None


def _limit(max_length: int) -> AfterValidator:
    def check(value: str | None) -> str | None:
        if value is not None and len(value) > max_length:
            raise ValueError(f"Must be {max_length} characters or fewer")
        return value

    return AfterValidator(check)


def _https_url(value: str | None) -> str | None:
    if value is None:
        return None
    value = value.strip()
    if not value:
        return None
    if len(value) > 300:
        raise ValueError("Links must be 300 characters or fewer")
    parsed = urlparse(value)
    if parsed.scheme != "https" or not parsed.hostname:
        raise ValueError("Links must be full https:// addresses")
    if parsed.username or parsed.password:
        raise ValueError("Links may not contain a username or password")
    return value


def _tz_phone(value: str | None) -> str | None:
    if value is None or not value.strip():
        return None
    try:
        return normalize_tz_phone(value)
    except ValueError as exc:
        raise ValueError("Enter a valid Tanzanian phone number") from exc


def _color(value: str | None) -> str | None:
    if value is None or not value.strip():
        return None
    value = value.strip()
    if not _HEX_COLOR.match(value):
        raise ValueError("Colours must be in #RRGGBB form")
    return value.lower()


PlainText = Annotated[str | None, AfterValidator(_plain_text)]
HttpsUrl = Annotated[str | None, AfterValidator(_https_url)]
TzPhone = Annotated[str | None, AfterValidator(_tz_phone)]
HexColor = Annotated[str | None, AfterValidator(_color)]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PortalBranding(_Strict):
    business_name: Annotated[PlainText, _limit(60)] = None
    logo_id: UUID | None = None
    accent_color: HexColor = None
    welcome_message: Annotated[PlainText, _limit(280)] = None
    footer_text: Annotated[PlainText, _limit(160)] = None


class PortalSupport(_Strict):
    phone: TzPhone = None
    whatsapp: TzPhone = None
    email: EmailStr | None = None
    terms_url: HttpsUrl = None
    privacy_url: HttpsUrl = None

    @field_validator("email", mode="before")
    @classmethod
    def _blank_email(cls, value: object) -> object:
        return None if isinstance(value, str) and not value.strip() else value


class PortalPackages(_Strict):
    layout: PackageLayout = "cards"
    show_speed: bool = True
    show_description: bool = True
    # The tenant's own "Popular" pick. Must be one of their active packages.
    featured_package_id: UUID | None = None
    hidden_package_ids: list[UUID] = Field(default_factory=list, max_length=200)


class PortalVoucher(_Strict):
    enabled: bool = True


class PortalPayments(_Strict):
    # Whether the portal offers mobile-money purchase at all. Even when
    # on, the public portal only shows it if the tenant's configured
    # gateway can actually take a payment right now.
    enabled: bool = True


class PortalLanguage(_Strict):
    default: PortalLanguageDefault = "auto"
    allow_switch: bool = True


class PortalAdvanced(_Strict):
    show_site_name: bool = True


class PortalConfig(_Strict):
    template: PortalTemplate = "standard"
    branding: PortalBranding = Field(default_factory=PortalBranding)
    support: PortalSupport = Field(default_factory=PortalSupport)
    packages: PortalPackages = Field(default_factory=PortalPackages)
    voucher: PortalVoucher = Field(default_factory=PortalVoucher)
    payments: PortalPayments = Field(default_factory=PortalPayments)
    language: PortalLanguage = Field(default_factory=PortalLanguage)
    advanced: PortalAdvanced = Field(default_factory=PortalAdvanced)


# --- tenant studio responses -------------------------------------------


class StudioPackageRead(BaseModel):
    id: UUID
    name: str
    description: str | None
    price_tzs: Money
    duration_minutes: int | None
    bytes_limit: int | None
    download_speed_kbps: int | None
    upload_speed_kbps: int | None
    device_limit: int


PaymentRouteState = Literal["available", "unavailable"]


class StudioPaymentRoute(BaseModel):
    """What the portal's purchase button will actually do right now."""

    state: PaymentRouteState
    # "infinity_billing" | "tenant_gateway" | None when unavailable.
    route: str | None
    # Provider display name for a tenant-owned gateway; None for the
    # Infinity Billing Gateway (shown to customers as "Mobile money").
    provider_label: str | None
    reason: str | None = None
    # The purchase form must ask for first name, last name and email.
    requires_customer_details: bool = False


class StudioState(BaseModel):
    draft: PortalConfig
    published: PortalConfig | None
    version: int
    has_unpublished_changes: bool
    draft_updated_at: datetime | None
    published_at: datetime | None
    published_by_name: str | None
    tenant_name: str
    logo_url: str | None
    packages: list[StudioPackageRead]
    payment: StudioPaymentRoute
    can_edit: bool


class LogoUploadResult(BaseModel):
    logo_id: UUID
    url: str
    width: int
    height: int
    content_type: str


# --- public projection -------------------------------------------------


class PublicPortalBranding(BaseModel):
    business_name: str
    logo_url: str | None
    accent_color: str | None
    welcome_message: str | None
    footer_text: str | None


class PublicPortalConfig(BaseModel):
    """Everything an anonymous hotspot client needs to render the portal.
    No tenant id, router id, gateway id or credential of any kind."""

    version: int
    template: PortalTemplate
    branding: PublicPortalBranding
    support: PortalSupport
    packages: PortalPackages
    voucher_enabled: bool
    payments_enabled: bool
    payment_provider_label: str | None
    # Ask the customer for first name, last name and email (Snippe).
    requires_customer_details: bool = False
    language: PortalLanguage
    show_site_name: bool
