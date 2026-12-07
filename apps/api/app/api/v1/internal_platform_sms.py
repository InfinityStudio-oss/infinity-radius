"""Internal service-to-service route: the Celery worker asks web to send
one queued platform SMS notification (see app/tasks/platform_sms.py).

Same Option B shape as the reconciliation routes: only web holds the
platform's sealed SMS credentials and the key that opens them; the worker
only says WHICH notification is due. HMAC-authenticated
(app/core/internal_auth.py). The response carries the resulting status
and nothing else: no phone number, no message body, no provider payload.
"""

from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.internal_auth import require_internal_auth
from app.db.session import get_db
from app.services.platform_sms import PlatformSmsService

router = APIRouter()


class InternalPlatformSmsRequest(BaseModel):
    notification_id: UUID


class InternalPlatformSmsResponse(BaseModel):
    notification_id: UUID
    status: str


@router.post(
    "/platform-sms/deliver",
    response_model=InternalPlatformSmsResponse,
    dependencies=[Depends(require_internal_auth)],
)
async def deliver_platform_sms(
    payload: InternalPlatformSmsRequest, db: AsyncSession = Depends(get_db)
) -> InternalPlatformSmsResponse:
    status = await PlatformSmsService(db).deliver(payload.notification_id)
    await db.commit()
    return InternalPlatformSmsResponse(notification_id=payload.notification_id, status=status)
