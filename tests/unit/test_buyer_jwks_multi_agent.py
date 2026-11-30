"""A buyer's brand.json may list several buying agents, each with its own JWKS.

The operator configures a brand domain, not an agent id, so the key lookup has
to work across every buying agent the domain declares.
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from adcp.signing.brand_jwks import BrandJsonResolverError

from src.core.signing import buyer_agent_jwks_cache as cache_module
from src.core.signing.buyer_agent_jwks_cache import BuyerAgentJwksCache, _ambiguous_agent_ids

KEYS_BY_AGENT = {"first_buyer": {"kid-a": {"kid": "kid-a"}}, "second_buyer": {"kid-b": {"kid": "kid-b"}}}


class _FakeResolver:
    """Stands in for the library resolver: ambiguous without an agent id."""

    def __init__(self, *, brand_json_url: str, agent_type: str, agent_id: str | None = None, **_: Any) -> None:
        self.agent_id = agent_id
        self.brand_json_url = brand_json_url

    async def __call__(self, kid: str) -> dict[str, Any] | None:
        if self.agent_id is None:
            raise BrandJsonResolverError(
                "agent_ambiguous",
                'brand.json declares 2 agents of type "buying"; pass agent_id to disambiguate '
                "(choices: first_buyer, second_buyer)",
            )
        return KEYS_BY_AGENT[self.agent_id].get(kid)


@pytest.fixture
def cache(monkeypatch) -> BuyerAgentJwksCache:
    monkeypatch.setattr(cache_module, "BrandJsonJwksResolver", _FakeResolver)
    return BuyerAgentJwksCache()


def _resolve(cache: BuyerAgentJwksCache, kid: str, domain: str = "buyer.example"):
    return asyncio.run(cache.resolve_key("t1", "p1", domain, kid))


def test_agent_ids_are_read_from_the_ambiguity_error():
    assert _ambiguous_agent_ids("... (choices: first_buyer, second_buyer)") == ["first_buyer", "second_buyer"]
    assert _ambiguous_agent_ids("no choices here") == []
    assert _ambiguous_agent_ids("(choices: <no-id>, named)") == ["named"]


def test_key_is_found_under_whichever_agent_publishes_it(cache):
    jwk, resolver = _resolve(cache, "kid-b")

    assert jwk == {"kid": "kid-b"}
    assert resolver.agent_id == "second_buyer"


def test_unknown_key_resolves_to_none(cache):
    jwk, _resolver = _resolve(cache, "kid-missing")

    assert jwk is None


def test_agent_resolvers_are_reused_between_requests(cache):
    _jwk, first = _resolve(cache, "kid-a")
    _jwk, second = _resolve(cache, "kid-a")

    assert first is second


def test_changing_the_brand_domain_does_not_reuse_the_old_agent_resolver(cache):
    _jwk, old = _resolve(cache, "kid-a", domain="old.example")
    _jwk, new = _resolve(cache, "kid-a", domain="new.example")

    assert old is not new
    assert "new.example" in new.brand_json_url


def test_other_resolver_errors_are_not_swallowed(cache, monkeypatch):
    class _Broken(_FakeResolver):
        async def __call__(self, kid: str) -> dict[str, Any] | None:
            raise BrandJsonResolverError("fetch_failed", "brand.json unreachable")

    monkeypatch.setattr(cache_module, "BrandJsonJwksResolver", _Broken)

    with pytest.raises(BrandJsonResolverError):
        _resolve(BuyerAgentJwksCache(), "kid-a")
