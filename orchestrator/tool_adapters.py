"""
Tool adapters: discover tools from the MCP server and expose them in the format each LLM expects.

The MCP server is the single source of truth for tool names and descriptions.
Adapters fetch that list and build provider-specific tool representations (e.g. LangChain tools
for Cohere and Groq so bind_tools() works). Tool execution always goes through the MCP client.
"""

from typing import Dict, Any, List, Optional, Type
from pydantic import BaseModel, Field
from langchain_core.tools import BaseTool, StructuredTool

from .mcp_client import MCPClient
from .mcp_tools import (
    GetPlayerGameweekAveragesInput,
    GetPlayerSeasonSummaryInput,
    GetPlayersSeasonSummaryInput,
    GetTeamPerformanceInput,
    GetUpcomingFixturesInput,
    FindPlayersByPositionInput,
    EnrichPlayerShortlistInput,
)

# Map MCP tool names to Pydantic schemas (for LLM argument validation).
# When the server adds new tools, add a schema here or use a generic schema.
KNOWN_SCHEMAS: Dict[str, Type[BaseModel]] = {
    "get_player_season_summary": GetPlayerSeasonSummaryInput,
    "get_players_season_summary": GetPlayersSeasonSummaryInput,
    "get_player_gameweek_averages": GetPlayerGameweekAveragesInput,
    "get_team_performance": GetTeamPerformanceInput,
    "get_upcoming_fixtures": GetUpcomingFixturesInput,
    "get_current_gw_meta": None,  # no args
    "find_players_by_position": FindPlayersByPositionInput,
    "enrich_player_shortlist": EnrichPlayerShortlistInput,
}


def _format_tool_result(result: Dict[str, Any]) -> str:
    """Format MCP tool result as string for the LLM."""
    import json
    if isinstance(result, dict) and result.get("error"):
        return f"Error: {result['error']}"
    if isinstance(result, dict) and "text" in result:
        return result["text"]
    try:
        return json.dumps(result, indent=2)
    except (TypeError, ValueError):
        return str(result)


async def _create_langchain_tools_from_mcp(mcp_client: MCPClient) -> List[BaseTool]:
    """
    Discover tools from the MCP server and build LangChain tools that call the client.
    Single source of truth: server (or static list when not remote).
    """
    tools_meta = await mcp_client.list_tools()
    out: List[BaseTool] = []

    def _make_invoker(tool_name: str):
        async def invoker(**kwargs: Any) -> str:
            # Most tools are keyword-arg driven.
            result = await mcp_client.call_tool(tool_name, **kwargs)
            return _format_tool_result(result)

        async def invoker_noargs() -> str:
            # For no-arg tools, avoid exposing a synthetic "kwargs" parameter to the LLM.
            result = await mcp_client.call_tool(tool_name)
            return _format_tool_result(result)

        return invoker, invoker_noargs

    for t in tools_meta:
        name = t.get("name", "")
        description = t.get("description", "") or name
        schema = KNOWN_SCHEMAS.get(name)
        invoker, invoker_noargs = _make_invoker(name)
        if schema is not None:
            out.append(
                StructuredTool.from_function(
                    invoker,
                    name=name,
                    description=description,
                    args_schema=schema,
                )
            )
        elif name in KNOWN_SCHEMAS:
            # Explicitly known no-arg tool (e.g. get_current_gw_meta)
            out.append(
                StructuredTool.from_function(
                    invoker_noargs,
                    name=name,
                    description=description,
                )
            )
        else:
            # Unknown tool: allow generic kwargs passthrough.
            out.append(
                StructuredTool.from_function(
                    invoker,
                    name=name,
                    description=description,
                )
            )
    return out


async def get_tools_for_cohere(mcp_client: MCPClient) -> List[BaseTool]:
    """
    Return tools in the format Cohere expects (LangChain tools; ChatCohere.bind_tools uses these).
    Tools are discovered from the MCP server.
    """
    return await _create_langchain_tools_from_mcp(mcp_client)


async def get_tools_for_groq(mcp_client: MCPClient) -> List[BaseTool]:
    """
    Return tools in the format Groq expects (LangChain tools; ChatGroq.bind_tools uses these).
    Tools are discovered from the MCP server.
    """
    return await _create_langchain_tools_from_mcp(mcp_client)


def get_adapter_for_provider(provider: str):
    """Return the adapter function for a given provider (cohere, groq, etc.)."""
    adapters = {"cohere": get_tools_for_cohere, "groq": get_tools_for_groq}
    return adapters.get(provider.lower(), get_tools_for_cohere)
