"""Client for calling FastMCP tools. Uses the MCP server over HTTP when configured."""

import logging
from typing import Dict, Any, Optional, List, Union

logger = logging.getLogger(__name__)
from fpl_mcp_server.config import Config
from fpl_mcp_server.fpl_client import FPLClient
from fpl_mcp_server.player_stats_helper import (
    build_player_gameweek_averages,
    build_player_season_summary,
)

try:
    from fastmcp import Client as FastMCPClient
    _FASTMCP_AVAILABLE = True
except ImportError:
    _FASTMCP_AVAILABLE = False
    FastMCPClient = None


def _normalize_remote_result(result: Any) -> Dict[str, Any]:
    """Turn FastMCP CallToolResult into a dict for the rest of the pipeline."""
    if getattr(result, "is_error", False):
        return {"error": getattr(result, "message", str(result)) or "MCP tool error"}
    if hasattr(result, "data") and result.data is not None:
        if isinstance(result.data, dict):
            return result.data
        return {"result": result.data}
    if hasattr(result, "content") and result.content:
        content = result.content
        if isinstance(content, list) and len(content) and hasattr(content[0], "text"):
            return {"text": content[0].text}
        if isinstance(content, list) and len(content) and isinstance(content[0], dict):
            return content[0]
        return {"content": content}
    return {"error": "No data from MCP server"}

# Player tools split replaced get_player_stats; stale servers may still expose the old name.
_PLAYER_TOOL_NAMES = frozenset({"get_player_season_summary", "get_player_gameweek_averages"})


def _player_tool_use_inprocess_fallback(error_message: str) -> bool:
    e = (error_message or "").lower()
    needles = (
        "unknown tool",
        "not found",
        "404",
        "no such tool",
        "invalid tool",
        "unrecognized",
        "failed to call tool",
    )
    return any(n in e for n in needles)


def _merge_player_tool_metadata(remote_tools: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Drop legacy get_player_stats; ensure new player tools exist (for LLM bind_tools)."""
    raw_names = {t.get("name") for t in remote_tools}
    if "get_player_stats" in raw_names:
        logger.warning(
            "MCP server still registers get_player_stats; restart python -m fpl_mcp_server.main "
            "so clients discover get_player_season_summary and get_player_gameweek_averages."
        )
    out = [t for t in remote_tools if t.get("name") != "get_player_stats"]
    have = {t.get("name") for t in out}
    static = MCPClient._static_tool_list()
    for st in static:
        n = st.get("name")
        if n in _PLAYER_TOOL_NAMES and n not in have:
            out.append(dict(st))
            logger.info("Merged missing tool definition from client: %s", n)
    return out


class MCPClient:
    """Client for interacting with FastMCP server. Calls the server over HTTP when use_remote_server=True."""

    def __init__(
        self,
        server_url: Optional[str] = None,
        use_remote_server: bool = True,
    ):
        self._server_url = (server_url or getattr(Config, "MCP_SERVER_URL", None) or "http://127.0.0.1:8000/mcp").rstrip("/")
        self._use_remote_server = use_remote_server and _FASTMCP_AVAILABLE
        self.fpl_client = FPLClient()

    async def _call_remote_tool(self, tool_name: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
        """Call a tool on the MCP server over HTTP."""
        if not _FASTMCP_AVAILABLE:
            return {"error": "fastmcp not installed; cannot call remote MCP server"}
        try:
            async with FastMCPClient(self._server_url) as client:
                result = await client.call_tool(tool_name, arguments)
                return _normalize_remote_result(result)
        except Exception as e:
            return {"error": f"MCP server call failed: {e!s}"}

    async def list_tools(self) -> List[Dict[str, Any]]:
        """
        List tools from the MCP server (when remote) or return static tool definitions (when in-process).
        Returns list of dicts with keys: name, description, input_schema (optional).
        """
        if self._use_remote_server and _FASTMCP_AVAILABLE:
            try:
                async with FastMCPClient(self._server_url) as client:
                    raw = await client.list_tools()
                    out = []
                    for t in raw:
                        d = {"name": getattr(t, "name", str(t)), "description": getattr(t, "description", "") or ""}
                        if hasattr(t, "input_schema") and t.input_schema:
                            d["input_schema"] = t.input_schema
                        elif hasattr(t, "inputSchema") and t.inputSchema:
                            d["input_schema"] = t.inputSchema
                        out.append(d)
                    return _merge_player_tool_metadata(out)
            except Exception as e:
                return _merge_player_tool_metadata(self._static_tool_list())
        return _merge_player_tool_metadata(self._static_tool_list())

    @staticmethod
    def _static_tool_list() -> List[Dict[str, Any]]:
        """Static tool definitions when server is not used (in-process)."""
        return [
            {
                "name": "get_player_season_summary",
                "description": (
                    "FPL bootstrap season profile: name, team_id, position, ppg, status (injury), "
                    "optional extra season fields via include_fields."
                ),
            },
            {
                "name": "get_players_season_summary",
                "description": (
                    "Batch season summaries for multiple player_ids (more efficient than repeated "
                    "get_player_season_summary calls)."
                ),
            },
            {
                "name": "get_player_gameweek_averages",
                "description": (
                    "Mean stats over the last K gameweeks from element-summary history; pass stats[] "
                    "from the catalog (e.g. omit saves_per_90 for forwards)."
                ),
            },
            {"name": "get_team_performance", "description": "Get team performance including recent fixtures and results. Returns team name, recent fixtures, goals for/against, and form string."},
            {"name": "get_upcoming_fixtures", "description": "Get upcoming fixtures for a team or gameweek range. Returns list of fixtures with teams, difficulty, and kickoff times."},
            {"name": "get_current_gw_meta", "description": "Get current gameweek metadata including deadlines and status. Returns current_gw, next_gw, deadline_time, is_finished, and is_started."},
            {
                "name": "find_players_by_position",
                "description": (
                    "Find *available* players by position (GKP/DEF/MID/FWD) excluding a list of player_ids "
                    "(typically your current squad). Returns a small finalist set (default max_results=5)."
                ),
            },
            {
                "name": "enrich_player_shortlist",
                "description": (
                    "Enrich a small shortlist of player_ids with recent minutes/points over last K gameweeks "
                    "and next N fixtures (with opponent ids + difficulty). Rejects huge lists (<=12)."
                ),
            },
            {
                "name": "get_current_squad",
                "description": (
                    "Current 15-man squad, bank (£m), free transfers, chips from arena storage, "
                    "plus FPL current/next gameweek from the official API."
                ),
            },
            {
                "name": "get_latest_lineup",
                "description": (
                    "Most recent saved starting XI, bench order, captain and vice for an arena team."
                ),
            },
            {
                "name": "get_llm_team_state",
                "description": "Alias for get_current_squad.",
            },
            {
                "name": "set_llm_team_state",
                "description": (
                    "Save 15-player squad + bank (£m) for an llm_team_id and gw; validates 2/5/5/3 and max 3 per club."
                ),
            },
            {
                "name": "preview_transfers",
                "description": (
                    "Validate transfers without saving (budget, club limits, squad shape, hit cost)."
                ),
            },
            {
                "name": "submit_transfers",
                "description": (
                    "Validate and persist transfers to arena storage (CSV by default), updating squad and bank."
                ),
            },
            {
                "name": "submit_team",
                "description": (
                    "Save starting XI (11), bench (4), captain, vice for a gameweek; FPL formation rules enforced."
                ),
            },
        ]

    async def call_tool(self, tool_name: str, **kwargs) -> Dict[str, Any]:
        """
        Call an MCP tool by name.
        
        Args:
            tool_name: Name of the tool to call
            **kwargs: Arguments to pass to the tool
        
        Returns:
            Tool response as dictionary
        """
        # Some tool-bindings incorrectly wrap all args under a single "kwargs" key.
        # Normalize here so downstream call sites and remote calls work.
        if "kwargs" in kwargs and isinstance(kwargs.get("kwargs"), dict) and len(kwargs) == 1:
            kwargs = kwargs["kwargs"]

        if tool_name == "get_player_stats":
            # Legacy name some models still emit; map to season summary only.
            pid = kwargs.get("player_id")
            if pid is None:
                return {"error": "get_player_stats (legacy alias) requires player_id"}
            return await self.get_player_season_summary(
                player_id=pid,
                include_fields=kwargs.get("include_fields"),
            )
        elif tool_name == "get_player_season_summary":
            return await self.get_player_season_summary(**kwargs)
        elif tool_name == "get_players_season_summary":
            return await self.get_players_season_summary(**kwargs)
        elif tool_name == "get_player_gameweek_averages":
            return await self.get_player_gameweek_averages(**kwargs)
        elif tool_name == "get_team_performance":
            return await self.get_team_performance(**kwargs)
        elif tool_name == "get_upcoming_fixtures":
            return await self.get_upcoming_fixtures(**kwargs)
        elif tool_name == "get_current_gw_meta":
            return await self.get_current_gw_meta(**kwargs)
        elif tool_name == "find_players_by_position":
            return await self.find_players_by_position(**kwargs)
        elif tool_name == "enrich_player_shortlist":
            return await self.enrich_player_shortlist(**kwargs)
        elif tool_name == "get_current_squad":
            if self._use_remote_server:
                return await self._call_remote_tool(
                    "get_current_squad",
                    {"llm_team_id": kwargs.get("llm_team_id")},
                )
            return await self._get_current_squad_impl(kwargs.get("llm_team_id") or "")
        elif tool_name == "get_latest_lineup":
            if self._use_remote_server:
                return await self._call_remote_tool(
                    "get_latest_lineup",
                    {"llm_team_id": kwargs.get("llm_team_id")},
                )
            return await self._get_latest_lineup_impl(kwargs.get("llm_team_id") or "")
        elif tool_name == "get_llm_team_state":
            if self._use_remote_server:
                return await self._call_remote_tool(
                    "get_llm_team_state",
                    {"llm_team_id": kwargs.get("llm_team_id")},
                )
            return await self._get_current_squad_impl(kwargs.get("llm_team_id") or "")
        elif tool_name == "set_llm_team_state":
            if self._use_remote_server:
                return await self._call_remote_tool("set_llm_team_state", dict(kwargs))
            return await self._set_llm_team_state_impl(kwargs)
        elif tool_name == "preview_transfers":
            if self._use_remote_server:
                return await self._call_remote_tool("preview_transfers", dict(kwargs))
            return await self._preview_transfers_impl(kwargs)
        elif tool_name == "submit_transfers":
            if self._use_remote_server:
                return await self._call_remote_tool("submit_transfers", dict(kwargs))
            return await self._submit_transfers_impl(kwargs)
        elif tool_name == "submit_team":
            if self._use_remote_server:
                return await self._call_remote_tool("submit_team", dict(kwargs))
            return await self._submit_team_impl(kwargs)
        else:
            # Forward-compat: if server advertises a tool we don't have a local wrapper for,
            # call it remotely by name.
            if self._use_remote_server:
                return await self._call_remote_tool(tool_name, kwargs)
            return {"error": f"Unknown tool: {tool_name}"}
    
    async def get_player_season_summary(
        self,
        player_id: int,
        include_fields: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        """Season profile from bootstrap-static (MCP or in-process)."""
        if self._use_remote_server:
            payload: Dict[str, Any] = {"player_id": player_id}
            if include_fields is not None:
                payload["include_fields"] = include_fields
            remote = await self._call_remote_tool("get_player_season_summary", payload)
            err = remote.get("error") if isinstance(remote, dict) else None
            if err and _player_tool_use_inprocess_fallback(str(err)):
                return await build_player_season_summary(
                    self.fpl_client,
                    player_id,
                    include_fields=include_fields,
                )
            return remote
        return await build_player_season_summary(
            self.fpl_client,
            player_id,
            include_fields=include_fields,
        )

    async def get_players_season_summary(
        self,
        player_ids: List[int],
        include_fields: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        """Batch season summaries for multiple players via MCP server."""
        if self._use_remote_server:
            payload: Dict[str, Any] = {"player_ids": player_ids}
            if include_fields is not None:
                payload["include_fields"] = include_fields
            return await self._call_remote_tool("get_players_season_summary", payload)
        # In-process fallback (calls helper repeatedly)
        out = []
        for pid in player_ids:
            out.append(
                await build_player_season_summary(
                    self.fpl_client,
                    pid,
                    include_fields=include_fields,
                )
            )
        return {"count": len(out), "players": out}

    async def get_player_gameweek_averages(
        self,
        player_id: int,
        lookback_gameweeks: int,
        stats: List[str],
    ) -> Dict[str, Any]:
        """Rolling gameweek averages from element-summary history."""
        if self._use_remote_server:
            remote = await self._call_remote_tool(
                "get_player_gameweek_averages",
                {
                    "player_id": player_id,
                    "lookback_gameweeks": lookback_gameweeks,
                    "stats": stats,
                },
            )
            err = remote.get("error") if isinstance(remote, dict) else None
            if err and _player_tool_use_inprocess_fallback(str(err)):
                return await build_player_gameweek_averages(
                    self.fpl_client,
                    player_id,
                    lookback_gameweeks=lookback_gameweeks,
                    stats=stats,
                )
            return remote
        return await build_player_gameweek_averages(
            self.fpl_client,
            player_id,
            lookback_gameweeks=lookback_gameweeks,
            stats=stats,
        )
    
    async def get_team_performance(
        self,
        team_id: int,
        lookback_matches: int = 5
    ) -> Dict[str, Any]:
        """Call get_team_performance tool via MCP server or in-process fallback."""
        if self._use_remote_server:
            return await self._call_remote_tool(
                "get_team_performance",
                {"team_id": team_id, "lookback_matches": lookback_matches},
            )
        return await self._get_team_performance_impl(team_id, lookback_matches)
    
    async def _get_team_performance_impl(self, team_id: int, lookback_matches: int = 5) -> Dict[str, Any]:
        """Direct implementation of get_team_performance."""
        bootstrap = await self.fpl_client.get_bootstrap_static()
        team = self.fpl_client.get_team_by_id(team_id, bootstrap)
        
        if not team:
            return {"error": f"Team with ID {team_id} not found"}
        
        fixtures = await self.fpl_client.get_fixtures()
        team_fixtures = self.fpl_client.get_fixtures_for_team(team_id, fixtures)
        
        finished_fixtures = [
            f for f in team_fixtures
            if f.get("finished", False)
        ]
        finished_fixtures.sort(key=lambda x: x.get("event", 0), reverse=True)
        recent_fixtures = finished_fixtures[:lookback_matches]
        
        goals_for = 0
        goals_against = 0
        recent_results = []
        
        for fixture in recent_fixtures:
            is_home = fixture.get("team_h") == team_id
            home_score = fixture.get("team_h_score", 0)
            away_score = fixture.get("team_a_score", 0)
            
            if is_home:
                goals_for += home_score
                goals_against += away_score
                opponent_id = fixture.get("team_a")
            else:
                goals_for += away_score
                goals_against += home_score
                opponent_id = fixture.get("team_h")
            
            opponent = self.fpl_client.get_team_by_id(opponent_id, bootstrap)
            opponent_name = opponent.get("name", "Unknown") if opponent else "Unknown"
            
            result = "W" if (is_home and home_score > away_score) or (not is_home and away_score > home_score) else \
                     "L" if (is_home and home_score < away_score) or (not is_home and away_score < home_score) else "D"
            
            recent_results.append({
                "gameweek": fixture.get("event"),
                "opponent": opponent_name,
                "opponent_id": opponent_id,
                "is_home": is_home,
                "score": f"{home_score}-{away_score}" if is_home else f"{away_score}-{home_score}",
                "result": result
            })
        
        form_string = "".join([r["result"] for r in recent_results[:5]])
        
        return {
            "team_id": team_id,
            "team_name": team.get("name", "Unknown"),
            "recent_fixtures": recent_results,
            "goals_for": goals_for,
            "goals_against": goals_against,
            "recent_form": form_string
        }
    
    async def get_upcoming_fixtures(
        self,
        team_id: Optional[int] = None,
        gw_range: Optional[str] = None
    ) -> Dict[str, Any]:
        """Call get_upcoming_fixtures tool via MCP server or in-process fallback."""
        if self._use_remote_server:
            args = {}
            if team_id is not None:
                args["team_id"] = team_id
            if gw_range is not None:
                args["gw_range"] = gw_range
            return await self._call_remote_tool("get_upcoming_fixtures", args)
        return await self._get_upcoming_fixtures_impl(team_id, gw_range)
    
    async def _get_upcoming_fixtures_impl(
        self,
        team_id: Optional[int] = None,
        gw_range: Optional[str] = None
    ) -> Dict[str, Any]:
        """Direct implementation of get_upcoming_fixtures."""
        bootstrap = await self.fpl_client.get_bootstrap_static()
        current_event = await self.fpl_client.get_current_event()
        current_gw = current_event.get("id", 1) if current_event else 1
        
        fixtures = await self.fpl_client.get_fixtures()
        
        if team_id:
            filtered_fixtures = self.fpl_client.get_fixtures_for_team(team_id, fixtures)
        else:
            filtered_fixtures = fixtures
        
        if gw_range:
            try:
                start_gw, end_gw = map(int, gw_range.split("-"))
                filtered_fixtures = self.fpl_client.get_fixtures_for_gw_range(start_gw, end_gw, filtered_fixtures)
            except ValueError:
                return {"error": "Invalid gw_range format. Use 'start-end' (e.g., '10-15')"}
        
        upcoming = [
            f for f in filtered_fixtures
            if f.get("event", 0) >= current_gw and not f.get("finished", False)
        ]
        
        upcoming.sort(key=lambda x: (x.get("event", 0), x.get("kickoff_time", "")))
        
        formatted_fixtures = []
        for fixture in upcoming:
            home_team = self.fpl_client.get_team_by_id(fixture.get("team_h"), bootstrap)
            away_team = self.fpl_client.get_team_by_id(fixture.get("team_a"), bootstrap)
            
            formatted_fixtures.append({
                "fixture_id": fixture.get("id"),
                "gameweek": fixture.get("event"),
                "home_team": home_team.get("name", "Unknown") if home_team else "Unknown",
                "away_team": away_team.get("name", "Unknown") if away_team else "Unknown",
                "home_team_id": fixture.get("team_h"),
                "away_team_id": fixture.get("team_a"),
                "difficulty_home": fixture.get("team_h_difficulty", 0),
                "difficulty_away": fixture.get("team_a_difficulty", 0),
                "kickoff_time": fixture.get("kickoff_time"),
                "finished": fixture.get("finished", False)
            })
        
        return {
            "fixtures": formatted_fixtures,
            "count": len(formatted_fixtures)
        }
    
    async def get_current_gw_meta(self) -> Dict[str, Any]:
        """Call get_current_gw_meta tool via MCP server or in-process fallback."""
        if self._use_remote_server:
            return await self._call_remote_tool("get_current_gw_meta", {})
        return await self._get_current_gw_meta_impl()

    async def find_players_by_position(
        self,
        position: Union[str, int],
        exclude_player_ids: List[int],
        exclude_team_ids: Optional[List[int]] = None,
        max_results: int = 5,
        include_fields: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        """Call find_players_by_position via MCP server (no in-process fallback currently)."""
        if self._use_remote_server:
            args: Dict[str, Any] = {
                "position": position,
                "exclude_player_ids": exclude_player_ids,
                "max_results": max_results,
            }
            if exclude_team_ids is not None:
                args["exclude_team_ids"] = exclude_team_ids
            if include_fields is not None:
                args["include_fields"] = include_fields
            return await self._call_remote_tool("find_players_by_position", args)
        return {"error": "find_players_by_position requires remote MCP server (no in-process fallback implemented)."}

    async def enrich_player_shortlist(
        self,
        player_ids: List[int],
        exclude_player_ids: Optional[List[int]] = None,
        lookback_gameweeks: int = 5,
        fixture_count: int = 5,
        include_gw_stats: Optional[List[str]] = None,
        sort_by: Optional[str] = None,
        max_results: int = 5,
    ) -> Dict[str, Any]:
        """Call enrich_player_shortlist via MCP server (no in-process fallback currently)."""
        if self._use_remote_server:
            args: Dict[str, Any] = {
                "player_ids": player_ids,
                "lookback_gameweeks": lookback_gameweeks,
                "fixture_count": fixture_count,
                "max_results": max_results,
            }
            if exclude_player_ids is not None:
                args["exclude_player_ids"] = exclude_player_ids
            if include_gw_stats is not None:
                args["include_gw_stats"] = include_gw_stats
            if sort_by is not None:
                args["sort_by"] = sort_by
            return await self._call_remote_tool("enrich_player_shortlist", args)
        return {"error": "enrich_player_shortlist requires remote MCP server (no in-process fallback implemented)."}
    
    async def _get_current_gw_meta_impl(self) -> Dict[str, Any]:
        """Direct implementation of get_current_gw_meta."""
        bootstrap = await self.fpl_client.get_bootstrap_static()
        events = bootstrap.get("events", [])
        
        current_event = next((e for e in events if e.get("is_current")), None)
        if not current_event:
            current_event = max(events, key=lambda x: x.get("id", 0)) if events else None
        
        if not current_event:
            return {"error": "No gameweek data available"}
        
        next_event = next(
            (e for e in events if e.get("id", 0) > current_event.get("id", 0)),
            None
        )
        
        return {
            "current_gw": current_event.get("id", 0),
            "next_gw": next_event.get("id", 0) if next_event else current_event.get("id", 0),
            "deadline_time": current_event.get("deadline_time"),
            "is_finished": current_event.get("finished", False),
            "is_started": current_event.get("is_started", False)
        }
    
    async def _get_current_squad_impl(self, llm_team_id: str) -> Dict[str, Any]:
        from fpl_mcp_server.write_tools import get_current_squad

        return await get_current_squad(llm_team_id)

    async def _get_latest_lineup_impl(self, llm_team_id: str) -> Dict[str, Any]:
        from fpl_mcp_server.write_tools import get_latest_lineup

        return await get_latest_lineup(llm_team_id)

    async def _set_llm_team_state_impl(self, kwargs: Dict[str, Any]) -> Dict[str, Any]:
        from fpl_mcp_server.write_tools import set_llm_team_state

        return await set_llm_team_state(
            llm_team_id=kwargs["llm_team_id"],
            gw=int(kwargs["gw"]),
            squad_player_ids=kwargs["squad_player_ids"],
            bank_million_pounds=float(kwargs["bank_million_pounds"]),
            free_transfers=int(kwargs.get("free_transfers", 1)),
            chips_remaining=kwargs.get("chips_remaining"),
        )

    async def _preview_transfers_impl(self, kwargs: Dict[str, Any]) -> Dict[str, Any]:
        from fpl_mcp_server.write_tools import preview_transfers

        return await preview_transfers(
            llm_team_id=kwargs["llm_team_id"],
            transfers=kwargs.get("transfers") or [],
            use_wildcard=bool(kwargs.get("use_wildcard", False)),
        )

    async def _submit_transfers_impl(self, kwargs: Dict[str, Any]) -> Dict[str, Any]:
        from fpl_mcp_server.write_tools import submit_transfers

        return await submit_transfers(
            llm_team_id=kwargs["llm_team_id"],
            gw=int(kwargs["gw"]),
            snapshot_id=str(kwargs.get("snapshot_id") or "none"),
            transfers=kwargs.get("transfers") or [],
            use_wildcard=bool(kwargs.get("use_wildcard", False)),
        )

    async def _submit_team_impl(self, kwargs: Dict[str, Any]) -> Dict[str, Any]:
        from fpl_mcp_server.write_tools import submit_team

        return await submit_team(
            llm_team_id=kwargs["llm_team_id"],
            gw=int(kwargs["gw"]),
            snapshot_id=str(kwargs.get("snapshot_id") or "none"),
            starting_xi=kwargs["starting_xi"],
            bench=kwargs["bench"],
            captain_id=int(kwargs["captain_id"]),
            vice_id=int(kwargs["vice_id"]),
            chip=str(kwargs.get("chip") or "none"),
        )

    async def close(self):
        """Close the HTTP client."""
        await self.client.aclose()
