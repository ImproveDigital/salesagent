"""``get_adcp_capabilities`` declares the geo targeting the tenant's ad server executes.

Buyers read ``media_buy.execution.targeting`` to know which targeting a
``create_media_buy`` overlay may carry, and ``media_buy.portfolio.primary_countries``
to decide whether a brief is worth sending at all.
"""

from __future__ import annotations

from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import patch

from adcp.decisioning import DecisioningCapabilities
from adcp.decisioning.capabilities import MediaBuy, WebhookSigning

from core.platforms._capabilities_envelope import capabilities_for_request

_ENVELOPE = "core.platforms._capabilities_envelope"


@contextmanager
def _tenant(adapter_type: str | None, product_countries: list[list[str] | None], domains: list[str]):
    with (
        patch(f"{_ENVELOPE}._adapter_type_for_tenant_id", return_value=adapter_type),
        patch(f"{_ENVELOPE}._product_countries_for_tenant_id", return_value=product_countries),
        patch(f"{_ENVELOPE}._publisher_domains_for_tenant_id", return_value=domains),
        patch(f"{_ENVELOPE}._brand_json_url_for_tenant_id", return_value=None),
        patch("src.services.webhook_signing.load_active_signing_credential", return_value=None),
    ):
        yield


def _media_buy(
    adapter_type: str | None,
    product_countries: list[list[str] | None] | None = None,
    domains: list[str] | None = None,
) -> dict:
    base = DecisioningCapabilities(
        media_buy=MediaBuy(supported_pricing_models=["cpm"], supports_proposals=True),
        webhook_signing=WebhookSigning(supported=False, legacy_hmac_fallback=True),
    )
    with _tenant(adapter_type, product_countries or [], ["spel.nl"] if domains is None else domains):
        scoped = capabilities_for_request(base, context=SimpleNamespace(tenant_id="tenant_1"))
    media_buy = scoped.media_buy if scoped is not None else base.media_buy
    assert media_buy is not None
    return media_buy.model_dump(mode="json", exclude_none=True)


class TestExecutionTargeting:
    def test_gam_tenant_declares_what_gam_executes(self):
        assert _media_buy("google_ad_manager")["execution"]["targeting"] == {
            "geo_countries": True,
            "geo_regions": True,
            "geo_metros": {"nielsen_dma": True},
            "geo_postal_areas": {"us_zip": True},
        }

    def test_improve_digital_tenant_declares_countries_and_regions_only(self):
        assert _media_buy("improvedigital")["execution"]["targeting"] == {
            "geo_countries": True,
            "geo_regions": True,
        }

    def test_broadstreet_tenant_does_not_claim_region_targeting(self):
        targeting = _media_buy("broadstreet")["execution"]["targeting"]

        assert targeting["geo_countries"] is True
        assert targeting["geo_regions"] is False

    def test_adapter_type_is_matched_case_insensitively(self):
        assert _media_buy("GAM")["execution"]["targeting"]["geo_countries"] is True

    def test_nothing_is_declared_when_the_ad_server_is_unknown(self):
        assert "execution" not in _media_buy("no_such_adapter")
        assert "execution" not in _media_buy(None)


class TestPrimaryCountries:
    def test_lists_the_countries_the_products_are_sold_in(self):
        portfolio = _media_buy("google_ad_manager", [["NL", "BE"], ["DE", "NL"]])["portfolio"]

        assert portfolio["primary_countries"] == ["BE", "DE", "NL"]
        assert portfolio["publisher_domains"] == ["spel.nl"]

    def test_omitted_when_a_product_is_sold_in_every_country(self):
        """The list is an exhaustive allowlist: a product with no restriction makes it unknowable."""
        assert "primary_countries" not in _media_buy("google_ad_manager", [["NL"], None])["portfolio"]
        assert "primary_countries" not in _media_buy("google_ad_manager", [["NL"], []])["portfolio"]

    def test_omitted_when_the_tenant_has_no_products(self):
        assert "primary_countries" not in _media_buy("google_ad_manager", [])["portfolio"]

    def test_values_that_are_not_country_codes_make_the_list_unknowable(self):
        assert "primary_countries" not in _media_buy("google_ad_manager", [["NL"], ["Netherlands"]])["portfolio"]

    def test_no_portfolio_without_publisher_domains(self):
        """The schema requires ``publisher_domains`` on a portfolio."""
        assert "portfolio" not in _media_buy("google_ad_manager", [["NL", "BE"]], domains=[])
