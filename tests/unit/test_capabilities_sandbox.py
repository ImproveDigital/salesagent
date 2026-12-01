"""Capabilities tell buyers that sandbox accounts are available.

Sandbox accounts are served (zero-budget bookings), so the capabilities must
say so; the SDK default of ``false`` tells a buyer there are none to test with.
"""

from __future__ import annotations

from unittest.mock import patch


def test_router_capabilities_declare_sandbox_accounts() -> None:
    from core.main import build_router

    # The proposal managers need a database; the capabilities are constants.
    with patch("core.main._build_proposal_managers", return_value={}):
        router = build_router()

    assert router.capabilities.account is not None
    assert router.capabilities.account.sandbox is True
