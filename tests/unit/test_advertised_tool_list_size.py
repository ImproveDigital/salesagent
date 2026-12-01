"""The tool list a buyer reads on connect stays within AdCP's page limit.

AdCP asks for 128 KiB or less per ``tools/list`` page. A server pinned to an
AdCP version advertises the SDK's bundled wire schemas, which run to megabytes,
so the compaction has to apply to what the SDK builds at registration.
"""

from __future__ import annotations

import json

from adcp.server import ADCPHandler
from adcp.server.mcp_tools import get_tools_for_handler

from src.core.slim_schemas import compacting

PAGE_LIMIT_BYTES = 128 * 1024

# The tools the sales agent advertises to a buyer.
ADVERTISED_TOOLS = {
    "create_media_buy",
    "get_adcp_capabilities",
    "get_media_buy_delivery",
    "get_media_buys",
    "get_products",
    "get_signals",
    "list_accounts",
    "list_creative_formats",
    "list_creatives",
    "provide_performance_feedback",
    "sync_accounts",
    "sync_creatives",
    "update_media_buy",
}


def _advertised(get_tools) -> list[dict]:
    tool_defs = get_tools(ADCPHandler, advertise_all=True, adcp_version="3.2")
    advertised = [tool for tool in tool_defs if tool["name"] in ADVERTISED_TOOLS]
    assert {tool["name"] for tool in advertised} == ADVERTISED_TOOLS
    return advertised


def _page_bytes(tool_defs: list[dict]) -> int:
    return len(json.dumps({"tools": tool_defs}).encode())


class TestAdvertisedToolListSize:
    def test_version_pinned_tool_list_is_over_the_limit_without_compaction(self):
        """The reason the compaction exists; if this stops holding it can go."""
        assert _page_bytes(_advertised(get_tools_for_handler)) > PAGE_LIMIT_BYTES

    def test_compacted_version_pinned_tool_list_fits_one_page(self):
        assert _page_bytes(_advertised(compacting(get_tools_for_handler))) <= PAGE_LIMIT_BYTES

    def test_compacted_tools_keep_an_input_schema_and_drop_the_response_schema(self):
        for tool in _advertised(compacting(get_tools_for_handler)):
            assert tool["inputSchema"]["type"] == "object"
            assert "outputSchema" not in tool

    def test_names_only_listing_is_left_alone(self):
        names = compacting(get_tools_for_handler)(ADCPHandler, advertise_all=True, _include_schemas=False)

        assert all(set(tool) == {"name"} for tool in names)
