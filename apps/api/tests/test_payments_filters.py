"""GET /api/v1/payments — the unified tenant transaction list: range filters
(date, amount), exact-match filters (status, type, provider) and tenant
isolation."""

from uuid import UUID, uuid4

from fastapi.testclient import TestClient

from app.main import app
from tests.auth_helpers import auth_header
from tests.db_fixtures import SeededContext

client = TestClient(app)
URL = "/api/v1/payments"


def _insert(
    ctx: SeededContext,
    tenant_id: UUID,
    *,
    amount: str,
    created_at: str,
    status: str = "COMPLETED",
    transaction_type: str = "COLLECTION",
    provider: str | None = "SELCOM_COLLECTION",
) -> str:
    assert ctx._conn is not None
    reference = f"col-{uuid4().hex[:12]}"
    with ctx._conn.cursor() as cur:
        cur.execute(
            "INSERT INTO transactions (tenant_id, reference, amount, currency, status, "
            "transaction_type, payment_provider, created_at) "
            "VALUES (%s, %s, %s, 'TZS', %s, %s, %s, %s)",
            (tenant_id, reference, amount, status, transaction_type, provider, created_at),
        )
    return reference


def _refs(response_json: dict[str, object]) -> set[str]:
    return {row["reference"] for row in response_json["data"]}  # type: ignore[index, union-attr]


def test_filters_by_date_amount_status_type_and_provider() -> None:
    with SeededContext() as ctx:
        tenant_id = ctx.new_tenant()
        headers = auth_header(user_id=ctx.new_user(role_code="TENANT_ADMIN", tenant_id=tenant_id))
        # 23:30 EAT on Nov 1 is 20:30 UTC: it must count as Nov 1 locally.
        early = _insert(ctx, tenant_id, amount="1000.00", created_at="2026-11-01T20:30:00Z")
        mid = _insert(ctx, tenant_id, amount="5000.00", created_at="2026-11-10T09:00:00Z")
        late = _insert(
            ctx,
            tenant_id,
            amount="9000.00",
            created_at="2026-11-20T09:00:00Z",
            status="FAILED",
            transaction_type="CAPTIVE_PORTAL",
        )

        nov_1 = client.get(
            URL, headers=headers, params={"date_from": "2026-11-01", "date_to": "2026-11-01"}
        )
        range_ = client.get(
            URL, headers=headers, params={"amount_min": "2000", "amount_max": "9000"}
        )
        failed = client.get(URL, headers=headers, params={"status": "FAILED"})
        captive = client.get(URL, headers=headers, params={"transaction_type": "CAPTIVE_PORTAL"})
        provider = client.get(
            URL, headers=headers, params={"payment_provider": "SELCOM_COLLECTION"}
        )
        everything = client.get(URL, headers=headers)

    assert _refs(nov_1.json()) == {early}
    assert _refs(range_.json()) == {mid, late}
    assert _refs(failed.json()) == {late}
    assert _refs(captive.json()) == {late}
    assert _refs(provider.json()) == {early, mid, late}
    assert everything.json()["meta"]["total"] == 3


def test_inverted_ranges_are_rejected() -> None:
    with SeededContext() as ctx:
        tenant_id = ctx.new_tenant()
        headers = auth_header(user_id=ctx.new_user(role_code="TENANT_ADMIN", tenant_id=tenant_id))
        dates = client.get(
            URL, headers=headers, params={"date_from": "2026-11-10", "date_to": "2026-11-01"}
        )
        amounts = client.get(URL, headers=headers, params={"amount_min": "10", "amount_max": "5"})
        negative = client.get(URL, headers=headers, params={"amount_min": "-1"})
    assert dates.status_code == 422
    assert amounts.status_code == 422
    assert negative.status_code == 422


def test_range_filters_never_widen_tenant_scope() -> None:
    with SeededContext() as ctx_a, SeededContext() as ctx_b:
        tenant_a = ctx_a.new_tenant(name="A")
        tenant_b = ctx_b.new_tenant(name="B")
        headers_b = auth_header(
            user_id=ctx_b.new_user(role_code="TENANT_ADMIN", tenant_id=tenant_b)
        )
        _insert(ctx_a, tenant_a, amount="1000.00", created_at="2026-11-05T09:00:00Z")
        own = _insert(ctx_b, tenant_b, amount="1000.00", created_at="2026-11-05T09:00:00Z")

        response = client.get(
            URL,
            headers=headers_b,
            params={"date_from": "2026-01-01", "date_to": "2026-12-31", "amount_min": "0"},
        )

    assert _refs(response.json()) == {own}
