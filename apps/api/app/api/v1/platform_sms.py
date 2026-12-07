"""Platform SMS notifications — SUPER_ADMIN only, mounted at
/api/v1/super-admin/platform-sms — plus the platform account's SwalaSMS
delivery webhook (webhook_router, /api/v1/webhooks/sms/platform).

Credentials are write-only: they arrive in the connect body and are never
returned. Admin phone numbers are returned masked only.
"""

from datetime import UTC, datetime, timedelta
from uuid import UUID

from fastapi import APIRouter, Depends, Path, Query, Request
from fastapi.responses import JSONResponse
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.enums import TenantStatus, WithdrawalStatus
from app.core.pagination import ListParams, build_pagination_meta
from app.core.roles import Role
from app.core.security import AuthenticatedUser, require_role
from app.db.session import get_db
from app.models.finance import Withdrawal
from app.models.tenancy import Tenant
from app.payment_gateways.credentials import credential_storage_available
from app.schemas.envelope import ApiListResponse, ApiResponse
from app.schemas.platform_sms import (
    PlatformSmsAdminRead,
    PlatformSmsBalance,
    PlatformSmsEventRead,
    PlatformSmsIndicators,
    PlatformSmsNotificationRead,
    PlatformSmsOverview,
    PlatformSmsPhoneRead,
    PlatformSmsPhoneUpdate,
    PlatformSmsSender,
    PlatformSmsSenderConnect,
    PlatformSmsSettingsUpdate,
    PlatformSmsTemplatePreview,
    PlatformSmsTemplatePreviewRequest,
    PlatformSmsTemplateRead,
    PlatformSmsTemplateSave,
    PlatformSmsTestRequest,
)
from app.services import abuse_limits
from app.services.platform_sms import (
    PlatformSmsService,
    mask_admin_phone,
    valid_phone,
)
from app.services.platform_sms_templates import ADMIN, PLATFORM_EVENTS

router = APIRouter()
webhook_router = APIRouter()

_SUPER_ADMIN = require_role(Role.SUPER_ADMIN)
_RESENDABLE = ("failed", "rejected", "not_sent")
_MAX_WEBHOOK_BODY = 64 * 1024


def _webhook_url() -> str | None:
    settings = get_settings()
    if not settings.public_api_domain:
        return None
    return (
        f"https://{settings.public_api_domain}{settings.api_v1_prefix}"
        "/webhooks/sms/platform/swalasms"
    )


async def _overview(db: AsyncSession, user: AuthenticatedUser) -> PlatformSmsOverview:
    service = PlatformSmsService(db)
    row = await service.settings_row()
    recipients = (row.recipients or {}) if row is not None else {}
    admins = await service.super_admins()
    pending_tenants = (
        await db.execute(
            select(func.count())
            .select_from(Tenant)
            .where(Tenant.status == TenantStatus.PENDING_VERIFICATION.value)
        )
    ).scalar_one()
    pending_withdrawals = (
        await db.execute(
            select(func.count())
            .select_from(Withdrawal)
            .where(Withdrawal.status == WithdrawalStatus.PENDING_APPROVAL.value)
        )
    ).scalar_one()
    return PlatformSmsOverview(
        sms_kill_switch_on=get_settings().sms_enabled,
        credential_storage_available=credential_storage_available(),
        enabled=row.enabled if row is not None else False,
        default_language=row.default_language if row is not None else "en",
        sender=PlatformSmsSender(**service.sender_summary(row), webhook_url=_webhook_url()),
        events=[
            PlatformSmsEventRead(
                code=spec.code,
                audience=spec.recipient,
                enabled=service.event_enabled(row, spec.code),
                placeholders=list(spec.placeholders),
                recipients=[UUID(x) for x in recipients.get(spec.code, [])]
                if spec.recipient == ADMIN
                else [],
            )
            for spec in PLATFORM_EVENTS.values()
        ],
        admins=[
            PlatformSmsAdminRead(
                profile_id=a.id,
                name=a.full_name or a.email or "—",
                phone_masked=mask_admin_phone(valid_phone(a.phone)),
                has_valid_phone=valid_phone(a.phone) is not None,
                is_me=a.id == user.id,
            )
            for a in admins
        ],
        indicators=PlatformSmsIndicators(
            pending_client_approvals=int(pending_tenants),
            pending_withdrawal_approvals=int(pending_withdrawals),
            sms_failures_7d=await service.failures_since(datetime.now(UTC) - timedelta(days=7)),
        ),
    )


@router.get("", response_model=ApiResponse[PlatformSmsOverview])
async def get_platform_sms(
    user: AuthenticatedUser = Depends(_SUPER_ADMIN), db: AsyncSession = Depends(get_db)
) -> ApiResponse[PlatformSmsOverview]:
    return ApiResponse(data=await _overview(db, user))


@router.put("/settings", response_model=ApiResponse[PlatformSmsOverview])
async def update_platform_sms_settings(
    payload: PlatformSmsSettingsUpdate,
    user: AuthenticatedUser = Depends(_SUPER_ADMIN),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[PlatformSmsOverview]:
    await PlatformSmsService(db).update_settings(
        actor_id=user.id,
        enabled=payload.enabled,
        default_language=payload.default_language,
        events=payload.events,
        recipients=payload.recipients,
    )
    await db.commit()
    return ApiResponse(data=await _overview(db, user))


@router.put("/sender", response_model=ApiResponse[PlatformSmsOverview])
async def connect_platform_sender(
    payload: PlatformSmsSenderConnect,
    user: AuthenticatedUser = Depends(_SUPER_ADMIN),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[PlatformSmsOverview]:
    await abuse_limits.enforce(
        (abuse_limits.GATEWAY_VERIFY_PER_GATEWAY, "platform-sms"),
        message="Too many credential checks. Try again later.",
    )
    await PlatformSmsService(db).connect(
        actor_id=user.id,
        provider=payload.provider,
        sender_id=payload.sender_id,
        environment=payload.environment,
        api_key=payload.api_key,
        webhook_secret=payload.webhook_secret,
    )
    await db.commit()
    return ApiResponse(data=await _overview(db, user))


@router.post("/sender/test", response_model=ApiResponse[PlatformSmsNotificationRead])
async def send_platform_test_sms(
    payload: PlatformSmsTestRequest,
    user: AuthenticatedUser = Depends(_SUPER_ADMIN),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[PlatformSmsNotificationRead]:
    await abuse_limits.enforce(
        (abuse_limits.PLATFORM_SMS_TEST, "platform"),
        message="Too many test messages. Try again later.",
    )
    note = await PlatformSmsService(db).send_test(
        actor_id=user.id, phone=payload.phone, language=payload.language
    )
    await db.commit()
    return ApiResponse(data=PlatformSmsNotificationRead.model_validate(note))


@router.get("/sender/balance", response_model=ApiResponse[PlatformSmsBalance])
async def platform_sender_balance(
    _: AuthenticatedUser = Depends(_SUPER_ADMIN), db: AsyncSession = Depends(get_db)
) -> ApiResponse[PlatformSmsBalance]:
    return ApiResponse(data=PlatformSmsBalance(**await PlatformSmsService(db).balance()))


@router.put("/me/phone", response_model=ApiResponse[PlatformSmsPhoneRead])
async def set_my_alert_phone(
    payload: PlatformSmsPhoneUpdate,
    user: AuthenticatedUser = Depends(_SUPER_ADMIN),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[PlatformSmsPhoneRead]:
    """A Super Admin sets THEIR OWN mobile number (never someone else's)."""
    phone = await PlatformSmsService(db).set_own_phone(actor_id=user.id, phone=payload.phone)
    await db.commit()
    return ApiResponse(data=PlatformSmsPhoneRead(phone_masked=mask_admin_phone(phone)))


# --- templates -----------------------------------------------------------------


@router.get("/templates", response_model=ApiResponse[list[PlatformSmsTemplateRead]])
async def list_platform_templates(
    _: AuthenticatedUser = Depends(_SUPER_ADMIN), db: AsyncSession = Depends(get_db)
) -> ApiResponse[list[PlatformSmsTemplateRead]]:
    service = PlatformSmsService(db)
    row = await service.settings_row()
    return ApiResponse(data=[PlatformSmsTemplateRead(**t) for t in service.templates(row)])


@router.post("/templates/preview", response_model=ApiResponse[PlatformSmsTemplatePreview])
async def preview_platform_template(
    payload: PlatformSmsTemplatePreviewRequest,
    _: AuthenticatedUser = Depends(_SUPER_ADMIN),
) -> ApiResponse[PlatformSmsTemplatePreview]:
    return ApiResponse(
        data=PlatformSmsTemplatePreview(
            **PlatformSmsService.preview(event=payload.event, body=payload.body)
        )
    )


@router.put("/templates/{event}/{language}", response_model=ApiResponse[dict[str, bool]])
async def save_platform_template(
    payload: PlatformSmsTemplateSave,
    event: str = Path(pattern="^[a-z_]{3,64}$"),
    language: str = Path(pattern="^(en|sw)$"),
    user: AuthenticatedUser = Depends(_SUPER_ADMIN),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[dict[str, bool]]:
    await PlatformSmsService(db).save_template(
        actor_id=user.id, event=event, language=language, body=payload.body
    )
    await db.commit()
    return ApiResponse(data={"saved": True})


@router.delete("/templates/{event}/{language}", response_model=ApiResponse[dict[str, bool]])
async def reset_platform_template(
    event: str = Path(pattern="^[a-z_]{3,64}$"),
    language: str = Path(pattern="^(en|sw)$"),
    user: AuthenticatedUser = Depends(_SUPER_ADMIN),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[dict[str, bool]]:
    await PlatformSmsService(db).save_template(
        actor_id=user.id, event=event, language=language, body=None
    )
    await db.commit()
    return ApiResponse(data={"reset": True})


# --- notification log --------------------------------------------------------------


def _read(note: object, tenant_name: str | None) -> PlatformSmsNotificationRead:
    data = PlatformSmsNotificationRead.model_validate(note)
    data.tenant_name = tenant_name
    data.can_retry = (
        data.status in _RESENDABLE
        and data.event != "platform_test"
        and data.resend_count < get_settings().platform_sms_max_resends
    )
    return data


@router.get("/notifications", response_model=ApiListResponse[PlatformSmsNotificationRead])
async def list_platform_notifications(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    status: str | None = Query(
        default=None, pattern="^(queued|sent|delivered|failed|rejected|unknown|not_sent)$"
    ),
    event: str | None = Query(default=None, pattern="^[a-z_]{3,64}$"),
    _: AuthenticatedUser = Depends(_SUPER_ADMIN),
    db: AsyncSession = Depends(get_db),
) -> ApiListResponse[PlatformSmsNotificationRead]:
    rows, total = await PlatformSmsService(db).notifications(
        page=page, page_size=page_size, status=status, event=event
    )
    meta = build_pagination_meta(
        total=total, params=ListParams(page=page, page_size=page_size, search=None, sort=None)
    )
    return ApiListResponse(data=[_read(n, name) for n, name in rows], meta=meta)


@router.post(
    "/notifications/{notification_id}/retry",
    response_model=ApiResponse[PlatformSmsNotificationRead],
)
async def retry_platform_notification(
    notification_id: UUID,
    user: AuthenticatedUser = Depends(_SUPER_ADMIN),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[PlatformSmsNotificationRead]:
    """Explicit "Retry SMS" for a failed or unsent notification. Bounded
    per notification (PLATFORM_SMS_MAX_RESENDS) and platform-wide per
    hour; it is queued and sent by the worker like any other."""
    await abuse_limits.enforce(
        (abuse_limits.PLATFORM_SMS_RESEND, "platform"),
        message="Too many SMS retries. Try again later.",
    )
    note = await PlatformSmsService(db).resend(actor_id=user.id, notification_id=notification_id)
    await db.commit()
    return ApiResponse(data=_read(note, None))


@router.post(
    "/notifications/{notification_id}/refresh",
    response_model=ApiResponse[PlatformSmsNotificationRead],
)
async def refresh_platform_notification(
    notification_id: UUID,
    _: AuthenticatedUser = Depends(_SUPER_ADMIN),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[PlatformSmsNotificationRead]:
    note = await PlatformSmsService(db).refresh_status(notification_id)
    await db.commit()
    return ApiResponse(data=_read(note, None))


# --- delivery webhook (public, signature-checked) -------------------------------------


@webhook_router.post("/platform/swalasms")
async def platform_swalasms_webhook(
    request: Request, db: AsyncSession = Depends(get_db)
) -> JSONResponse:
    """SwalaSMS delivery reports for Infinity Billing's own account: HMAC
    SHA-256 (hex) of the exact body under the platform webhook secret, in
    X-SwalaSMS-Signature. Anything unsigned or wrongly signed gets 401 and
    changes nothing; a repeated report changes nothing either."""
    body = await request.body()
    if len(body) > _MAX_WEBHOOK_BODY:
        return JSONResponse({"ok": False}, status_code=413)
    ok = await PlatformSmsService(db).apply_signed_webhook(
        body=body, signature=request.headers.get("X-SwalaSMS-Signature")
    )
    if not ok:
        return JSONResponse({"ok": False}, status_code=401)
    await db.commit()
    return JSONResponse({"ok": True})
