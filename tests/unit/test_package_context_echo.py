"""A buyer's context comes back unchanged on the buy and on each of its packages.

AdCP context is opaque correlation data: buyers match seller-assigned
``media_buy_id`` and ``package_id`` values to their own records with it, so
``create_media_buy`` and ``get_media_buys`` both hand it back as it was sent.
"""

from __future__ import annotations

from types import SimpleNamespace

from src.core.schemas import GetMediaBuysMediaBuy, GetMediaBuysPackage
from src.core.tools.media_buy_create import _package_from_config
from src.core.tools.media_buy_list import _request_package_contexts

BUY_CONTEXT = {"buyer_ref": "campaign-1", "nested": {"run": 7}}
FIRST_CONTEXT = {"line_item": "li-1"}
SECOND_CONTEXT = {"line_item": "li-2"}


class TestStoredPackageContext:
    def test_replayed_create_response_carries_the_package_context(self):
        stored = SimpleNamespace(package_id="pkg_1", package_config={"product_id": "prod_1", "context": FIRST_CONTEXT})

        package = _package_from_config(stored)

        assert package.model_dump(mode="json", exclude_none=True)["context"] == FIRST_CONTEXT

    def test_package_stored_without_a_context_has_none(self):
        stored = SimpleNamespace(package_id="pkg_1", package_config={"product_id": "prod_1"})

        assert _package_from_config(stored).context is None


class TestRequestPackageContexts:
    def test_each_package_gets_its_own_context(self):
        raw_request = {
            "context": BUY_CONTEXT,
            "packages": [
                {"package_id": "pkg_1", "context": FIRST_CONTEXT},
                {"package_id": "pkg_2", "context": SECOND_CONTEXT},
            ],
        }

        assert _request_package_contexts(raw_request) == {"pkg_1": FIRST_CONTEXT, "pkg_2": SECOND_CONTEXT}

    def test_packages_without_a_context_or_an_id_are_left_out(self):
        raw_request = {"packages": [{"package_id": "pkg_1"}, {"context": FIRST_CONTEXT}, "not-a-package"]}

        assert _request_package_contexts(raw_request) == {}

    def test_buy_without_a_stored_request_has_no_contexts(self):
        assert _request_package_contexts(None) == {}


class TestGetMediaBuysWireShape:
    def test_buy_and_package_context_are_serialized_unchanged(self):
        buy = GetMediaBuysMediaBuy(
            media_buy_id="mb_1",
            status="pending_start",
            currency="USD",
            total_budget=10.0,
            packages=[GetMediaBuysPackage(package_id="pkg_1", context=FIRST_CONTEXT)],
            context=BUY_CONTEXT,
        )

        wire = buy.model_dump(mode="json", exclude_none=True)

        assert wire["context"] == BUY_CONTEXT
        assert wire["packages"][0]["context"] == FIRST_CONTEXT

    def test_context_is_absent_when_the_buy_was_created_without_one(self):
        buy = GetMediaBuysMediaBuy(
            media_buy_id="mb_1",
            status="pending_start",
            currency="USD",
            total_budget=10.0,
            packages=[GetMediaBuysPackage(package_id="pkg_1")],
        )

        wire = buy.model_dump(mode="json", exclude_none=True)

        assert "context" not in wire
        assert "context" not in wire["packages"][0]
