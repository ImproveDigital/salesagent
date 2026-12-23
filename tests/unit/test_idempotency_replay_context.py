"""A replayed response echoes the context of the request that asked for it.

``context`` is excluded from the idempotency payload hash, so a buyer may
retry with the same ``idempotency_key`` and a different ``context``. The
cached response still carries the context of the first attempt; the buyer
must get its own context back, unchanged.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
from adcp.server.idempotency import IdempotencyStore, MemoryBackend
from pydantic import BaseModel

from core.idempotency import translate_idempotency_conflict

_KEY = "idem-0123456789abcdef-retry"


class _Request(BaseModel):
    idempotency_key: str
    creatives: list[str]
    context: dict[str, Any] | None = None


def _platform():
    store = IdempotencyStore(backend=MemoryBackend(), ttl_seconds=86400)

    class Platform:
        @translate_idempotency_conflict
        @store.wrap
        async def sync_creatives(self, req: Any, ctx: Any) -> dict[str, Any]:
            context = req.get("context") if isinstance(req, dict) else req.context
            return {"creatives": ["c1"], "context": context}

        @translate_idempotency_conflict
        @store.wrap
        async def update_media_buy(self, media_buy_id: str, patch: Any, ctx: Any) -> dict[str, Any]:
            return {"media_buy_id": media_buy_id, "context": patch.context}

    return Platform()


_CTX = SimpleNamespace(caller_identity="prin_1", tenant_id="t1", account=None)


def _request(run: str | None) -> dict[str, Any]:
    request: dict[str, Any] = {"idempotency_key": _KEY, "creatives": ["c1"]}
    if run is not None:
        request["context"] = {"live_certification_request_key": run}
    return request


@pytest.mark.asyncio
async def test_retry_with_a_new_context_gets_the_new_context_back():
    platform = _platform()
    await platform.sync_creatives(_request("run-A"), _CTX)

    replay = await platform.sync_creatives(_request("run-B"), _CTX)

    assert replay["replayed"] is True
    assert replay["context"] == {"live_certification_request_key": "run-B"}
    assert replay["creatives"] == ["c1"]


@pytest.mark.asyncio
async def test_retry_without_a_context_does_not_get_the_first_attempts_context():
    platform = _platform()
    await platform.sync_creatives(_request("run-A"), _CTX)

    replay = await platform.sync_creatives(_request(None), _CTX)

    assert replay["replayed"] is True
    assert "context" not in replay


@pytest.mark.asyncio
async def test_first_attempt_is_returned_as_the_handler_produced_it():
    first = await _platform().sync_creatives(_request("run-A"), _CTX)

    assert first == {"creatives": ["c1"], "context": {"live_certification_request_key": "run-A"}}


@pytest.mark.asyncio
async def test_request_passed_as_a_model_is_echoed_too():
    platform = _platform()
    await platform.sync_creatives(_Request(idempotency_key=_KEY, creatives=["c1"], context={"run": "A"}), _CTX)

    replay = await platform.sync_creatives(_Request(idempotency_key=_KEY, creatives=["c1"], context={"run": "B"}), _CTX)

    assert replay["context"] == {"run": "B"}


class _Patch(BaseModel):
    idempotency_key: str
    context: dict[str, Any] | None = None


@pytest.mark.asyncio
async def test_update_media_buy_replay_echoes_the_context_from_its_patch():
    """The framework calls update_media_buy with the request split into keyword arguments."""
    platform = _platform()
    await platform.update_media_buy(
        media_buy_id="mb1", patch=_Patch(idempotency_key=_KEY, context={"run": "A"}), ctx=_CTX
    )

    replay = await platform.update_media_buy(
        media_buy_id="mb1", patch=_Patch(idempotency_key=_KEY, context={"run": "B"}), ctx=_CTX
    )

    assert replay["replayed"] is True
    assert replay["context"] == {"run": "B"}
