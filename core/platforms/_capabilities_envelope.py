"""Request-scoped ``get_adcp_capabilities`` helpers.

AdCP SDK beta 4 exposes
``DecisioningPlatform.get_adcp_capabilities_for_request()`` for typed,
request-scoped capability enrichment. Salesagent uses that hook for
tenant-specific ``media_buy.portfolio.publisher_domains`` so the SDK
continues to own canonical response projection and validation.

1. **``portfolio.publisher_domains``** (AdCP 3.x). v3 retired
   ``list_authorized_properties`` and moved the publisher portfolio
   onto ``get_adcp_capabilities``. Populate it per-tenant from the
   ``PublisherPartner`` table so authenticated and unauthenticated
   buyers both see the agent's inventory partners on discovery.
   Sorted alphabetically per CONSTR-PUBLISHER-DOMAINS-PORTFOLIO-01.
   Omitted when the tenant has zero partners (the schema's
   ``min_length=1`` on ``Portfolio.publisher_domains`` requires it).

2. **``webhook_signing``** (AdCP 3.x). The SDK exposes a native
   capability block for RFC 9421 webhook signing, but the data is
   tenant-specific: only tenants with an active, locally usable
   ``TenantSigningCredential`` can safely advertise it.

Salesagent emits buyer-protocol webhooks through its own service path,
so ``DecisioningCapabilities.webhook_signing_managed_externally`` tells
the SDK to trust this typed capability declaration instead of requiring
an SDK-wired ``WebhookSender``. adcp 8 only accepts that flag together
with ``webhook_signing.supported=True`` and an advertised
``delivery_retry_horizon_seconds``, so both are set per tenant here.
"""

from __future__ import annotations

import logging
from dataclasses import replace
from typing import Any, cast

from adcp.decisioning import DecisioningCapabilities
from adcp.decisioning.capabilities import (
    Execution,
    GeoMetros,
    GeoPostalAreas,
    Identity,
    Portfolio,
    Targeting,
    WebhookSigning,
)
from adcp.server.tenant_router import current_tenant

from src.core.embedded_runtime import publisher_owns_compose_products

logger = logging.getLogger(__name__)

_WEBHOOK_SIGNING_PROFILE = "adcp/webhook-signing/v1"

# AdCP 3.2 requires a seller that advertises ``webhook_signing.supported=True``
# to also advertise the window (86 400–604 800 s) within which it may retry a
# delivery; receivers retain idempotency bindings for that long. Our delivery
# path (``ProtocolWebhookService``) gives up after a few minutes, so the
# spec minimum is honoured conservatively — we never retry beyond it.
WEBHOOK_DELIVERY_RETRY_HORIZON_SECONDS = 86_400


def _webhook_signing_unsupported() -> WebhookSigning:
    return WebhookSigning(supported=False, legacy_hmac_fallback=True)


def _tenant_id_from_context(context: Any = None) -> str | None:
    if context is not None:
        tenant_id = getattr(context, "tenant_id", None)
        if tenant_id:
            return str(tenant_id)

    tenant = current_tenant()
    tenant_id = getattr(tenant, "id", None) if tenant is not None else None
    return str(tenant_id) if tenant_id else None


def _publisher_domains_for_tenant_id(tenant_id: str | None) -> list[str]:
    """Return sorted publisher domains for a tenant id.

    Returns an empty list when no tenant is resolved or the tenant has no
    ``PublisherPartner`` rows. Failures inside the DB read are swallowed with a
    warning — discovery should never 500 on an inventory-table hiccup.
    """
    if not tenant_id:
        return []
    # Import lazily so this module is import-safe at module-load time
    # (the patch is applied via side-effect import from core.main).
    from src.core.database.repositories.uow import TenantConfigUoW

    try:
        with TenantConfigUoW(tenant_id) as uow:
            assert uow.tenant_config is not None
            return uow.tenant_config.list_publisher_domains()
    except Exception:
        logger.warning(
            "publisher_domains lookup failed for tenant %r; emitting empty portfolio",
            tenant_id,
            exc_info=True,
        )
        return []


def _brand_json_url_for_tenant_id(tenant_id: str | None) -> str | None:
    """``identity.brand_json_url`` — hop 1 of a buyer's agent-URL -> JWKS walk.

    Same failure posture as the publisher-domain read: discovery never 500s.
    """
    if not tenant_id:
        return None
    from src.core.database.repositories.uow import TenantConfigUoW
    from src.core.trust_root import brand_json_url

    try:
        with TenantConfigUoW(tenant_id) as uow:
            assert uow.tenant_config is not None
            tenant = uow.tenant_config.get_tenant()
            return brand_json_url(tenant) if tenant is not None else None
    except Exception:
        logger.warning("brand_json_url lookup failed for tenant %r; omitting identity", tenant_id, exc_info=True)
        return None


def _adapter_type_for_tenant_id(tenant_id: str | None) -> str | None:
    """Which ad server the tenant runs on (``google_ad_manager``, ``improvedigital``, ...)."""
    if not tenant_id:
        return None
    from src.core.database.repositories.uow import TenantConfigUoW

    try:
        with TenantConfigUoW(tenant_id) as uow:
            assert uow.tenant_config is not None
            adapter_config = uow.tenant_config.get_adapter_config()
            if adapter_config is not None and adapter_config.adapter_type:
                return str(adapter_config.adapter_type)
            tenant = uow.tenant_config.get_tenant()
            return str(tenant.ad_server) if tenant is not None and tenant.ad_server else None
    except Exception:
        logger.warning("adapter lookup failed for tenant %r; omitting execution targeting", tenant_id, exc_info=True)
        return None


def _product_countries_for_tenant_id(tenant_id: str | None) -> list[list[str] | None]:
    """The country restriction of each of the tenant's products (``None`` = sold everywhere)."""
    if not tenant_id:
        return []
    from src.core.database.repositories.uow import ProductUoW

    try:
        with ProductUoW(tenant_id) as uow:
            assert uow.products is not None
            return [product.countries for product in uow.products.list_all()]
    except Exception:
        logger.warning("product lookup failed for tenant %r; omitting primary_countries", tenant_id, exc_info=True)
        return []


def _execution_targeting(adapter_type: str | None) -> Targeting | None:
    """``media_buy.execution.targeting``: the geo targeting the tenant's ad server applies.

    Taken from the adapter's own ``get_targeting_capabilities()``, the same
    declaration ``create_media_buy`` validates a targeting overlay against.
    """
    from src.adapters import ADAPTER_REGISTRY
    from src.adapters.base import AdServerAdapter

    adapter_class = ADAPTER_REGISTRY.get((adapter_type or "").lower())
    if adapter_class is None:
        return None
    # The declaration is static per adapter; skip __init__ so discovery needs
    # no ad server credentials or connection.
    adapter = cast(AdServerAdapter, object.__new__(cast(type, adapter_class)))
    capabilities = adapter.get_targeting_capabilities()
    metros = {name: True for name in capabilities._METRO_FIELDS if getattr(capabilities, name)}
    postal_areas = {name: True for name in capabilities._POSTAL_FIELDS if getattr(capabilities, name)}
    return Targeting(
        geo_countries=capabilities.geo_countries,
        geo_regions=capabilities.geo_regions,
        geo_metros=GeoMetros(**metros) if metros else None,
        geo_postal_areas=GeoPostalAreas(**postal_areas) if postal_areas else None,
    )


def _primary_countries(product_countries: list[list[str] | None]) -> list[str]:
    """``media_buy.portfolio.primary_countries``: where the tenant's products are sold.

    The field is an exhaustive allowlist (buyers may skip the agent for any
    other country), so it is only known when every product names its countries.
    """
    countries: set[str] = set()
    for restriction in product_countries:
        if not restriction:
            return []
        for country in restriction:
            if not (isinstance(country, str) and len(country) == 2 and country.isascii() and country.isalpha()):
                return []
            countries.add(country.upper())
    return sorted(countries)


def _publisher_domains_for_current_tenant() -> list[str]:
    """Backward-compatible helper for tests and contextvar-only callers."""
    return _publisher_domains_for_tenant_id(_tenant_id_from_context())


def capabilities_for_request(
    base_capabilities: DecisioningCapabilities,
    params: Any = None,
    context: Any = None,
) -> DecisioningCapabilities | None:
    """Return tenant-scoped capabilities for SDK projection.

    ``params`` is accepted to match the SDK hook shape. Salesagent's current
    enrichment depends only on the resolved tenant.
    """
    del params
    tenant_id = _tenant_id_from_context(context)
    domains = _publisher_domains_for_tenant_id(tenant_id)
    webhook_signing = _webhook_signing_for_tenant_id(tenant_id)
    supports_proposals = publisher_owns_compose_products()
    updates: dict[str, Any] = {}

    if base_capabilities.media_buy is not None:
        existing_portfolio = base_capabilities.media_buy.portfolio
        media_buy_updates: dict[str, Any] = {}

        if domains:
            portfolio_fields: dict[str, Any] = (
                existing_portfolio.model_dump(exclude_none=True) if existing_portfolio is not None else {}
            )
            portfolio_fields["publisher_domains"] = domains
            if primary_countries := _primary_countries(_product_countries_for_tenant_id(tenant_id)):
                portfolio_fields["primary_countries"] = primary_countries
            portfolio = Portfolio.model_validate(portfolio_fields)
            media_buy_updates["portfolio"] = portfolio

        if targeting := _execution_targeting(_adapter_type_for_tenant_id(tenant_id)):
            existing_execution = base_capabilities.media_buy.execution
            media_buy_updates["execution"] = (
                existing_execution.model_copy(update={"targeting": targeting})
                if existing_execution is not None
                else Execution(targeting=targeting)
            )

        if base_capabilities.media_buy.supports_proposals != supports_proposals:
            media_buy_updates["supports_proposals"] = supports_proposals

        if media_buy_updates:
            updates["media_buy"] = base_capabilities.media_buy.model_copy(update=media_buy_updates)

    base_webhook_signing = base_capabilities.webhook_signing
    if base_webhook_signing is None or webhook_signing.model_dump(mode="json", exclude_none=True) != (
        base_webhook_signing.model_dump(mode="json", exclude_none=True)
    ):
        updates["webhook_signing"] = webhook_signing

    # adcp 8 rejects ``webhook_signing_managed_externally=True`` unless the
    # projected capability block advertises ``supported=True`` (and vice
    # versa it is the only way to skip the SDK WebhookSender check), so the
    # flag has to follow the tenant-specific advertisement.
    managed_externally = bool(webhook_signing.supported)
    if base_capabilities.webhook_signing_managed_externally != managed_externally:
        updates["webhook_signing_managed_externally"] = managed_externally

    if brand_json_url := _brand_json_url_for_tenant_id(tenant_id):
        base_identity = base_capabilities.identity
        base_fields = base_identity.model_dump(exclude_none=True) if base_identity is not None else {}
        updates["identity"] = Identity.model_validate({**base_fields, "brand_json_url": brand_json_url})

    if not updates:
        return None

    return replace(base_capabilities, **updates)


def _webhook_signing_for_tenant_id(tenant_id: str | None) -> WebhookSigning:
    """Return the tenant-specific AdCP webhook-signing capability block."""
    if not tenant_id:
        return _webhook_signing_unsupported()

    from src.services.webhook_signing import (
        SIGNING_MODE_RFC9421,
        SigningConfigurationError,
        load_active_signing_credential,
    )

    try:
        snapshot = load_active_signing_credential(tenant_id=tenant_id, signing_mode=SIGNING_MODE_RFC9421)
        if snapshot is None:
            return _webhook_signing_unsupported()
    except SigningConfigurationError:
        logger.warning(
            "webhook signing credential for tenant %r is active but not usable; advertising unsupported",
            tenant_id,
            exc_info=True,
        )
        return _webhook_signing_unsupported()
    except Exception:
        logger.warning(
            "webhook signing capability lookup failed for tenant %r; advertising unsupported",
            tenant_id,
            exc_info=True,
        )
        return _webhook_signing_unsupported()

    return WebhookSigning(
        supported=True,
        profile=_WEBHOOK_SIGNING_PROFILE,
        algorithms=[snapshot.alg],
        legacy_hmac_fallback=True,
        delivery_retry_horizon_seconds=WEBHOOK_DELIVERY_RETRY_HORIZON_SECONDS,
    )


def _webhook_signing_for_current_tenant() -> WebhookSigning:
    """Backward-compatible helper for tests and contextvar-only callers."""
    return _webhook_signing_for_tenant_id(_tenant_id_from_context())
