"""Internal route: the Celery beat asks web to run the platform subscription
scheduler (app/tasks/platform_subscriptions.py). HMAC-authenticated, same
Option B shape as the other internal routes: web holds the email and SMS
provider credentials, the worker only says "now".

Idempotent: running it twice changes nothing the first run did not.
"""

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.internal_auth import require_internal_auth
from app.db.session import get_db
from app.services.platform_subscriptions import run_scheduler

router = APIRouter()


class InternalTickRequest(BaseModel):
    run: str = "tick"


class InternalTickResponse(BaseModel):
    evaluated: int
    transitions: int
    reminders: int
    emails: int


@router.post(
    "/platform-subscriptions/tick",
    response_model=InternalTickResponse,
    dependencies=[Depends(require_internal_auth)],
)
async def tick(
    payload: InternalTickRequest, db: AsyncSession = Depends(get_db)
) -> InternalTickResponse:
    return InternalTickResponse(**await run_scheduler(db))
