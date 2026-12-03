"""Each package's creatives are attached to that package's own line item.

Two packages on one product share a creative: it is uploaded once, for the
first package, so the second package's line item only gets it through the
explicit association. That needs the line item GAM booked for the package,
which GAM reports in a mapping on the response rather than on the package.
"""

from __future__ import annotations

from types import SimpleNamespace

from src.adapters.google_ad_manager import GoogleAdManager
from src.core.tools.media_buy_create import _package_line_item_id


def _response(**extra) -> SimpleNamespace:
    packages = [SimpleNamespace(package_id="pkg_1"), SimpleNamespace(package_id="pkg_2")]
    return SimpleNamespace(packages=packages, **extra)


class TestPackageLineItemId:
    def test_each_package_resolves_to_its_own_line_item_from_the_gam_mapping(self):
        response = _response(_platform_line_item_ids={"pkg_1": 111, "pkg_2": 222})

        assert _package_line_item_id(response, 0) == "111"
        assert _package_line_item_id(response, 1) == "222"

    def test_line_item_on_the_package_itself_is_used(self):
        response = SimpleNamespace(packages=[SimpleNamespace(package_id="pkg_1", platform_line_item_id="li_9")])

        assert _package_line_item_id(response, 0) == "li_9"

    def test_adapter_that_reports_no_line_items_gives_none(self):
        assert _package_line_item_id(_response(), 1) is None

    def test_index_beyond_the_response_packages_gives_none(self):
        assert _package_line_item_id(_response(_platform_line_item_ids={"pkg_1": 111}), 5) is None


class _LicaService:
    def __init__(self, error: str | None = None) -> None:
        self.created: list[dict] = []
        self.error = error

    def createLineItemCreativeAssociations(self, associations: list[dict]) -> list[dict]:
        if self.error:
            raise RuntimeError(self.error)
        self.created.extend(associations)
        return associations


def _adapter(service: _LicaService) -> GoogleAdManager:
    adapter = GoogleAdManager.__new__(GoogleAdManager)
    adapter.dry_run = False
    adapter.creatives_manager = object()
    adapter.client_manager = SimpleNamespace(get_service=lambda name: service)
    adapter.log = lambda message: None
    return adapter


class TestGamAssociateCreatives:
    def test_creative_is_attached_to_the_given_line_item(self):
        service = _LicaService()

        results = _adapter(service).associate_creatives(["222"], ["987"])

        assert service.created == [{"creativeId": 987, "lineItemId": 222}]
        assert results[0]["status"] == "success"

    def test_creative_already_on_the_line_item_counts_as_attached(self):
        service = _LicaService(error="[CommonError.ALREADY_EXISTS @ [0]]")

        results = _adapter(service).associate_creatives(["111"], ["987"])

        assert results == [{"line_item_id": "111", "creative_id": "987", "status": "success"}]

    def test_other_failures_are_reported(self):
        service = _LicaService(error="[LineItemCreativeAssociationError.CREATIVE_SIZE_MISMATCH]")

        results = _adapter(service).associate_creatives(["111"], ["987"])

        assert results[0]["status"] == "failed"
