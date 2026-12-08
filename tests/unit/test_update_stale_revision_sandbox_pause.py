"""A pause or resume on a sandbox account is applied even when its revision is behind.

Every other update, and every update on a paying account, keeps the CONFLICT
that optimistic concurrency requires.
"""

from __future__ import annotations

from unittest.mock import patch

import pytest

from src.core.sandbox import SandboxMode
from src.core.schemas import UpdateMediaBuyRequest
from src.core.tools.media_buy_update import _tolerates_stale_revision
from tests.factories import PrincipalFactory
from tests.factories.spec_required_kwargs import required_request_kwargs

_SANDBOX = "src.core.sandbox.sandbox_mode_for_request"


def _request(**fields) -> UpdateMediaBuyRequest:
    return UpdateMediaBuyRequest(**required_request_kwargs(), media_buy_id="mb_1", revision=1, **fields)


@pytest.fixture
def identity():
    return PrincipalFactory.make_identity(tenant_id="t1", principal_id="p1")


class TestSandboxAccount:
    @pytest.fixture(autouse=True)
    def _sandbox(self):
        with patch(_SANDBOX, return_value=SandboxMode(active=True, sources=("account.sandbox",))):
            yield

    def test_pause_is_let_through(self, identity):
        assert _tolerates_stale_revision(_request(paused=True), identity) is True

    def test_resume_is_let_through(self, identity):
        assert _tolerates_stale_revision(_request(paused=False), identity) is True

    def test_pause_combined_with_a_date_change_is_not(self, identity):
        request = _request(paused=True, end_time="2030-01-01T00:00:00Z")
        assert _tolerates_stale_revision(request, identity) is False

    def test_pause_combined_with_a_package_change_is_not(self, identity):
        request = _request(paused=True, packages=[{"package_id": "pkg_1", "budget": 10}])
        assert _tolerates_stale_revision(request, identity) is False

    def test_update_without_a_pause_is_not(self, identity):
        request = _request(packages=[{"package_id": "pkg_1", "budget": 10}])
        assert _tolerates_stale_revision(request, identity) is False


class TestPayingAccount:
    def test_pause_keeps_the_conflict(self, identity):
        with patch(_SANDBOX, return_value=SandboxMode(active=False)):
            assert _tolerates_stale_revision(_request(paused=True), identity) is False
