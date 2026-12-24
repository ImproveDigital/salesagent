"""A canonical creative may name only its ``format_kind`` (AdCP 3.1+ creative-asset).

``format_option_ref`` is optional on the wire: it is required only when the
target product declares several options of the same kind. A buyer that sends
``format_kind`` alone must be routed to the one product format it can mean,
and rejected only when that is genuinely ambiguous.
"""

from __future__ import annotations

from unittest.mock import patch

import pytest

from core.platforms import _canonical_formats as bridge
from src.core.exceptions import AdCPInvalidRequestError

AAO = "https://creative.adcontextprotocol.org"


def _ref(fmt_id: str, width: int, height: int) -> dict:
    return {"agent_url": AAO, "id": fmt_id, "width": width, "height": height}


# The formats of a display product sold in two sizes, three creative types each.
PRODUCT_FORMATS = [
    _ref(fmt_id, width, height)
    for width, height in ((728, 90), (970, 90))
    for fmt_id in ("display_image", "display_html", "display_js")
]


@pytest.fixture(autouse=True)
def _fresh_index():
    bridge.reset_for_tests()
    yield
    bridge.reset_for_tests()


@pytest.fixture
def product_formats():
    with patch.object(bridge, "_tenant_format_refs", return_value=PRODUCT_FORMATS) as lookup:
        yield lookup


def _image_creative(**extra) -> dict:
    return {"creative_id": "c1", "name": "Banner", "format_kind": "image", "assets": {}, **extra}


class TestSyncCreativesKindOnly:
    def test_size_in_format_parameters_selects_the_format(self, product_formats):
        creative = _image_creative(format_parameters={"width": 728, "height": 90})
        out = bridge.legacy_request_payload("sync_creatives", {"creatives": [creative]})["creatives"][0]
        assert out["format_id"] == _ref("display_image", 728, 90)
        assert "format_kind" not in out

    def test_size_of_the_image_asset_selects_the_format(self, product_formats):
        creative = _image_creative(
            assets={
                "image_main": {"asset_type": "image", "url": "https://cdn.example/a.jpg", "width": 970, "height": 90},
                "landing_page_url": {"asset_type": "url", "url": "https://brand.example"},
            }
        )
        out = bridge.legacy_request_payload("sync_creatives", {"creatives": [creative]})["creatives"][0]
        assert out["format_id"] == _ref("display_image", 970, 90)

    def test_no_size_and_several_options_of_the_kind_is_rejected(self, product_formats):
        with pytest.raises(AdCPInvalidRequestError, match="without a format_option_ref"):
            bridge.legacy_request_payload("sync_creatives", {"creatives": [_image_creative()]})

    def test_size_the_seller_does_not_sell_is_rejected(self, product_formats):
        creative = _image_creative(format_parameters={"width": 300, "height": 250})
        with pytest.raises(AdCPInvalidRequestError, match="without a format_option_ref"):
            bridge.legacy_request_payload("sync_creatives", {"creatives": [creative]})

    def test_explicit_option_ref_needs_no_product_lookup(self, product_formats):
        option_id = bridge.declaration_for_legacy_ref(_ref("display_image", 728, 90)).format_option_id
        creative = _image_creative(format_option_ref={"scope": "product", "format_option_id": option_id})
        out = bridge.legacy_request_payload("sync_creatives", {"creatives": [creative]})["creatives"][0]
        assert out["format_id"] == _ref("display_image", 728, 90)
        product_formats.assert_not_called()


class TestInlinePackageCreativeKindOnly:
    def test_resolved_against_the_package_product(self, product_formats):
        body = bridge.legacy_request_payload(
            "create_media_buy",
            {
                "packages": [
                    {
                        "product_id": "prod_1",
                        "creatives": [_image_creative(format_parameters={"width": 728, "height": 90})],
                    }
                ]
            },
        )
        assert body["packages"][0]["creatives"][0]["format_id"] == _ref("display_image", 728, 90)
        assert product_formats.call_args.kwargs["product_id"] == "prod_1"


class TestHandlerDispatchKindOnly:
    """The creative a storefront buyer sends (kind + size, no option ref) reaches the impl."""

    def test_sync_creatives_kind_only_request_reaches_impl_with_format_id(self, product_formats):
        import asyncio
        from unittest.mock import MagicMock

        from adcp.decisioning.serve import create_adcp_server_from_platform
        from adcp.server.base import ToolContext
        from adcp.types import SyncCreativesRequest as CanonicalSyncCreativesRequest

        from core.platforms.mock import MockSellerPlatform
        from src.core.schemas import SyncCreativesResponse
        from tests.helpers.core_platform import make_active_tenant_session

        impl_mock = MagicMock(return_value=SyncCreativesResponse(creatives=[], failed_creatives=[]))
        with (
            patch("core.stores.accounts.get_db_session", return_value=make_active_tenant_session()),
            patch("core.platforms._delegate._sync_creatives_impl", new=impl_mock),
            patch(
                "core.platforms._delegate.get_tenant_by_id", return_value={"tenant_id": "demo-tenant", "name": "Demo"}
            ),
            patch(
                "core.platforms._delegate.enrich_identity_with_account", side_effect=lambda identity, _account: identity
            ),
            patch("core.platforms._delegate._emit_creative_created_for_new_creatives"),
        ):
            handler, _executor, _registry = create_adcp_server_from_platform(
                MockSellerPlatform(), auto_emit_completion_webhooks=False
            )
            request = {
                "account": {"account_id": "demo-tenant:demo"},
                "idempotency_key": "22222222-2222-4222-8222-222222222222",
                "creatives": [
                    {
                        "creative_id": "c1",
                        "name": "Automotive 728x90 banner",
                        "format_kind": "image",
                        "format_parameters": {"width": 728, "height": 90},
                        "assets": {
                            "image_main": {
                                "asset_type": "image",
                                "url": "https://cdn.example/728x90.jpg",
                                "width": 728,
                                "height": 90,
                            },
                            "landing_page_url": {
                                "asset_type": "url",
                                "url": "https://brand.example",
                                "url_type": "clickthrough",
                            },
                        },
                    }
                ],
            }
            params = CanonicalSyncCreativesRequest.model_validate(request)
            result = asyncio.run(handler.sync_creatives(params, ToolContext()))
        assert isinstance(result, dict)
        forwarded = impl_mock.call_args.kwargs["creatives"][0]
        assert forwarded["format_id"] == _ref("display_image", 728, 90)
        assert "format_kind" not in forwarded
        # The seller's formats are looked up for the tenant the request was routed to.
        assert product_formats.call_args.args[0] == "demo-tenant"
