"""Tenant settlement mode — which disbursement architecture applies to a
tenant. Never assumed: with no explicit configuration a tenant is
DIRECT_MERCHANT_SETTLEMENT (see app.core.enums.SettlementMode), managed
only by a super admin via `/api/v1/tenants/{tenant_id}/settlement-config`.
"""

import asyncio
from decimal import Decimal
from uuid import UUID, uuid4

from fastapi.testclient import TestClient

from app.core.enums import LedgerDirection, WalletBucket
from app.db.session import AsyncSessionLocal
from app.main import app
from app.services.wallet import WalletService
from tests.auth_helpers import auth_header
from tests.db_fixtures import SeededContext

client = TestClient(app)


def test_tenant_admin_cannot_set_settlement_config() -> None:
    with SeededContext() as ctx:
        tenant_id = ctx.new_tenant()
        user_id = ctx.new_user(role_code="TENANT_ADMIN", tenant_id=tenant_id)

        response = client.post(
            f"/api/v1/tenants/{tenant_id}/settlement-config",
            headers=auth_header(user_id=user_id),
            json={"mode": "platform_managed_wallet"},
        )

    assert response.status_code == 403


def test_get_settlement_config_for_unconfigured_tenant_returns_null() -> None:
    """No row at all — the tenant is implicitly DIRECT_MERCHANT_SETTLEMENT
    (the safe default), not the other way around. See
    SettlementConfigService.get_mode."""
    with SeededContext() as ctx:
        tenant_id = ctx.new_tenant()
        admin_id = ctx.new_user(role_code="SUPER_ADMIN", tenant_id=None)

        response = client.get(
            f"/api/v1/tenants/{tenant_id}/settlement-config",
            headers=auth_header(user_id=admin_id),
        )

    assert response.status_code == 200
    assert response.json()["data"] is None


def test_super_admin_switches_tenant_to_platform_managed_wallet() -> None:
    with SeededContext() as ctx:
        tenant_id = ctx.new_tenant()
        admin_id = ctx.new_user(role_code="SUPER_ADMIN", tenant_id=None)
        headers = auth_header(user_id=admin_id)

        create_response = client.post(
            f"/api/v1/tenants/{tenant_id}/settlement-config",
            headers=headers,
            json={"mode": "platform_managed_wallet", "notes": "Approved by finance"},
        )
        assert create_response.status_code == 201
        created = create_response.json()["data"]
        assert created["mode"] == "platform_managed_wallet"
        assert created["is_active"] is True

        get_response = client.get(f"/api/v1/tenants/{tenant_id}/settlement-config", headers=headers)

    assert get_response.status_code == 200
    assert get_response.json()["data"]["mode"] == "platform_managed_wallet"


def test_setting_the_same_mode_twice_is_rejected() -> None:
    with SeededContext() as ctx:
        tenant_id = ctx.new_tenant()
        admin_id = ctx.new_user(role_code="SUPER_ADMIN", tenant_id=None)
        headers = auth_header(user_id=admin_id)

        first = client.post(
            f"/api/v1/tenants/{tenant_id}/settlement-config",
            headers=headers,
            json={"mode": "platform_managed_wallet"},
        )
        assert first.status_code == 201

        second = client.post(
            f"/api/v1/tenants/{tenant_id}/settlement-config",
            headers=headers,
            json={"mode": "platform_managed_wallet"},
        )

    assert second.status_code == 422


def test_switching_mode_deactivates_the_previous_row_and_keeps_history() -> None:
    with SeededContext() as ctx:
        tenant_id = ctx.new_tenant()
        admin_id = ctx.new_user(role_code="SUPER_ADMIN", tenant_id=None)
        headers = auth_header(user_id=admin_id)

        client.post(
            f"/api/v1/tenants/{tenant_id}/settlement-config",
            headers=headers,
            json={"mode": "platform_managed_wallet"},
        )
        second = client.post(
            f"/api/v1/tenants/{tenant_id}/settlement-config",
            headers=headers,
            json={"mode": "direct_merchant_settlement"},
        )
        assert second.status_code == 201

        assert ctx._conn is not None
        with ctx._conn.cursor() as cur:
            cur.execute(
                "SELECT mode, is_active FROM tenant_settlement_config "
                "WHERE tenant_id = %s ORDER BY created_at",
                (str(tenant_id),),
            )
            rows = cur.fetchall()

    assert len(rows) == 2
    assert [bool(is_active) for _mode, is_active in rows] == [False, True]


def test_settlement_config_for_unknown_tenant_is_not_found() -> None:
    with SeededContext() as ctx:
        admin_id = ctx.new_user(role_code="SUPER_ADMIN", tenant_id=None)

        response = client.post(
            f"/api/v1/tenants/{uuid4()}/settlement-config",
            headers=auth_header(user_id=admin_id),
            json={"mode": "platform_managed_wallet"},
        )

    assert response.status_code == 404


async def _credit_available(tenant_id: UUID, actor_id: UUID, amount: str) -> None:
    async with AsyncSessionLocal() as db:
        await WalletService(db).create_adjustment(
            tenant_id=tenant_id,
            wallet_bucket=WalletBucket.AVAILABLE,
            direction=LedgerDirection.CREDIT,
            amount=Decimal(amount),
            reason="test setup — seed available balance",
            actor_id=actor_id,
        )
        await db.commit()


def test_cannot_leave_managed_wallet_while_it_holds_funds() -> None:
    with SeededContext() as ctx:
        tenant_id = ctx.new_tenant()
        admin_id = ctx.new_user(role_code="SUPER_ADMIN", tenant_id=None)
        headers = auth_header(user_id=admin_id)
        ctx.new_settlement_config(tenant_id=tenant_id)
        asyncio.run(_credit_available(tenant_id, admin_id, "2500.00"))

        response = client.post(
            f"/api/v1/tenants/{tenant_id}/settlement-config",
            headers=headers,
            json={"mode": "direct_merchant_settlement"},
        )
        current = client.get(f"/api/v1/tenants/{tenant_id}/settlement-config", headers=headers)

    assert response.status_code == 422
    assert "still holds funds" in response.json()["error"]["message"]
    assert current.json()["data"]["mode"] == "platform_managed_wallet"


def test_cannot_leave_managed_wallet_while_a_withdrawal_is_open() -> None:
    with SeededContext() as ctx:
        tenant_id = ctx.new_tenant()
        admin_id = ctx.new_user(role_code="SUPER_ADMIN", tenant_id=None)
        headers = auth_header(user_id=admin_id)
        ctx.new_settlement_config(tenant_id=tenant_id)
        assert ctx._conn is not None
        wallet_id, destination_id = uuid4(), uuid4()
        with ctx._conn.cursor() as cur:
            # Empty wallet, so only the open withdrawal can block the switch.
            cur.execute(
                "INSERT INTO tenant_wallets (id, tenant_id) VALUES (%s, %s)",
                (wallet_id, tenant_id),
            )
            cur.execute(
                "INSERT INTO withdrawal_destinations (id, tenant_id, label, channel) "
                "VALUES (%s, %s, 'Test', 'mobile_money')",
                (destination_id, tenant_id),
            )
            cur.execute(
                "INSERT INTO withdrawals (tenant_id, wallet_id, destination_id, amount, status) "
                "VALUES (%s, %s, %s, 1000, 'PROCESSING')",
                (tenant_id, wallet_id, destination_id),
            )

        response = client.post(
            f"/api/v1/tenants/{tenant_id}/settlement-config",
            headers=headers,
            json={"mode": "direct_merchant_settlement"},
        )

    assert response.status_code == 422
    assert "still in progress" in response.json()["error"]["message"]
