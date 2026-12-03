"""Each package's creatives are attached to that package's own line item.

Two packages on one product share a creative: it is uploaded once, for the
first package, so the second package's line item only gets it through the
explicit association. That needs the line item GAM booked for the package,
which GAM reports in a mapping on the response rather than on the package.
"""

from __future__ import annotations

from types import SimpleNamespace

from src.adapters.gam.managers.creatives import GAMCreativesManager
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


FIRST_PACKAGE = "pkg_prod_9a3b548c_3caf6bbe_1"
SECOND_PACKAGE = "pkg_prod_9a3b548c_91379b91_2"
# Both line items carry the product id, as two packages on one product do.
LINE_ITEMS_BY_NAME = {"Campaign - prod_9a3b548c": 111, "Campaign - prod_9a3b548c #2": 222}


def _manager(booked: dict[str, int]) -> GAMCreativesManager:
    manager = GAMCreativesManager.__new__(GAMCreativesManager)
    manager.dry_run = False
    manager.adapter = None
    manager._booked_line_item_ids = lambda package_ids: {p: booked[p] for p in package_ids if p in booked}
    return manager


def _attach(manager: GAMCreativesManager, gam_creative_id: int, package_ids: list[str]) -> list[dict]:
    service = _LicaService()
    asset = {"creative_id": "cr", "package_assignments": [{"package_id": p, "weight": 100} for p in package_ids]}
    manager._associate_creative_with_line_items(gam_creative_id, asset, LINE_ITEMS_BY_NAME, service)
    return service.created


class TestUploadAttachesToThePackageLineItem:
    BOOKED = {FIRST_PACKAGE: 111, SECOND_PACKAGE: 222}

    def test_creative_for_the_second_package_goes_to_the_second_line_item(self):
        created = _attach(_manager(self.BOOKED), 987, [SECOND_PACKAGE])

        assert created == [{"creativeId": 987, "lineItemId": 222}]

    def test_different_creatives_on_two_packages_of_one_product_stay_apart(self):
        manager = _manager(self.BOOKED)

        first = _attach(manager, 501, [FIRST_PACKAGE])
        second = _attach(manager, 502, [SECOND_PACKAGE])

        assert first == [{"creativeId": 501, "lineItemId": 111}]
        assert second == [{"creativeId": 502, "lineItemId": 222}]

    def test_creative_shared_by_both_packages_is_attached_to_both_line_items(self):
        created = _attach(_manager(self.BOOKED), 987, [FIRST_PACKAGE, SECOND_PACKAGE])

        assert created == [{"creativeId": 987, "lineItemId": 111}, {"creativeId": 987, "lineItemId": 222}]

    def test_package_without_a_stored_line_item_is_matched_by_name(self):
        created = _attach(_manager({}), 987, [FIRST_PACKAGE])

        assert created == [{"creativeId": 987, "lineItemId": 111}]


class _CreativeService:
    def createCreatives(self, creatives: list[dict]) -> list[dict]:
        return [{"id": 138500000000 + index} for index, _ in enumerate(creatives)]


class _LineItem(dict):
    """A GAM line item: read by key for its name and id, by attribute for its placeholders."""

    creativePlaceholders = [{"size": {"width": 300, "height": 250}, "creativeSizeType": "PIXEL"}]


class _LineItemLookup:
    def getLineItemsByStatement(self, statement):
        return SimpleNamespace(
            results=[_LineItem(name=name, id=item_id) for name, item_id in LINE_ITEMS_BY_NAME.items()]
        )


class TestUploadReportsTheGamCreativeId:
    """The create flow attaches the creative to later line items by the id the upload reports."""

    def _upload(self) -> list:
        services = {
            "CreativeService": _CreativeService(),
            "LineItemCreativeAssociationService": _LicaService(),
            "LineItemService": _LineItemLookup(),
        }
        statement = SimpleNamespace(ToStatement=lambda: None)
        statement.Where = lambda clause: statement
        statement.WithBindVariable = lambda name, value: statement
        client_manager = SimpleNamespace(
            get_service=lambda name: services[name], get_statement_builder=lambda: statement
        )
        manager = GAMCreativesManager(client_manager, "12345")
        manager._booked_line_item_ids = lambda package_ids: {FIRST_PACKAGE: 111}
        asset = {
            "creative_id": "buyer_creative_a",
            "name": "Creative A",
            "package_assignments": [{"package_id": FIRST_PACKAGE, "weight": 100}],
            "width": 300,
            "height": 250,
            "snippet": "<script src='https://cdn.example.com/tag.js'></script>",
            "snippet_type": "javascript",
        }
        from datetime import UTC, datetime

        return manager.add_creative_assets("4272338836", [asset], datetime.now(UTC))

    def test_status_carries_the_gam_creative_id_and_keeps_the_buyer_id(self):
        (status,) = self._upload()

        assert status.status == "approved"
        assert status.creative_id == "138500000000"
        assert status.asset_id == "buyer_creative_a"

    def test_reported_id_can_be_attached_to_another_line_item(self):
        (status,) = self._upload()
        service = _LicaService()

        results = _adapter(service).associate_creatives(["222"], [status.creative_id])

        assert service.created == [{"creativeId": 138500000000, "lineItemId": 222}]
        assert results[0]["status"] == "success"
