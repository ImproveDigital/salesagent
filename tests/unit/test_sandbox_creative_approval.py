"""A sandbox buy books without approval, so its reviewed creatives upload without a second gate.

The adapter holds creative uploads for manual approval on its own. Creatives
already approved in the library skip that hold on a sandbox buy; a creative
still awaiting review keeps it.
"""

from __future__ import annotations

from types import SimpleNamespace

from src.core.tools.media_buy_create import _skip_adapter_approval_for_reviewed_sandbox_creatives


def _adapter() -> SimpleNamespace:
    return SimpleNamespace(manual_approval_operations={"update_media_buy", "add_creative_assets"})


def _creative(status: str) -> SimpleNamespace:
    return SimpleNamespace(status=status)


class TestSandboxCreativeApproval:
    def test_approved_creatives_on_a_sandbox_buy_skip_the_adapter_gate(self):
        adapter = _adapter()

        _skip_adapter_approval_for_reviewed_sandbox_creatives(adapter, True, [_creative("approved")])

        assert adapter.manual_approval_operations == {"update_media_buy"}

    def test_a_creative_awaiting_review_keeps_the_gate(self):
        adapter = _adapter()

        _skip_adapter_approval_for_reviewed_sandbox_creatives(
            adapter, True, [_creative("approved"), _creative("pending_review")]
        )

        assert "add_creative_assets" in adapter.manual_approval_operations

    def test_a_live_buy_keeps_the_gate(self):
        adapter = _adapter()

        _skip_adapter_approval_for_reviewed_sandbox_creatives(adapter, False, [_creative("approved")])

        assert "add_creative_assets" in adapter.manual_approval_operations

    def test_no_creatives_leaves_the_gate_alone(self):
        adapter = _adapter()

        _skip_adapter_approval_for_reviewed_sandbox_creatives(adapter, True, [])

        assert "add_creative_assets" in adapter.manual_approval_operations
