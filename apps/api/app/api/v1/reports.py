"""Tenant reports — thin route handlers, logic in ReportService /
ReportOverviewService. Every query is scoped to the caller's tenant."""

from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import TenantContext, require_tenant_role
from app.core.roles import FINANCE_ROLES
from app.db.session import get_db
from app.schemas.envelope import ApiResponse
from app.schemas.report_overview import ReportOverview
from app.schemas.reports import TenantSummaryRead
from app.services.report_overview import EXPORT_CATEGORIES, ReportOverviewService
from app.services.report_range import InvalidRangeError, ReportRange, resolve_range
from app.services.reports import ReportService

router = APIRouter()


@router.get("/summary", response_model=ApiResponse[TenantSummaryRead])
async def get_tenant_summary(
    ctx: TenantContext = Depends(require_tenant_role(*FINANCE_ROLES)),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[TenantSummaryRead]:
    service = ReportService(db)
    summary = await service.tenant_summary(tenant_id=ctx.tenant_id)
    return ApiResponse(
        data=TenantSummaryRead(
            customers_total=summary.customers_total,
            routers_total=summary.routers_total,
            routers_online=summary.routers_online,
            active_subscriptions=summary.active_subscriptions,
            transactions_total=summary.transactions_total,
            wallet_balance=summary.wallet_balance,
        )
    )


def _window(range_key: str, start: date | None, end: date | None) -> ReportRange:
    try:
        return resolve_range(range_key, start=start, end=end)
    except InvalidRangeError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc


@router.get("/overview", response_model=ApiResponse[ReportOverview])
async def get_report_overview(
    range_key: str = Query(default="30d", alias="range"),
    start: date | None = Query(default=None),
    end: date | None = Query(default=None),
    ctx: TenantContext = Depends(require_tenant_role(*FINANCE_ROLES)),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[ReportOverview]:
    window = _window(range_key, start, end)
    return ApiResponse(
        data=await ReportOverviewService(db).overview(tenant_id=ctx.tenant_id, window=window)
    )


@router.get("/export")
async def export_report(
    category: str = Query(..., pattern="^(" + "|".join(EXPORT_CATEGORIES) + ")$"),
    range_key: str = Query(default="30d", alias="range"),
    start: date | None = Query(default=None),
    end: date | None = Query(default=None),
    ctx: TenantContext = Depends(require_tenant_role(*FINANCE_ROLES)),
    db: AsyncSession = Depends(get_db),
) -> Response:
    """CSV for one category over the selected range, tenant-scoped. Phone
    numbers are masked and voucher codes are never exported."""
    window = _window(range_key, start, end)
    body = await ReportOverviewService(db).export_csv(
        tenant_id=ctx.tenant_id, window=window, category=category
    )
    filename = f"{category}_{window.start_date}_{window.end_date}.csv"
    return Response(
        content=body,
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "no-store",
        },
    )
