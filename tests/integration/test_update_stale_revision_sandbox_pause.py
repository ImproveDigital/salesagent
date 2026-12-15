"""A stale-revision pause is applied on a sandbox buy and refused on a paying one.

Runs the real update path with an identity as the transport builds it: no
resolved account, so the buy's own account has to say whether it is sandbox.
"""

from __future__ import annotations

import pytest

from src.core.database.repositories import MediaBuyRepository
from src.core.exceptions import AdCPConflictError
from src.core.schemas import MediaBuyStatus, UpdateMediaBuyRequest, UpdateMediaBuySuccess
from src.core.tools.media_buy_update import _update_media_buy_impl
from tests.factories import AccountFactory, AdapterConfigFactory, MediaBuyFactory, PrincipalFactory, TenantFactory
from tests.factories.spec_required_kwargs import required_request_kwargs


def _buy_at_revision_two(*, sandbox: bool):
    tenant = TenantFactory(ad_server="mock")
    AdapterConfigFactory(tenant=tenant, adapter_type="mock")
    principal = PrincipalFactory(tenant=tenant)
    account = AccountFactory(tenant=tenant, sandbox=sandbox)
    media_buy = MediaBuyFactory(
        tenant=tenant,
        principal=principal,
        account_id=account.account_id,
        status="pending_creatives",
        is_paused=False,
        revision=2,
        raw_request={},
    )
    identity = PrincipalFactory.make_identity(
        tenant_id=tenant.tenant_id,
        principal_id=principal.principal_id,
        auth_token=principal.access_token,
        tenant={"tenant_id": tenant.tenant_id, "name": tenant.name, "ad_server": "mock"},
    )
    assert identity.account_id is None
    return tenant, media_buy, identity


def _stale_pause(media_buy) -> UpdateMediaBuyRequest:
    return UpdateMediaBuyRequest(
        **required_request_kwargs(),
        media_buy_id=media_buy.media_buy_id,
        revision=1,
        paused=True,
    )


@pytest.mark.requires_db
def test_stale_pause_on_a_sandbox_buy_is_applied(factory_session):
    tenant, media_buy, identity = _buy_at_revision_two(sandbox=True)

    response = _update_media_buy_impl(req=_stale_pause(media_buy), identity=identity)

    assert isinstance(response, UpdateMediaBuySuccess)
    assert response.media_buy_status == MediaBuyStatus.paused
    assert response.revision == 3

    factory_session.expire_all()
    persisted = MediaBuyRepository(factory_session, tenant.tenant_id).get_by_id(media_buy.media_buy_id)
    assert persisted is not None
    assert persisted.is_paused is True
    assert persisted.revision == 3


@pytest.mark.requires_db
def test_stale_pause_on_a_paying_buy_keeps_the_conflict(factory_session):
    tenant, media_buy, identity = _buy_at_revision_two(sandbox=False)

    with pytest.raises(AdCPConflictError):
        _update_media_buy_impl(req=_stale_pause(media_buy), identity=identity)

    factory_session.expire_all()
    persisted = MediaBuyRepository(factory_session, tenant.tenant_id).get_by_id(media_buy.media_buy_id)
    assert persisted is not None
    assert persisted.is_paused is False
    assert persisted.revision == 2
