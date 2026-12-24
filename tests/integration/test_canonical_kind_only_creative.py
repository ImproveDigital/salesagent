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


def _routed_to(tenant_id: str):
    """A request context as the framework builds it: the account carries the routed tenant."""
    from types import SimpleNamespace

    return SimpleNamespace(account=SimpleNamespace(metadata={"tenant_id": tenant_id}))


class _ImplReached(Exception):
    """Raised by the stubbed impl: the request got past the format translation."""


class TestKindOnlyCreativeThroughTheDelegate:
    """The platform delegate looks the formats up for the tenant the request was routed to."""

    def test_sync_creatives_reaches_the_impl_with_the_product_format(self, integration_db):
        import asyncio
        from unittest.mock import MagicMock, patch

        from adcp.types import SyncCreativesRequest as CanonicalSyncCreativesRequest

        from core.platforms import _delegate
        from src.core.schemas import SyncCreativesResponse
        from tests.factories import PrincipalFactory

        with ProductEnv(tenant_id="ko_t3", principal_id="ko_p3"):
            tenant = TenantFactory(tenant_id="ko_t3")
            ProductFactory(tenant=tenant, product_id="ko_wide3", format_ids=_formats((728, 90), (970, 90)))
            identity = PrincipalFactory.make_identity(tenant_id="ko_t3", principal_id="ko_p3")
            impl = MagicMock(return_value=SyncCreativesResponse(creatives=[], failed_creatives=[]))
            request = CanonicalSyncCreativesRequest.model_validate(
                {
                    "account": {"account_id": "acc_any"},
                    "idempotency_key": "33333333-3333-4333-8333-333333333333",
                    "creatives": [_image(728, 90)],
                }
            )
            with (
                patch.object(_delegate, "_build_identity", return_value=identity),
                patch.object(_delegate, "_sync_creatives_impl", new=impl),
                patch.object(_delegate, "enrich_identity_with_account", side_effect=lambda ident, _account: ident),
                patch.object(_delegate, "_emit_creative_created_for_new_creatives"),
            ):
                asyncio.run(_delegate._delegate_sync_creatives(request, _routed_to("ko_t3")))

        assert impl.call_args.kwargs["creatives"][0]["format_id"] == _ref("display_image", 728, 90)

    def test_create_media_buy_inline_creative_reaches_the_impl_with_the_product_format(self, integration_db):
        import asyncio
        from unittest.mock import AsyncMock, patch

        from core.platforms import _delegate
        from tests.factories import PrincipalFactory

        with ProductEnv(tenant_id="ko_t4", principal_id="ko_p4"):
            tenant = TenantFactory(tenant_id="ko_t4")
            ProductFactory(tenant=tenant, product_id="ko_wide4", format_ids=_formats((728, 90), (970, 90)))
            identity = PrincipalFactory.make_identity(tenant_id="ko_t4", principal_id="ko_p4")
            impl = AsyncMock(side_effect=_ImplReached)
            request = {
                "idempotency_key": "44444444-4444-4444-8444-444444444444",
                "account": {"account_id": "acc_any"},
                "brand": {"domain": "brand.example"},
                "start_time": "2030-01-01T00:00:00Z",
                "end_time": "2030-01-05T00:00:00Z",
                "packages": [
                    {
                        "product_id": "ko_wide4",
                        "budget": 10,
                        "pricing_option_id": "cpm_eur_fixed",
                        "creatives": [_image(728, 90)],
                    }
                ],
            }
            with (
                patch.object(_delegate, "_build_identity", return_value=identity),
                patch.object(_delegate, "_create_media_buy_impl", new=impl),
                patch.object(_delegate, "_enrich_resolved_account_identity", side_effect=lambda ident, _account: ident),
            ):
                with pytest.raises(Exception) as raised:  # noqa: PT011 - the stub's own exception, possibly wrapped
                    asyncio.run(_delegate._delegate_create_media_buy(request, _routed_to("ko_t4")))

        assert impl.called, f"request was rejected before the impl: {raised.value!r}"
        forwarded = impl.call_args.args[0].packages[0].creatives[0]
        format_id = forwarded.format_id
        assert (format_id.id, format_id.width, format_id.height) == ("display_image", 728, 90)
