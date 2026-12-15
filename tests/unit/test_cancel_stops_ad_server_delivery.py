"""A canceled media buy stops delivering in the ad server.

Marking the buy canceled in our own records is not enough: GAM keeps serving
an order until its line items are paused or the order is archived.
"""

from __future__ import annotations

from unittest.mock import MagicMock, Mock

from src.adapters.gam.managers.orders import GAMOrdersManager
from src.core.schemas import UpdateMediaBuyError, UpdateMediaBuyRequest, UpdateMediaBuySuccess
from src.core.testing_hooks import AdCPTestContext
from src.core.tools.media_buy_update import _update_media_buy_impl
from tests.factories import PrincipalFactory
from tests.factories.spec_required_kwargs import required_request_kwargs


class _Gam:
    """Stand-in for GAM's line item and order services."""

    def __init__(self, line_item_statuses: dict[int, str], pausable: bool = True, archivable: bool = True):
        self.line_item_statuses = line_item_statuses
        self.pausable = pausable
        self.archivable = archivable
        self.line_item_actions: list[str] = []
        self.order_actions: list[str] = []
        self._requested_id: int | None = None

    def get_service(self, name: str):
        return self

    def getLineItemsByStatement(self, statement):
        self._requested_id = next(v["value"]["value"] for v in statement["values"] if v["key"] == "lineItemId")
        status = self.line_item_statuses.get(int(self._requested_id))
        return {"results": [{"id": self._requested_id, "status": status}] if status else []}

    def performLineItemAction(self, action, statement):
        self.line_item_actions.append(action["xsi_type"])
        return {"numChanges": 1 if self.pausable else 0}

    def performOrderAction(self, action, statement):
        self.order_actions.append(action["xsi_type"])
        if not self.archivable:
            raise RuntimeError("GAM refused the archive")
        return {"numChanges": 1}


def _orders_manager(gam: _Gam) -> GAMOrdersManager:
    return GAMOrdersManager(gam, "12345", "67890")


class TestGamStopsACanceledOrder:
    def test_every_line_item_is_paused(self):
        gam = _Gam({111: "DELIVERING", 222: "READY"})
        assert _orders_manager(gam).stop_order_delivery("900", ["111", "222"]) is True
        assert gam.line_item_actions == ["PauseLineItems", "PauseLineItems"]
        assert gam.order_actions == []

    def test_finished_line_item_needs_no_action(self):
        gam = _Gam({111: "COMPLETED", 222: "DELIVERING"})
        assert _orders_manager(gam).stop_order_delivery("900", ["111", "222"]) is True
        assert gam.line_item_actions == ["PauseLineItems"]
        assert gam.order_actions == []

    def test_order_is_archived_when_a_line_item_cannot_be_paused(self):
        gam = _Gam({111: "DRAFT"}, pausable=False)
        assert _orders_manager(gam).stop_order_delivery("900", ["111"]) is True
        assert gam.order_actions == ["ArchiveOrders"]

    def test_order_is_archived_when_it_has_no_line_items(self):
        gam = _Gam({})
        assert _orders_manager(gam).stop_order_delivery("900", []) is True
        assert gam.order_actions == ["ArchiveOrders"]

    def test_buy_without_a_gam_order_has_nothing_to_stop(self):
        gam = _Gam({})
        assert _orders_manager(gam).stop_order_delivery("gam_order_1a2b3c4d", []) is True
        assert gam.line_item_actions == []
        assert gam.order_actions == []

    def test_failure_is_reported_when_neither_works(self):
        gam = _Gam({111: "DRAFT"}, pausable=False, archivable=False)
        assert _orders_manager(gam).stop_order_delivery("900", ["111"]) is False


def _identity():
    return PrincipalFactory.make_identity(
        principal_id="principal_test",
        tenant_id="tenant_test",
        tenant={"tenant_id": "tenant_test", "name": "Test Tenant"},
        testing_context=AdCPTestContext(dry_run=False),
    )


def _active_buy(standard_mocks) -> MagicMock:
    buy = MagicMock()
    buy.status = "active"
    standard_mocks["uow_instance"].media_buys.get_by_id.return_value = buy
    standard_mocks["uow_instance"].media_buys.get_by_id_for_update.return_value = buy
    return buy


def _cancel(media_buy_id: str):
    request = UpdateMediaBuyRequest(**required_request_kwargs(), media_buy_id=media_buy_id, canceled=True)
    return _update_media_buy_impl(req=request, identity=_identity())


class TestCancelTellsTheAdServer:
    def test_cancel_asks_the_adapter_to_stop_delivery(self, standard_mocks):
        _active_buy(standard_mocks)
        standard_mocks["adapter_instance"].cancel_media_buy = Mock(return_value=True)

        result = _cancel("mb_cancel")

        assert isinstance(result, UpdateMediaBuySuccess)
        standard_mocks["adapter_instance"].cancel_media_buy.assert_called_once_with("mb_cancel")
        standard_mocks["uow_instance"].media_buys.update_fields.assert_called_once_with("mb_cancel", status="canceled")

    def test_cancel_fails_when_the_ad_server_keeps_delivering(self, standard_mocks):
        _active_buy(standard_mocks)
        standard_mocks["adapter_instance"].cancel_media_buy = Mock(return_value=False)

        result = _cancel("mb_cancel")

        assert isinstance(result, UpdateMediaBuyError)
        assert result.errors[0].code == "cancel_not_applied"
        standard_mocks["uow_instance"].media_buys.update_fields.assert_not_called()
