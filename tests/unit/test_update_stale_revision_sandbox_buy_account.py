"""The buy's own account decides whether a stale pause or resume is applied.

The update transport does not resolve the request's account onto the identity,
so a sandbox buy must be recognised from the account it was booked on.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from src.core.schemas import UpdateMediaBuyRequest
from src.core.tools.media_buy_update import _tolerates_stale_revision
from tests.factories import PrincipalFactory
from tests.factories.spec_required_kwargs import required_request_kwargs


def _request(**fields) -> UpdateMediaBuyRequest:
    return UpdateMediaBuyRequest(**required_request_kwargs(), media_buy_id="mb_1", revision=1, **fields)


def _buy(*, sandbox: bool | None, rate_card: str | None = None):
    account = SimpleNamespace(account_id="acc_1", sandbox=sandbox, rate_card=rate_card)
    return SimpleNamespace(media_buy_id="mb_1", account=account)


@pytest.fixture
def identity():
    """An identity as the update transport builds it: no resolved account."""
    return PrincipalFactory.make_identity(tenant_id="t1", principal_id="p1")


def test_pause_on_a_buy_booked_on_a_sandbox_account_is_let_through(identity):
    assert identity.account_id is None
    assert _tolerates_stale_revision(_request(paused=True), identity, _buy(sandbox=True)) is True


def test_resume_on_a_buy_booked_on_a_sandbox_account_is_let_through(identity):
    assert _tolerates_stale_revision(_request(paused=False), identity, _buy(sandbox=True)) is True


def test_pause_on_a_buy_booked_on_a_sandbox_rate_card_is_let_through(identity):
    buy = _buy(sandbox=False, rate_card="interchange-sandbox-zero-price")
    assert _tolerates_stale_revision(_request(paused=True), identity, buy) is True


def test_pause_on_a_buy_booked_on_a_paying_account_keeps_the_conflict(identity):
    assert _tolerates_stale_revision(_request(paused=True), identity, _buy(sandbox=False)) is False


def test_pause_on_a_buy_without_an_account_keeps_the_conflict(identity):
    buy = SimpleNamespace(media_buy_id="mb_1", account=None)
    assert _tolerates_stale_revision(_request(paused=True), identity, buy) is False


def test_other_change_on_a_sandbox_buy_keeps_the_conflict(identity):
    request = _request(paused=True, end_time="2030-01-01T00:00:00Z")
    assert _tolerates_stale_revision(request, identity, _buy(sandbox=True)) is False
