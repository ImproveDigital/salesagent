"""Pausing a GAM line item and clicking a URL-served display tag.

A pause has to stop serving in GAM, and a click on a trafficked tag has to
reach the buyer's click-through URL.
"""

from __future__ import annotations

from unittest.mock import Mock

from src.adapters.gam.managers.creatives import GAMCreativesManager
from src.adapters.gam.managers.orders import GAMOrdersManager


class _LineItemService:
    """Stand-in for GAM's LineItemService holding one line item."""

    def __init__(self, status: str | None, num_changes: int = 1):
        self.status = status
        self.num_changes = num_changes
        self.actions: list[str] = []
        self.updateLineItems = Mock()

    def getLineItemsByStatement(self, statement):
        if self.status is None:
            return {"results": []}
        return {"results": [{"id": 111, "status": self.status}]}

    def performLineItemAction(self, action, statement):
        self.actions.append(action["xsi_type"])
        return {"numChanges": self.num_changes}


def _orders_manager(service: _LineItemService) -> GAMOrdersManager:
    client_manager = Mock()
    client_manager.get_service.return_value = service
    return GAMOrdersManager(client_manager, "12345", "67890")


class TestPauseAndResumeUseLineItemActions:
    def test_pause_is_sent_as_a_pause_action(self):
        service = _LineItemService("DELIVERING")
        assert _orders_manager(service).pause_line_item("111") is True
        assert service.actions == ["PauseLineItems"]

    def test_resume_is_sent_as_a_resume_action(self):
        service = _LineItemService("PAUSED")
        assert _orders_manager(service).resume_line_item("111") is True
        assert service.actions == ["ResumeLineItems"]

    def test_status_is_never_written_through_an_update(self):
        service = _LineItemService("DELIVERING")
        _orders_manager(service).pause_line_item("111")
        service.updateLineItems.assert_not_called()

    def test_pause_of_a_finished_line_item_succeeds_without_an_action(self):
        service = _LineItemService("COMPLETED")
        assert _orders_manager(service).pause_line_item("111") is True
        assert service.actions == []

    def test_resume_of_a_finished_line_item_succeeds_without_an_action(self):
        service = _LineItemService("COMPLETED")
        assert _orders_manager(service).resume_line_item("111") is True
        assert service.actions == []

    def test_pause_of_an_already_paused_line_item_succeeds_without_an_action(self):
        service = _LineItemService("PAUSED")
        assert _orders_manager(service).pause_line_item("111") is True
        assert service.actions == []

    def test_action_that_changes_nothing_is_a_failure(self):
        service = _LineItemService("DELIVERING", num_changes=0)
        assert _orders_manager(service).pause_line_item("111") is False

    def test_unknown_line_item_is_a_failure(self):
        service = _LineItemService(None)
        assert _orders_manager(service).pause_line_item("111") is False

    def test_gam_error_is_a_failure(self):
        service = _LineItemService("DELIVERING")
        service.performLineItemAction = Mock(side_effect=Exception("LineItemOperationError.NOT_APPLICABLE"))
        assert _orders_manager(service).pause_line_item("111") is False


_TAG_SNIPPET = '<iframe src="https://buyer.example/tag.html" width="120" height="600"></iframe>'
# As the adapter receives it: macros GAM can fill are already mapped, the rest are untouched.
_CLICK_URL = "https://clicks.example/clk?cid=c1&cb=%%CACHEBUSTER%%&bundle={APP_BUNDLE}&domain=%%SITE%%&gdpr=${GDPR}"


def _tag_asset(**overrides) -> dict:
    asset = {
        "creative_id": "c1",
        "name": "Tag",
        "width": 120,
        "height": 600,
        "snippet": _TAG_SNIPPET,
        "snippet_type": "html",
        "trackers_in_snippet": True,
        "click_url": _CLICK_URL,
    }
    asset.update(overrides)
    return asset


class TestTagClickReachesTheBuyerClickUrl:
    def setup_method(self):
        self.manager = GAMCreativesManager(Mock(), "12345")

    def test_click_goes_through_gam_to_the_buyer_click_url(self):
        snippet = self.manager._create_third_party_creative(_tag_asset())["snippet"]
        assert 'href="%%CLICK_URL_UNESC%%https://clicks.example/clk?cid=c1&amp;' in snippet

    def test_mapped_macros_are_kept_and_unfillable_ones_dropped(self):
        snippet = self.manager._create_third_party_creative(_tag_asset())["snippet"]
        assert "cb=%%CACHEBUSTER%%" in snippet
        assert "domain=%%SITE%%" in snippet
        assert "gdpr=${GDPR}" in snippet
        assert "bundle=" not in snippet

    def test_tag_itself_is_still_served(self):
        snippet = self.manager._create_third_party_creative(_tag_asset())["snippet"]
        assert _TAG_SNIPPET in snippet

    def test_tag_without_a_click_url_is_left_as_sent(self):
        creative = self.manager._create_third_party_creative(_tag_asset(click_url=None))
        assert creative["snippet"] == _TAG_SNIPPET

    def test_buyer_written_snippet_is_left_as_sent(self):
        creative = self.manager._create_third_party_creative(_tag_asset(trackers_in_snippet=False))
        assert creative["snippet"] == _TAG_SNIPPET


class TestImageClickUrlCarriesNoUnfilledMacro:
    def setup_method(self):
        self.manager = GAMCreativesManager(Mock(), "12345")

    def _image_asset(self, click_url: str) -> dict:
        return {
            "creative_id": "c2",
            "name": "Image",
            "width": 300,
            "height": 250,
            "url": "https://buyer.example/banner.png",
            "asset_type": "image",
            "click_url": click_url,
        }

    def test_parameter_gam_cannot_fill_is_left_out_of_the_destination(self):
        creative = self.manager._create_hosted_asset_creative(self._image_asset(_CLICK_URL))
        assert creative["destinationUrl"] == (
            "https://clicks.example/clk?cid=c1&cb=%%CACHEBUSTER%%&domain=%%SITE%%&gdpr=${GDPR}"
        )

    def test_destination_without_macros_is_kept_as_sent(self):
        creative = self.manager._create_hosted_asset_creative(self._image_asset("https://buyer.example/landing?a=1"))
        assert creative["destinationUrl"] == "https://buyer.example/landing?a=1"
