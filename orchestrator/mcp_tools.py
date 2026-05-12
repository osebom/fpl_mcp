"""Convert MCP tools to LangChain tools for LLM integration."""

from typing import Dict, Any, List, Optional, Union
from langchain_core.tools import BaseTool, StructuredTool
from pydantic import BaseModel, Field
from fpl_mcp_server.gameweek_stat_catalog import gameweek_stats_reference_doc

from .mcp_client import MCPClient


class GetPlayerSeasonSummaryInput(BaseModel):
    """Input schema for get_player_season_summary."""
    player_id: int = Field(description="FPL player element ID")
    include_fields: Optional[List[str]] = Field(
        default=None,
        description=(
            "Extra bootstrap fields beyond the default profile (name, team, position, ppg, status). "
            "Examples: form, form_rank, goals_scored, saves_per_90, expected_goal_involvements_per_90."
        ),
    )


class GetPlayersSeasonSummaryInput(BaseModel):
    """Input schema for get_players_season_summary (batch)."""
    player_ids: List[int] = Field(min_length=1, description="List of FPL player element IDs (batch request)")
    include_fields: Optional[List[str]] = Field(
        default=None,
        description="Optional extra bootstrap fields to include per player (same as get_player_season_summary).",
    )


class GetPlayerGameweekAveragesInput(BaseModel):
    """Input schema for get_player_gameweek_averages."""
    player_id: int = Field(description="FPL player element ID")
    lookback_gameweeks: int = Field(
        ge=1,
        le=38,
        description="Number of most recent gameweek rows to average over (e.g. 2, 3, 5).",
    )
    stats: List[str] = Field(
        min_length=1,
        description="Stat ids to average; must match the catalog in the tool description exactly.",
    )


class GetTeamPerformanceInput(BaseModel):
    """Input schema for get_team_performance tool."""
    team_id: int = Field(description="FPL team ID (1-20)")
    lookback_matches: int = Field(default=5, description="Number of recent matches to include")


class GetUpcomingFixturesInput(BaseModel):
    """Input schema for get_upcoming_fixtures tool."""
    team_id: Optional[int] = Field(default=None, description="Optional FPL team ID to filter by")
    gw_range: Optional[str] = Field(default=None, description="Optional gameweek range in format 'start-end' (e.g., '10-15')")


class FindPlayersByPositionInput(BaseModel):
    """Input schema for find_players_by_position tool."""
    position: Union[str, int] = Field(description="Position 'GKP'/'DEF'/'MID'/'FWD' or element_type_id 1..4")
    exclude_player_ids: List[int] = Field(description="Player IDs to exclude (usually your current 15-player squad)")
    exclude_team_ids: Optional[List[int]] = Field(default=None, description="Optional list of real-life team IDs to exclude")
    max_results: int = Field(default=5, ge=1, le=20, description="Max candidates to return (default 5)")
    include_fields: Optional[List[str]] = Field(
        default=None,
        description="Optional extra bootstrap fields to include per player (e.g. now_cost, total_points, form, ict_index).",
    )


class EnrichPlayerShortlistInput(BaseModel):
    """Input schema for enrich_player_shortlist tool."""
    player_ids: List[int] = Field(min_length=1, description="Shortlist of candidate player IDs to compare (recommended 3–8; hard limit enforced by server)")
    exclude_player_ids: Optional[List[int]] = Field(default=None, description="Optional player IDs to exclude (typically your current 15-player squad). If any overlap, the tool errors to prevent re-buying an owned player.")
    lookback_gameweeks: int = Field(default=5, ge=1, le=38, description="Lookback window for recent averages from element-summary history")
    fixture_count: int = Field(default=5, ge=0, le=10, description="How many upcoming fixtures to include per player")
    include_gw_stats: Optional[List[str]] = Field(default=None, description="Optional stat ids to average over lookback window (see gameweek stats catalog)")
    sort_by: Optional[str] = Field(
        default=None,
        description="Optional sort metric: ppg, total_points, form, ict_index, avg_minutes_last_k, avg_points_last_k, avg_fixture_difficulty_next_n (lower is better).",
    )
    max_results: int = Field(default=5, ge=1, le=12, description="Max enriched players to return after sorting (default 5)")


_GW_AVG_DESCRIPTION = (
    "Mean per-gameweek stats from FPL element-summary history over the last K gameweeks. "
    "Pick only stats relevant to the player's position.\n\n"
    + gameweek_stats_reference_doc()
)


def create_mcp_tools(mcp_client: MCPClient) -> List[BaseTool]:
    """
    Create LangChain tools from MCP client methods.

    Args:
        mcp_client: MCPClient instance

    Returns:
        List of LangChain BaseTool instances
    """

    async def get_player_season_summary_tool(
        player_id: int,
        include_fields: Optional[List[str]] = None,
    ) -> str:
        """Season profile: name, team, position, ppg, status, optional extras."""
        try:
            result = await mcp_client.get_player_season_summary(
                player_id,
                include_fields=include_fields,
            )
            if isinstance(result, dict) and "error" in result:
                return f"Error: {result['error']}"
            import json
            return json.dumps(result, indent=2)
        except Exception as e:
            return f"Error retrieving player season summary: {str(e)}"

    async def get_players_season_summary_tool(
        player_ids: List[int],
        include_fields: Optional[List[str]] = None,
    ) -> str:
        """Batch season profiles for multiple player IDs."""
        result = await mcp_client.get_players_season_summary(
            player_ids=player_ids,
            include_fields=include_fields,
        )
        import json
        return json.dumps(result, indent=2)

    async def get_player_gameweek_averages_tool(
        player_id: int,
        lookback_gameweeks: int,
        stats: List[str],
    ) -> str:
        """Rolling averages over recent gameweeks for selected stat ids."""
        try:
            result = await mcp_client.get_player_gameweek_averages(
                player_id,
                lookback_gameweeks=lookback_gameweeks,
                stats=stats,
            )
            if isinstance(result, dict) and "error" in result:
                return f"Error: {result['error']}"
            import json
            return json.dumps(result, indent=2)
        except Exception as e:
            return f"Error retrieving gameweek averages: {str(e)}"

    async def get_team_performance_tool(team_id: int, lookback_matches: int = 5) -> str:
        """Get team performance including recent fixtures and results."""
        result = await mcp_client.get_team_performance(team_id, lookback_matches)
        import json
        return json.dumps(result, indent=2)

    async def get_upcoming_fixtures_tool(team_id: Optional[int] = None, gw_range: Optional[str] = None) -> str:
        """Get upcoming fixtures for a team or gameweek range."""
        result = await mcp_client.get_upcoming_fixtures(team_id, gw_range)
        import json
        return json.dumps(result, indent=2)

    async def get_current_gw_meta_tool() -> str:
        """Get current gameweek metadata including deadlines and status."""
        result = await mcp_client.get_current_gw_meta()
        import json
        return json.dumps(result, indent=2)

    async def find_players_by_position_tool(
        position: Union[str, int],
        exclude_player_ids: List[int],
        exclude_team_ids: Optional[List[int]] = None,
        max_results: int = 5,
        include_fields: Optional[List[str]] = None,
    ) -> str:
        """Find available replacement candidates by position, excluding current squad."""
        result = await mcp_client.find_players_by_position(
            position=position,
            exclude_player_ids=exclude_player_ids,
            exclude_team_ids=exclude_team_ids,
            max_results=max_results,
            include_fields=include_fields,
        )
        import json
        return json.dumps(result, indent=2)

    async def enrich_player_shortlist_tool(
        player_ids: List[int],
        exclude_player_ids: Optional[List[int]] = None,
        lookback_gameweeks: int = 5,
        fixture_count: int = 5,
        include_gw_stats: Optional[List[str]] = None,
        sort_by: Optional[str] = None,
        max_results: int = 5,
    ) -> str:
        """Enrich a small finalist set with recent minutes/points and upcoming fixtures."""
        result = await mcp_client.enrich_player_shortlist(
            player_ids=player_ids,
            exclude_player_ids=exclude_player_ids,
            lookback_gameweeks=lookback_gameweeks,
            fixture_count=fixture_count,
            include_gw_stats=include_gw_stats,
            sort_by=sort_by,
            max_results=max_results,
        )
        import json
        return json.dumps(result, indent=2)

    tools = [
        StructuredTool.from_function(
            func=get_player_season_summary_tool,
            name="get_player_season_summary",
            description=(
                "FPL bootstrap season summary: id, name, web_name, team_id, position (GKP/DEF/MID/FWD), "
                "ppg, status (a/i/d/s/u). Call first. Optional include_fields adds form, ranks, "
                "season totals, per-90 season metrics from bootstrap."
            ),
            args_schema=GetPlayerSeasonSummaryInput,
        ),
        StructuredTool.from_function(
            func=get_players_season_summary_tool,
            name="get_players_season_summary",
            description=(
                "Batch season summaries for multiple player_ids (more efficient than repeated calls). "
                "Use this for comparing many players at once, like a whole squad."
            ),
            args_schema=GetPlayersSeasonSummaryInput,
        ),
        StructuredTool.from_function(
            func=get_player_gameweek_averages_tool,
            name="get_player_gameweek_averages",
            description=_GW_AVG_DESCRIPTION,
            args_schema=GetPlayerGameweekAveragesInput,
        ),
        StructuredTool.from_function(
            func=get_team_performance_tool,
            name="get_team_performance",
            description="Get team performance including recent fixtures and results. Returns team name, recent fixtures, goals for/against, and form string.",
            args_schema=GetTeamPerformanceInput,
        ),
        StructuredTool.from_function(
            func=get_upcoming_fixtures_tool,
            name="get_upcoming_fixtures",
            description="Get upcoming fixtures for a team or gameweek range. Returns list of fixtures with teams, difficulty, and kickoff times.",
            args_schema=GetUpcomingFixturesInput,
        ),
        StructuredTool.from_function(
            func=get_current_gw_meta_tool,
            name="get_current_gw_meta",
            description="Get current gameweek metadata including deadlines and status. Returns current_gw, next_gw, deadline_time, is_finished, and is_started.",
        ),
        StructuredTool.from_function(
            func=find_players_by_position_tool,
            name="find_players_by_position",
            description=(
                "Generate a small set of AVAILABLE (status == 'a') transfer-in candidates by position, "
                "excluding your current squad via exclude_player_ids. Default max_results=5."
            ),
            args_schema=FindPlayersByPositionInput,
        ),
        StructuredTool.from_function(
            func=enrich_player_shortlist_tool,
            name="enrich_player_shortlist",
            description=(
                "Enrich a small shortlist of candidate player_ids with recent averages over last K gameweeks "
                "(minutes + points + optional stats) and the next N fixtures (opponent ids + difficulty). "
                "Rejects huge lists (provide a small finalist set)."
            ),
            args_schema=EnrichPlayerShortlistInput,
        ),
    ]

    return tools
