"""Production must tell the SDK that salesagent owns task webhooks.

A tenant with an active webhook signing key advertises
``webhook_signing_managed_externally``. adcp 8 answers ``get_adcp_capabilities``
with ``INVALID_REQUEST`` for such a tenant unless the SDK's own task-webhook
emitter is switched off, so the production ``serve()`` arguments must say so.
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch


def test_production_serve_switches_off_sdk_task_webhooks():
    from core import main as core_main

    with (
        patch.object(core_main, "build_router", return_value=MagicMock()),
        patch("src.admin.app.create_app", return_value=MagicMock()),
        patch("core.main.build_subdomain_router", return_value=MagicMock()),
    ):
        kwargs = core_main._serve_kwargs(include_scheduler=True, include_subdomain_routing=True)

    assert kwargs["auto_emit_task_webhooks"] is False
