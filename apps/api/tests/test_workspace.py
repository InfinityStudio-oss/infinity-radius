"""Workspace top bar: global search and notifications.

Both must stay inside the caller's tenant and must never show a category
the caller's role can't already open through its own list endpoint.
"""

from uuid import UUID, uuid4

from fastapi.testclient import TestClient

from app.main import app
from tests.auth_helpers import auth_header
from tests.db_fixtures import SeededContext

client = TestClient(app)


def _customer(headers: dict[str, str], first: str, phone: str) -> str:
    response = client.post(
        "/api/v1/customers",
        headers=headers,
        json={"first_name": first, "last_name": "Mussa", "phone": phone},
    )
    assert response.status_code == 201, response.text
    return str(response.json()["data"]["id"])


def _payment(ctx: SeededContext, tenant_id: UUID, *, reference: str, status: str) -> None:
    assert ctx._conn is not None
    with ctx._conn.cursor() as cur:
        cur.execute(
            "INSERT INTO transactions (tenant_id, reference, amount, currency, status, "
            "transaction_type, payer_phone, failed_at, completed_at) "
            "VALUES (%s, %s, 25000, 'TZS', %s, 'COLLECTION', '255712345678', "
            "CASE WHEN %s = 'FAILED' THEN now() END, CASE WHEN %s = 'COMPLETED' THEN now() END)",
            (tenant_id, reference, status, status, status),
        )


def _types(response_json: dict[str, object]) -> set[str]:
    return {hit["type"] for hit in response_json["data"]["hits"]}  # type: ignore[index, union-attr]


def test_search_finds_the_callers_own_data_across_categories() -> None:
    with SeededContext() as ctx:
        tenant_id = ctx.new_tenant()
        headers = auth_header(user_id=ctx.new_user(role_code="TENANT_OWNER", tenant_id=tenant_id))
        _customer(headers, "Johnsearch", "255712000001")
        _payment(ctx, tenant_id, reference="col-johnsearch-1", status="COMPLETED")

        response = client.get(
            "/api/v1/workspace/search", headers=headers, params={"q": "johnsearch"}
        )

    assert response.status_code == 200
    hits = response.json()["data"]["hits"]
    assert _types(response.json()) == {"customer", "payment"}
    payment = next(h for h in hits if h["type"] == "payment")
    assert payment["amount"] == "25000.00"
    assert payment["subtitle"] != "255712345678"  # masked, never the raw phone


def test_search_never_returns_another_tenants_data() -> None:
    unique = f"iso{uuid4().hex[:8]}"
    with SeededContext() as ctx_a, SeededContext() as ctx_b:
        tenant_a = ctx_a.new_tenant(name="A")
        headers_a = auth_header(
            user_id=ctx_a.new_user(role_code="TENANT_OWNER", tenant_id=tenant_a)
        )
        tenant_b = ctx_b.new_tenant(name="B")
        headers_b = auth_header(
            user_id=ctx_b.new_user(role_code="TENANT_OWNER", tenant_id=tenant_b)
        )
        _customer(headers_a, unique, "255712000002")
        _payment(ctx_a, tenant_a, reference=f"col-{unique}", status="COMPLETED")

        from_b = client.get("/api/v1/workspace/search", headers=headers_b, params={"q": unique})
        from_a = client.get("/api/v1/workspace/search", headers=headers_a, params={"q": unique})

    assert from_b.json()["data"]["hits"] == []
    assert _types(from_a.json()) == {"customer", "payment"}


def test_search_respects_role_visibility() -> None:
    with SeededContext() as ctx:
        tenant_id = ctx.new_tenant()
        owner = auth_header(user_id=ctx.new_user(role_code="TENANT_OWNER", tenant_id=tenant_id))
        technician = auth_header(
            user_id=ctx.new_user(role_code="NETWORK_TECHNICIAN", tenant_id=tenant_id)
        )
        _customer(owner, "Rolesearch", "255712000003")
        _payment(ctx, tenant_id, reference="col-rolesearch-1", status="COMPLETED")

        response = client.get(
            "/api/v1/workspace/search", headers=technician, params={"q": "rolesearch"}
        )

    # A network technician can't open the payments list, so search hides payments too.
    assert _types(response.json()) == {"customer"}


def test_short_queries_return_nothing_and_super_admins_are_refused() -> None:
    with SeededContext() as ctx:
        tenant_id = ctx.new_tenant()
        owner = auth_header(user_id=ctx.new_user(role_code="TENANT_OWNER", tenant_id=tenant_id))
        admin = auth_header(user_id=ctx.new_user(role_code="SUPER_ADMIN"))
        short = client.get("/api/v1/workspace/search", headers=owner, params={"q": "a"})
        refused = client.get("/api/v1/workspace/search", headers=admin, params={"q": "abc"})
        anonymous = client.get("/api/v1/workspace/search", params={"q": "abc"})

    assert short.json()["data"]["hits"] == []
    assert refused.status_code == 403
    assert anonymous.status_code == 401


def test_notifications_report_real_payment_events_for_the_tenant_only() -> None:
    with SeededContext() as ctx_a, SeededContext() as ctx_b:
        tenant_a = ctx_a.new_tenant(name="A")
        owner_a = auth_header(user_id=ctx_a.new_user(role_code="TENANT_OWNER", tenant_id=tenant_a))
        tenant_b = ctx_b.new_tenant(name="B")
        owner_b = auth_header(user_id=ctx_b.new_user(role_code="TENANT_OWNER", tenant_id=tenant_b))
        _payment(ctx_a, tenant_a, reference=f"col-{uuid4().hex[:10]}", status="FAILED")
        _payment(ctx_a, tenant_a, reference=f"col-{uuid4().hex[:10]}", status="COMPLETED")

        feed_a = client.get("/api/v1/workspace/notifications", headers=owner_a).json()["data"][
            "items"
        ]
        feed_b = client.get("/api/v1/workspace/notifications", headers=owner_b).json()["data"][
            "items"
        ]

    assert sorted(i["type"] for i in feed_a) == ["payment_completed", "payment_failed"]
    assert all(i["customer"] != "255712345678" for i in feed_a)
    assert feed_b == []


def test_notifications_hide_payment_events_from_roles_that_cannot_see_payments() -> None:
    with SeededContext() as ctx:
        tenant_id = ctx.new_tenant()
        technician = auth_header(
            user_id=ctx.new_user(role_code="NETWORK_TECHNICIAN", tenant_id=tenant_id)
        )
        _payment(ctx, tenant_id, reference=f"col-{uuid4().hex[:10]}", status="FAILED")
        feed = client.get("/api/v1/workspace/notifications", headers=technician).json()["data"][
            "items"
        ]
    assert feed == []
