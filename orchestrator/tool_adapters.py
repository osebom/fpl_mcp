"""
Tool adapters: discover tools from the MCP server and expose them in the format each LLM expects.

The MCP server is the single source of truth for tool names and descriptions.
Adapters fetch that list and build provider-specific tool representations (e.g. LangChain tools
for Cohere and Groq so bind_tools() works). Tool execution always goes through the MCP client.

Groq free/on-demand tiers have a low TPM ceiling; large tool schemas count toward it.

Default Groq behavior:
- Omits arena CSV tools unless ``GROQ_INCLUDE_ARENA_TOOLS=true`` (adds TPM; may need paid tier).
- Uses a **slim** allowlist (8 read tools), **short** tool descriptions, and **compact** Pydantic
  argument schemas so the bound request fits free-tier TPM.
- ``GROQ_SLIM_TOOLS=false`` still omits arena by default but uses **full** MCP descriptions/schemas
  for the server’s tools (often exceeds 12k TPM on free tier — prefer keeping slim on).
- ``GROQ_FULL_MCP_TOOLS=true``: bind every MCP tool from the server (minus arena unless enabled).
"""

import os
from typing import Dict, Any, List, Optional, Set, Type, Union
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

# --- Compact schemas + copy for Groq TPM (short Field descriptions) ---------------------------

class GqGetPlayerSeasonSummaryInput(BaseModel):
    player_id: int = Field(description="FPL element id")
    include_fields: Optional[List[str]] = Field(default=None, description="Optional extra bootstrap field names")


class GqGetPlayersSeasonSummaryInput(BaseModel):
    player_ids: List[int] = Field(min_length=1, description="FPL element ids")
    include_fields: Optional[List[str]] = Field(default=None, description="Optional extra bootstrap field names")


class GqGetPlayerGameweekAveragesInput(BaseModel):
    player_id: int = Field(description="FPL element id")
    lookback_gameweeks: int = Field(ge=1, le=38, description="How many recent GW rows to average")
    stats: List[str] = Field(
        min_length=1,
        description="GW stat ids, e.g. points, minutes, goals_scored, assists, clean_sheets, bonus",
    )


class GqGetTeamPerformanceInput(BaseModel):
    team_id: int = Field(description="FPL team id 1–20")
    lookback_matches: int = Field(default=5, description="Finished matches to include")


class GqGetUpcomingFixturesInput(BaseModel):
    team_id: Optional[int] = Field(default=None, description="Filter by FPL team id")
    gw_range: Optional[str] = Field(default=None, description="Optional range like 10-15")


class GqFindPlayersByPositionInput(BaseModel):
    position: Union[str, int] = Field(description="GKP/DEF/MID/FWD or element_type 1–4")
    exclude_player_ids: List[int] = Field(description="Usually full 15-player squad to exclude")
    exclude_team_ids: Optional[List[int]] = Field(default=None, description="Optional club ids to skip")
    max_results: int = Field(default=5, ge=1, le=20, description="Max candidates")
    include_fields: Optional[List[str]] = Field(default=None, description="Optional extra bootstrap keys")


class GqTransferPairInput(BaseModel):
    out_player_id: int = Field(description="FPL element id leaving squad")
    in_player_id: int = Field(description="FPL element id joining squad")


class GqSubmitTransfersInput(BaseModel):
    llm_team_id: str = Field(description="Arena team id")
    gw: int = Field(description="Target gameweek number")
    snapshot_id: str = Field(default="none", description="Snapshot id or 'none'")
    transfers: List[GqTransferPairInput] = Field(
        default_factory=list,
        description="Out/in pairs; use empty list for zero transfers",
    )
    use_wildcard: bool = Field(default=False, description="Whether wildcard is used")


class GqGetCurrentSquadInput(BaseModel):
    llm_team_id: str = Field(description="Arena team id")


class GqGetLatestLineupInput(BaseModel):
    llm_team_id: str = Field(description="Arena team id")


class GqSubmitTeamInput(BaseModel):
    llm_team_id: str = Field(description="Arena team id")
    gw: int = Field(description="Same gw as submit_transfers")
    snapshot_id: str = Field(default="none", description="Snapshot id or 'none'")
    starting_xi: List[int] = Field(min_length=11, max_length=11, description="11 starter ids")
    bench: List[int] = Field(min_length=4, max_length=4, description="4 bench ids, sub order")
    captain_id: int = Field(description="Captain id (in XI)")
    vice_id: int = Field(description="Vice-captain id (in XI, different from captain)")
    chip: str = Field(default="none", description="none, bench_boost, or triple_captain")


class GqEnrichPlayerShortlistInput(BaseModel):
    player_ids: List[int] = Field(min_length=1, description="3–12 candidate ids")
    exclude_player_ids: Optional[List[int]] = Field(default=None, description="Squad ids to treat as owned")
    lookback_gameweeks: int = Field(default=5, ge=1, le=38, description="GW history depth")
    fixture_count: int = Field(default=5, ge=0, le=10, description="Upcoming fixtures per player")
    include_gw_stats: Optional[List[str]] = Field(default=None, description="Optional GW stat ids to average")
    sort_by: Optional[str] = Field(default=None, description="Optional: ppg, form, avg_points_last_k, …")
    max_results: int = Field(default=5, ge=1, le=12, description="Rows after sort")


# Map MCP tool names to Pydantic schemas (for LLM argument validation).
KNOWN_SCHEMAS: Dict[str, Optional[Type[BaseModel]]] = {
    "get_player_season_summary": GetPlayerSeasonSummaryInput,
    "get_players_season_summary": GetPlayersSeasonSummaryInput,
    "get_player_gameweek_averages": GetPlayerGameweekAveragesInput,
    "get_team_performance": GetTeamPerformanceInput,
    "get_upcoming_fixtures": GetUpcomingFixturesInput,
    "get_current_gw_meta": None,
    "find_players_by_position": FindPlayersByPositionInput,
    "enrich_player_shortlist": EnrichPlayerShortlistInput,
    "get_current_squad": GqGetCurrentSquadInput,
    "get_latest_lineup": GqGetLatestLineupInput,
    "get_llm_team_state": GqGetCurrentSquadInput,
    "submit_transfers": GqSubmitTransfersInput,
    "submit_team": GqSubmitTeamInput,
}


GROQ_SLIM_SCHEMA_MAP: Dict[str, Optional[Type[BaseModel]]] = {
    "get_player_season_summary": GqGetPlayerSeasonSummaryInput,
    "get_players_season_summary": GqGetPlayersSeasonSummaryInput,
    "get_player_gameweek_averages": GqGetPlayerGameweekAveragesInput,
    "get_team_performance": GqGetTeamPerformanceInput,
    "get_upcoming_fixtures": GqGetUpcomingFixturesInput,
    "find_players_by_position": GqFindPlayersByPositionInput,
    "enrich_player_shortlist": GqEnrichPlayerShortlistInput,
    "get_current_squad": GqGetCurrentSquadInput,
    "get_latest_lineup": GqGetLatestLineupInput,
    "submit_transfers": GqSubmitTransfersInput,
    "submit_team": GqSubmitTeamInput,
}


# Omit single-player summary, enrich shortlist, and team form to stay under Groq ~12k TPM.
GROQ_SLIM_TOOL_ALLOWLIST: Set[str] = {
    "get_players_season_summary",
    "get_player_gameweek_averages",
    "get_upcoming_fixtures",
    "get_current_gw_meta",
    "find_players_by_position",
    "get_current_squad",
    "get_latest_lineup",
    "submit_transfers",
    "submit_team",
}


GROQ_SLIM_DESCRIPTIONS: Dict[str, str] = {
    "get_players_season_summary": "Batch player profiles (use for whole squad).",
    "get_player_gameweek_averages": "Recent GW averages for one player.",
    "get_upcoming_fixtures": "Upcoming fixtures + FDR.",
    "get_current_gw_meta": "Current GW + deadline.",
    "find_players_by_position": "Candidates by position; exclude full squad.",
    "get_current_squad": "Squad, bank, FT, chips, recommended GW.",
    "get_latest_lineup": "Saved XI, bench, captain, vice.",
    "submit_transfers": "REQUIRED: save transfers ([] if none).",
    "submit_team": "REQUIRED: save XI (11), bench (4), C/VC.",
}


def _groq_compact_tool_results() -> bool:
    v = (os.getenv("GROQ_COMPACT_TOOL_RESULTS") or "true").strip().lower()
    return v not in ("0", "false", "no", "off")


def _format_tool_result(result: Dict[str, Any], *, compact: bool = False) -> str:
    """Format MCP tool result as string for the LLM."""
    import json
    if isinstance(result, dict) and result.get("error"):
        return f"Error: {result['error']}"
    if isinstance(result, dict) and "text" in result:
        return result["text"]
    try:
        if compact:
            return json.dumps(result, separators=(",", ":"))
        return json.dumps(result, indent=2)
    except (TypeError, ValueError):
        return str(result)


async def _create_langchain_tools_from_mcp(
    mcp_client: MCPClient,
    *,
    allowed_names: Optional[Set[str]] = None,
    schema_map: Optional[Dict[str, Optional[Type[BaseModel]]]] = None,
    description_overrides: Optional[Dict[str, str]] = None,
    description_max_chars: Optional[int] = None,
    compact_tool_results: bool = False,
) -> List[BaseTool]:
    """
    Discover tools from the MCP server and build LangChain tools that call the client.

    When ``allowed_names`` is set, only those tools are returned (must exist on the server).
    ``schema_map`` maps tool name → Pydantic args model (or None for no-arg tools); unset entries
    fall back to ``KNOWN_SCHEMAS``.
    """
    tools_meta = await mcp_client.list_tools()
    out: List[BaseTool] = []

    def _make_invoker(tool_name: str):
        async def invoker(**kwargs: Any) -> str:
            # Most tools are keyword-arg driven.
            result = await mcp_client.call_tool(tool_name, **kwargs)
            return _format_tool_result(result, compact=compact_tool_results)

        async def invoker_noargs() -> str:
            # For no-arg tools, avoid exposing a synthetic "kwargs" parameter to the LLM.
            result = await mcp_client.call_tool(tool_name)
            return _format_tool_result(result, compact=compact_tool_results)

        return invoker, invoker_noargs

    for t in tools_meta:
        name = t.get("name", "")
        if allowed_names is not None and name not in allowed_names:
            continue
        raw_desc = (t.get("description") or "") or name
        if description_overrides and name in description_overrides:
            description = description_overrides[name]
        else:
            description = raw_desc
        if description_max_chars is not None and len(description) > description_max_chars:
            description = description[: description_max_chars - 1].rstrip() + "…"

        schema: Optional[Type[BaseModel]]
        if schema_map is not None and name in schema_map:
            schema = schema_map[name]
        else:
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


# Admin/setup tools omitted from Groq full pack to save TPM; submit_* stay available.
_GROQ_ARENA_ADMIN_TOOL_NAMES = frozenset(
    {
        "get_llm_team_state",
        "set_llm_team_state",
        "preview_transfers",
    }
)
# get_current_squad / get_latest_lineup are in the slim pack; get_llm_team_state is admin-only duplicate name


def _groq_include_arena_tools() -> bool:
    return os.getenv("GROQ_INCLUDE_ARENA_TOOLS", "").strip().lower() in ("1", "true", "yes", "on")


def _groq_slim_tools() -> bool:
    """Short tool text + compact JSON schemas for Groq TPM limits."""
    v = (os.getenv("GROQ_SLIM_TOOLS") or "true").strip().lower()
    return v not in ("0", "false", "no", "off")


def _groq_full_mcp_tools() -> bool:
    """All MCP tools (fat descriptions/schemas); use with higher TPM / paid tier."""
    return os.getenv("GROQ_FULL_MCP_TOOLS", "").strip().lower() in ("1", "true", "yes", "on")


async def get_tools_for_groq(mcp_client: MCPClient) -> List[BaseTool]:
    """
    Return LangChain tools for Groq (``bind_tools``).

    Default: **slim** pack (read + submit_transfers + submit_team) with minimal schemas for TPM.
    Set ``GROQ_FULL_MCP_TOOLS=true`` for every MCP tool the server lists (minus arena unless enabled).
    Set ``GROQ_INCLUDE_ARENA_TOOLS=true`` to include arena tools (disables slim pack — high TPM).
    """
    allow_arena = _groq_include_arena_tools()
    full = _groq_full_mcp_tools()

    if allow_arena or full:
        tools = await _create_langchain_tools_from_mcp(mcp_client)
        if not allow_arena:
            tools = [t for t in tools if getattr(t, "name", "") not in _GROQ_ARENA_ADMIN_TOOL_NAMES]
        return tools

    if _groq_slim_tools():
        slim_schema = {
            k: v
            for k, v in GROQ_SLIM_SCHEMA_MAP.items()
            if k in GROQ_SLIM_TOOL_ALLOWLIST
        }
        return await _create_langchain_tools_from_mcp(
            mcp_client,
            allowed_names=set(GROQ_SLIM_TOOL_ALLOWLIST),
            schema_map=slim_schema,
            description_overrides=GROQ_SLIM_DESCRIPTIONS,
            description_max_chars=72,
            compact_tool_results=_groq_compact_tool_results(),
        )

    tools = await _create_langchain_tools_from_mcp(mcp_client)
    return [t for t in tools if getattr(t, "name", "") not in _GROQ_ARENA_ADMIN_TOOL_NAMES]


def get_adapter_for_provider(provider: str):
    """Return the adapter function for a given provider (cohere, groq, etc.)."""
    adapters = {"cohere": get_tools_for_cohere, "groq": get_tools_for_groq}
    return adapters.get(provider.lower(), get_tools_for_cohere)
