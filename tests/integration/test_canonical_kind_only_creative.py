"""A creative that names only its ``format_kind`` is routed by the seller's own products.

The size the creative states picks one of the formats the tenant's products
sell; an inline creative is matched against its package's product only.
"""

import pytest

from core.platforms import _canonical_formats as bridge
from src.core.exceptions import AdCPInvalidRequestError
from tests.factories import ProductFactory, TenantFactory
from tests.harness.product import ProductEnv

pytestmark = [pytest.mark.integration, pytest.mark.requires_db]

AAO = "https://creative.adcontextprotocol.org"


def _ref(fmt_id: str, width: int, height: int) -> dict:
    return {"agent_url": AAO, "id": fmt_id, "width": width, "height": height}


def _formats(*sizes: tuple[int, int]) -> list[dict]:
    return [_ref(fmt_id, w, h) for w, h in sizes for fmt_id in ("display_image", "display_html", "display_js")]


def _image(width: int, height: int) -> dict:
    return {
        "creative_id": "c1",
        "name": "Banner",
        "format_kind": "image",
        "format_parameters": {"width": width, "height": height},
        "assets": {},
    }


@pytest.fixture(autouse=True)
def _fresh_index():
    bridge.reset_for_tests()
    yield
    bridge.reset_for_tests()


class TestKindOnlyCreativeAgainstProducts:
    def test_sync_creatives_uses_any_product_of_the_tenant(self, integration_db):
        with ProductEnv(tenant_id="ko_t1", principal_id="ko_p1"):
            tenant = TenantFactory(tenant_id="ko_t1")
            ProductFactory(tenant=tenant, product_id="ko_wide", format_ids=_formats((728, 90), (970, 90)))
            ProductFactory(tenant=tenant, product_id="ko_box", format_ids=_formats((300, 250)))

            body = bridge.legacy_request_payload("sync_creatives", {"creatives": [_image(300, 250)]}, tenant_id="ko_t1")

        assert body["creatives"][0]["format_id"] == _ref("display_image", 300, 250)

    def test_inline_creative_is_matched_against_its_package_product_only(self, integration_db):
        with ProductEnv(tenant_id="ko_t2", principal_id="ko_p2"):
            tenant = TenantFactory(tenant_id="ko_t2")
            ProductFactory(tenant=tenant, product_id="ko_wide2", format_ids=_formats((728, 90), (970, 90)))
            ProductFactory(tenant=tenant, product_id="ko_box2", format_ids=_formats((300, 250)))
            request = {"packages": [{"product_id": "ko_wide2", "creatives": [_image(300, 250)]}]}

            with pytest.raises(AdCPInvalidRequestError, match="without a format_option_ref"):
                bridge.legacy_request_payload("create_media_buy", request, tenant_id="ko_t2")

            request["packages"][0]["creatives"] = [_image(728, 90)]
            body = bridge.legacy_request_payload("create_media_buy", request, tenant_id="ko_t2")

        assert body["packages"][0]["creatives"][0]["format_id"] == _ref("display_image", 728, 90)
