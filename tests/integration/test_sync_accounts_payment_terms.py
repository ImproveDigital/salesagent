"""sync_accounts tells the buyer which payment terms an account is on.

A buyer that asks for payment terms must see, on the account row it gets
back, the terms the seller agreed to: AdCP says the terms are binding once
the account is active and are never silently remapped.
"""

import pytest

from src.core.schemas.account import SyncAccountsRequest
from tests.harness.account_sync import AccountSyncEnv

pytestmark = [pytest.mark.integration, pytest.mark.requires_db]


def _request(payment_terms: str | None, **extra) -> SyncAccountsRequest:
    account = {"brand": {"domain": "acme.com"}, "operator": "agency.example", "billing": "operator", "sandbox": True}
    if payment_terms is not None:
        account["payment_terms"] = payment_terms
    return SyncAccountsRequest(accounts=[account], **extra)


def _wire_row(response) -> dict:
    return response.accounts[0].model_dump(mode="json", exclude_none=True)


class TestSyncAccountsPaymentTerms:
    @pytest.mark.asyncio
    async def test_new_account_comes_back_with_the_requested_terms(self, integration_db):
        with AccountSyncEnv(tenant_id="pt_t1", principal_id="pt_agent1") as env:
            env.setup_default_data()

            response = await env.call_impl_async(req=_request("net_60"))

        row = _wire_row(response)
        assert row["action"] == "created"
        assert row["billing"] == "operator"
        assert row["payment_terms"] == "net_60"

    @pytest.mark.asyncio
    async def test_existing_account_comes_back_with_its_terms(self, integration_db):
        with AccountSyncEnv(tenant_id="pt_t2", principal_id="pt_agent2") as env:
            env.setup_default_data()
            await env.call_impl_async(req=_request("net_60"))

            response = await env.call_impl_async(req=_request("net_60"))

        row = _wire_row(response)
        assert row["action"] == "unchanged"
        assert row["payment_terms"] == "net_60"

    @pytest.mark.asyncio
    async def test_changed_terms_come_back_as_the_new_terms(self, integration_db):
        with AccountSyncEnv(tenant_id="pt_t3", principal_id="pt_agent3") as env:
            env.setup_default_data()
            await env.call_impl_async(req=_request("net_30"))

            response = await env.call_impl_async(req=_request("net_60"))

        row = _wire_row(response)
        assert row["action"] == "updated"
        assert row["payment_terms"] == "net_60"

    @pytest.mark.asyncio
    async def test_dry_run_previews_the_requested_terms(self, integration_db):
        with AccountSyncEnv(tenant_id="pt_t4", principal_id="pt_agent4") as env:
            env.setup_default_data()

            new_account = await env.call_impl_async(req=_request("net_60", dry_run=True))
            await env.call_impl_async(req=_request("net_30"))
            existing_account = await env.call_impl_async(req=_request("net_60", dry_run=True))

        assert _wire_row(new_account)["payment_terms"] == "net_60"
        assert _wire_row(existing_account)["payment_terms"] == "net_60"

    @pytest.mark.asyncio
    async def test_no_terms_are_reported_when_none_were_agreed(self, integration_db):
        with AccountSyncEnv(tenant_id="pt_t5", principal_id="pt_agent5") as env:
            env.setup_default_data()

            response = await env.call_impl_async(req=_request(None))

        assert "payment_terms" not in _wire_row(response)
