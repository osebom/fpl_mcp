"""FastMCP server for FPL LLM Arena."""

from typing import Any, Dict, List, Optional
from fastmcp import FastMCP
from fpl_mcp_server.config import Config
from fpl_mcp_server.fpl_client import FPLClient
from fpl_mcp_server.player_stats_helper import (
    SEASON_SUMMARY_FIELD_DOC,
    build_player_gameweek_averages,
    build_player_season_summary,
    gameweek_averages_tool_doc,
)
# Initialize FastMCP server
mcp = FastMCP("FPL LLM Arena")

# Initialize FPL client
fpl_client = FPLClient()


async def get_player_season_summary(
    player_id: int,
    include_fields: Optional[List[str]] = None,
) -> dict:
    try:
        return await build_player_season_summary(
            fpl_client,
            player_id,
            include_fields=include_fields,
        )
    except Exception as e:
        return {"error": f"Failed to get player season summary: {str(e)}"}


get_player_season_summary.__doc__ = (
    "Season-long profile from FPL bootstrap-static: name, team, position (element_type → "
    "GKP/DEF/MID/FWD), points per game, and status (injury/availability). Use this first.\n\n"
    + SEASON_SUMMARY_FIELD_DOC
)
get_player_season_summary = mcp.tool()(get_player_season_summary)


@mcp.tool()
async def get_players_season_summary(
    player_ids: List[int],
    include_fields: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """
    Batch version of get_player_season_summary for comparing multiple players efficiently.

    Use this when you need season summaries for many players at once (e.g., your whole squad),
    instead of calling get_player_season_summary repeatedly.

    Args:
        player_ids: List of FPL player element IDs
        include_fields: Optional extra bootstrap fields (same semantics as get_player_season_summary)

    Returns:
        Dict with keys: count, players[] (each entry is a season summary or an error for that player_id)
    """
    try:
        if not player_ids:
            return {"error": "player_ids must be a non-empty list"}
        if len(player_ids) > 25:
            return {"error": f"player_ids too large ({len(player_ids)}). Provide <= 25."}
        results = []
        for pid in player_ids:
            try:
                r = await build_player_season_summary(fpl_client, pid, include_fields=include_fields)
            except Exception as e:
                r = {"error": f"Failed to get player season summary: {e!s}", "id": pid}
            results.append(r)
        return {"count": len(results), "players": results}
    except Exception as e:
        return {"error": f"Failed to get players season summary: {str(e)}"}


async def get_player_gameweek_averages(
    player_id: int,
    lookback_gameweeks: int,
    stats: List[str],
) -> dict:
    try:
        return await build_player_gameweek_averages(
            fpl_client,
            player_id,
            lookback_gameweeks=lookback_gameweeks,
            stats=stats,
        )
    except Exception as e:
        return {"error": f"Failed to get gameweek averages: {str(e)}"}


get_player_gameweek_averages.__doc__ = (
    "Rolling averages from official element-summary history over the last K distinct gameweeks "
    "the player has rows for (most recent first). Choose lookback_gameweeks (e.g. 2, 3, 5) and "
    "only the stat ids you need (e.g. skip saves_per_90 for forwards).\n\n"
    + gameweek_averages_tool_doc()
)
get_player_gameweek_averages = mcp.tool()(get_player_gameweek_averages)


@mcp.tool()
async def get_team_performance(
    team_id: int,
    lookback_matches: int = 5
) -> dict:
    """
    Get team performance including recent fixtures and results.
    
    Args:
        team_id: FPL team ID (1-20)
        lookback_matches: Number of recent matches to include (default: 5)
    
    Returns:
        Dictionary with team performance data
    """
    try:
        # Get bootstrap data
        bootstrap = await fpl_client.get_bootstrap_static()
        team = fpl_client.get_team_by_id(team_id, bootstrap)
        
        if not team:
            return {"error": f"Team with ID {team_id} not found"}
        
        # Get fixtures
        fixtures = await fpl_client.get_fixtures()
        team_fixtures = fpl_client.get_fixtures_for_team(team_id, fixtures)
        
        # Filter finished fixtures and sort by gameweek
        finished_fixtures = [
            f for f in team_fixtures
            if f.get("finished", False)
        ]
        finished_fixtures.sort(key=lambda x: x.get("event", 0), reverse=True)
        
        # Get recent matches
        recent_fixtures = finished_fixtures[:lookback_matches]
        
        # Calculate goals for/against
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
            
            opponent = fpl_client.get_team_by_id(opponent_id, bootstrap)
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
        
        # Calculate form string (last 5 results)
        form_string = "".join([r["result"] for r in recent_results[:5]])
        
        return {
            "team_id": team_id,
            "team_name": team.get("name", "Unknown"),
            "recent_fixtures": recent_results,
            "goals_for": goals_for,
            "goals_against": goals_against,
            "recent_form": form_string
        }
    
    except Exception as e:
        return {"error": f"Failed to get team performance: {str(e)}"}


@mcp.tool()
async def get_upcoming_fixtures(
    team_id: Optional[int] = None,
    gw_range: Optional[str] = None
) -> dict:
    """
    Get upcoming fixtures for a team or gameweek range.
    
    Args:
        team_id: Optional FPL team ID to filter by
        gw_range: Optional gameweek range in format "start-end" (e.g., "10-15")
    
    Returns:
        Dictionary with upcoming fixtures
    """
    try:
        # Get bootstrap data
        bootstrap = await fpl_client.get_bootstrap_static()
        
        # Get current gameweek
        current_event = await fpl_client.get_current_event()
        current_gw = current_event.get("id", 1)
        
        # Get fixtures
        fixtures = await fpl_client.get_fixtures()
        
        # Filter fixtures
        if team_id:
            filtered_fixtures = fpl_client.get_fixtures_for_team(team_id, fixtures)
        else:
            filtered_fixtures = fixtures
        
        # Filter by gameweek range if provided
        if gw_range:
            try:
                start_gw, end_gw = map(int, gw_range.split("-"))
                filtered_fixtures = fpl_client.get_fixtures_for_gw_range(start_gw, end_gw, filtered_fixtures)
            except ValueError:
                return {"error": "Invalid gw_range format. Use 'start-end' (e.g., '10-15')"}
        
        # Filter upcoming fixtures only
        upcoming = [
            f for f in filtered_fixtures
            if f.get("event", 0) >= current_gw and not f.get("finished", False)
        ]
        
        # Sort by gameweek
        upcoming.sort(key=lambda x: (x.get("event", 0), x.get("kickoff_time", "")))
        
        # Format fixtures
        formatted_fixtures = []
        for fixture in upcoming:
            home_team = fpl_client.get_team_by_id(fixture.get("team_h"), bootstrap)
            away_team = fpl_client.get_team_by_id(fixture.get("team_a"), bootstrap)
            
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
    
    except Exception as e:
        return {"error": f"Failed to get upcoming fixtures: {str(e)}"}


@mcp.tool()
async def get_current_gw_meta() -> dict:
    """
    Get current gameweek metadata including deadlines and status.
    
    Returns:
        Dictionary with current gameweek information
    """
    try:
        # Get bootstrap data
        bootstrap = await fpl_client.get_bootstrap_static()
        events = bootstrap.get("events", [])
        
        # Find current event
        current_event = next((e for e in events if e.get("is_current")), None)
        if not current_event:
            # Fallback: get the latest event
            current_event = max(events, key=lambda x: x.get("id", 0)) if events else None
        
        if not current_event:
            return {"error": "No gameweek data available"}
        
        # Find next event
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
    
    except Exception as e:
        return {"error": f"Failed to get current GW meta: {str(e)}"}


def _position_to_element_type_id(position: Any) -> Optional[int]:
    """
    Map position input to element_type id.

    Accepts: 1..4, or strings "GKP"/"GK", "DEF", "MID", "FWD"/"FOR".
    """
    if position is None:
        return None
    if isinstance(position, int):
        return position if position in (1, 2, 3, 4) else None
    try:
        s = str(position).strip().upper()
    except Exception:
        return None
    if s in ("1", "GKP", "GK", "GOALKEEPER"):
        return 1
    if s in ("2", "DEF", "DEFENDER"):
        return 2
    if s in ("3", "MID", "MIDFIELDER"):
        return 3
    if s in ("4", "FWD", "FOR", "FORWARD", "STRIKER"):
        return 4
    return None


@mcp.tool()
async def find_players_by_position(
    position: Any,
    exclude_player_ids: List[int],
    exclude_team_ids: Optional[List[int]] = None,
    max_results: int = 5,
    include_fields: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """
    Find *available* replacement candidates by position, excluding the user's squad.

    This tool is meant to generate a small finalist set (typically 3–5 players) to evaluate as
    potential transfer-ins for a specific outgoing player.

    Hard rule: only returns players with status == 'a' (available). Injured/doubtful players are
    never returned.

    Args:
        position: "GKP"/"DEF"/"MID"/"FWD" (or element_type_id 1..4)
        exclude_player_ids: Player element IDs to exclude (usually your current 15-player squad)
        exclude_team_ids: Optional real-life team IDs to exclude (e.g., exclude outgoing player's club)
        max_results: Max number of candidates to return (default 5)
        include_fields: Optional extra bootstrap fields to include per player (e.g. now_cost, total_points,
            form, ict_index, chance_of_playing_next_round). If omitted, returns a compact default set.

    Returns:
        Dict with keys: position, count, players[]
    """
    try:
        if not exclude_player_ids:
            return {
                "error": (
                    "exclude_player_ids must be a non-empty list (your current 15-player squad). "
                    "This prevents suggesting players you already own."
                )
            }
        et_id = _position_to_element_type_id(position)
        if et_id is None:
            return {"error": "Invalid position. Use 'GKP'/'DEF'/'MID'/'FWD' or element_type_id 1..4."}

        if max_results < 1:
            return {"error": "max_results must be >= 1"}

        exclude_players = set(exclude_player_ids or [])
        exclude_teams = set(exclude_team_ids or [])

        bootstrap = await fpl_client.get_bootstrap_static()
        players = bootstrap.get("elements", []) or []

        # Normalize include_fields similarly to player_stats_helper.
        allowed: Optional[set[str]] = None
        if include_fields:
            allowed = {str(f).strip().lower().replace("-", "_") for f in include_fields if str(f).strip()}

        # Defaults: enough for shortlist + later enrichment
        default_keys = {
            "id",
            "web_name",
            "team",
            "element_type",
            "status",
            "now_cost",
            "total_points",
            "points_per_game",
            "form",
            "ict_index",
            "chance_of_playing_next_round",
        }

        def _pick_fields(p: Dict[str, Any]) -> Dict[str, Any]:
            out: Dict[str, Any] = {}
            keys = default_keys if allowed is None else (default_keys | allowed)
            for k in keys:
                if k in p:
                    out[k] = p.get(k)
            # normalized conveniences
            out["team_id"] = out.pop("team", p.get("team"))
            out["element_type_id"] = out.pop("element_type", p.get("element_type"))
            # parse ppg
            try:
                out["ppg"] = float(p.get("points_per_game") or 0.0)
            except Exception:
                out["ppg"] = 0.0
            return out

        candidates: List[Dict[str, Any]] = []
        for p in players:
            pid = p.get("id")
            if pid is None or pid in exclude_players:
                continue
            if p.get("element_type") != et_id:
                continue
            team_id = p.get("team")
            if team_id in exclude_teams:
                continue
            # Always require available
            if p.get("status") != "a":
                continue
            candidates.append(_pick_fields(p))

        # Default sort: prefer higher season ppg, then total points.
        candidates.sort(
            key=lambda x: (
                float(x.get("ppg") or 0.0),
                int(x.get("total_points") or 0),
            ),
            reverse=True,
        )

        out_players = candidates[: max_results]
        return {
            "position": position,
            "element_type_id": et_id,
            "count": len(out_players),
            "players": out_players,
        }
    except Exception as e:
        return {"error": f"Failed to find players by position: {str(e)}"}


@mcp.tool()
async def enrich_player_shortlist(
    player_ids: List[int],
    exclude_player_ids: Optional[List[int]] = None,
    lookback_gameweeks: int = 5,
    fixture_count: int = 5,
    include_gw_stats: Optional[List[str]] = None,
    sort_by: Optional[str] = None,
    max_results: int = 5,
) -> Dict[str, Any]:
    """
    Enrich a small shortlist of candidate player IDs for transfer-in comparison.

    This is intentionally designed for *small* finalist sets. To keep tool calls fast and LLM-friendly,
    the tool rejects huge lists.

    Enrichment includes:
    - season baseline fields from bootstrap-static (ppg, total_points, form, ict_index, price, status)
    - recent averages from element-summary history over last K gameweek rows (minutes, points, and optional stats)
    - next N fixtures for each player's real-life team, including opponent IDs and FDR difficulties
      (LLM can optionally call get_team_performance(opponent_id) to assess opponent form)

    Args:
        player_ids: Candidate player IDs (recommended 3–8; hard limit enforced)
        exclude_player_ids: Optional player IDs to exclude (typically your current 15-player squad). If any
            candidate overlaps, the tool returns an error to prevent recommending a player you already own.
        lookback_gameweeks: Lookback window for recent gameweek history stats
        fixture_count: How many upcoming fixtures to include per player
        include_gw_stats: Optional stat ids to compute recent averages for (see get_player_gameweek_averages catalog)
        sort_by: Optional metric id to sort by. Supported:
            ppg, total_points, form, ict_index,
            avg_minutes_last_k, avg_points_last_k,
            avg_fixture_difficulty_next_n (lower is better)
        max_results: Max players to return after sorting (default 5)

    Returns:
        Dict with keys: count, players[], params
    """
    try:
        if not player_ids:
            return {"error": "player_ids must be a non-empty list"}
        if len(player_ids) > 12:
            return {"error": f"player_ids too large ({len(player_ids)}). Provide <= 12 finalists to compare."}
        if exclude_player_ids:
            owned = set(exclude_player_ids)
            overlap = [pid for pid in player_ids if pid in owned]
            if overlap:
                return {
                    "error": (
                        "player_ids contains player(s) already in the current squad: "
                        f"{sorted(set(overlap))}. Remove them or pass the correct exclude_player_ids."
                    )
                }
        if lookback_gameweeks < 1 or lookback_gameweeks > 38:
            return {"error": "lookback_gameweeks must be between 1 and 38"}
        if fixture_count < 0 or fixture_count > 10:
            return {"error": "fixture_count must be between 0 and 10"}
        if max_results < 1:
            return {"error": "max_results must be >= 1"}

        bootstrap = await fpl_client.get_bootstrap_static()
        all_players = bootstrap.get("elements", []) or []
        player_by_id = {p.get("id"): p for p in all_players if p.get("id") is not None}

        fixtures = await fpl_client.get_fixtures()
        current_event = await fpl_client.get_current_event()
        current_gw = int((current_event or {}).get("id", 1) or 1)

        # Normalize include stats for gw averages
        gw_stats = include_gw_stats or []
        norm_stats = [str(s).strip().lower().replace("-", "_") for s in gw_stats if str(s).strip()]

        def _as_float(v: Any, default: float = 0.0) -> float:
            try:
                return float(v)
            except Exception:
                return default

        enriched: List[Dict[str, Any]] = []
        for pid in player_ids:
            p = player_by_id.get(pid)
            if not p:
                enriched.append({"id": pid, "error": "Player not found in bootstrap-static"})
                continue

            base: Dict[str, Any] = {
                "id": pid,
                "web_name": p.get("web_name", ""),
                "team_id": p.get("team"),
                "element_type_id": p.get("element_type"),
                "status": p.get("status"),
                "now_cost": p.get("now_cost"),
                "total_points": p.get("total_points", 0),
                "form": _as_float(p.get("form", 0.0), 0.0),
                "ict_index": _as_float(p.get("ict_index", 0.0), 0.0),
            }
            base["ppg"] = _as_float(p.get("points_per_game", 0.0), 0.0)

            # Recent averages: always minutes + points, plus optional stats.
            stats_for_avg = list(dict.fromkeys(["minutes", "points"] + norm_stats))
            gw_avg = await build_player_gameweek_averages(
                fpl_client,
                pid,
                lookback_gameweeks=lookback_gameweeks,
                stats=stats_for_avg,
            )
            if isinstance(gw_avg, dict) and "error" in gw_avg:
                base["recent"] = {"error": gw_avg["error"]}
            else:
                avgs = (gw_avg or {}).get("averages", {}) or {}
                base["recent"] = {
                    "lookback_gameweeks": lookback_gameweeks,
                    "avg_minutes_last_k": avgs.get("minutes"),
                    "avg_points_last_k": avgs.get("points"),
                    "averages": avgs,
                    "gameweek_rounds": (gw_avg or {}).get("gameweek_rounds", []),
                }

            team_id = p.get("team")
            team_fixtures = fpl_client.get_fixtures_for_team(team_id, fixtures) if team_id else []
            upcoming = [
                f
                for f in (team_fixtures or [])
                if (f.get("event", 0) or 0) >= current_gw and not f.get("finished", False)
            ]
            upcoming.sort(key=lambda x: (x.get("event", 0), x.get("kickoff_time", "")))
            upcoming = upcoming[:fixture_count] if fixture_count else []

            formatted = []
            diffs: List[float] = []
            for fx in upcoming:
                is_home = fx.get("team_h") == team_id
                opp_id = fx.get("team_a") if is_home else fx.get("team_h")
                opp = fpl_client.get_team_by_id(opp_id, bootstrap) if opp_id else None
                opp_name = (opp or {}).get("name", "Unknown")
                diff = fx.get("team_h_difficulty") if is_home else fx.get("team_a_difficulty")
                try:
                    diffs.append(float(diff or 0))
                except Exception:
                    pass
                formatted.append(
                    {
                        "fixture_id": fx.get("id"),
                        "gameweek": fx.get("event"),
                        "is_home": bool(is_home),
                        "opponent_id": opp_id,
                        "opponent": opp_name,
                        "difficulty": diff,
                        "kickoff_time": fx.get("kickoff_time"),
                    }
                )

            avg_diff = (sum(diffs) / len(diffs)) if diffs else None
            base["fixtures"] = {
                "fixture_count": fixture_count,
                "avg_fixture_difficulty_next_n": round(avg_diff, 3) if avg_diff is not None else None,
                "next_fixtures": formatted,
            }

            enriched.append(base)

        # Sorting
        sort_key = (sort_by or "").strip().lower()
        if sort_key:
            reverse = True
            if sort_key == "avg_fixture_difficulty_next_n":
                reverse = False

            def _k(row: Dict[str, Any]) -> float:
                if sort_key == "ppg":
                    return float(row.get("ppg") or 0.0)
                if sort_key == "total_points":
                    return float(row.get("total_points") or 0.0)
                if sort_key == "form":
                    return float(row.get("form") or 0.0)
                if sort_key == "ict_index":
                    return float(row.get("ict_index") or 0.0)
                if sort_key == "avg_minutes_last_k":
                    return float(((row.get("recent") or {}).get("avg_minutes_last_k")) or 0.0)
                if sort_key == "avg_points_last_k":
                    return float(((row.get("recent") or {}).get("avg_points_last_k")) or 0.0)
                if sort_key == "avg_fixture_difficulty_next_n":
                    v = ((row.get("fixtures") or {}).get("avg_fixture_difficulty_next_n"))
                    return float(v) if v is not None else 999.0
                return 0.0

            enriched.sort(key=_k, reverse=reverse)

        out_players = enriched[: max_results]
        return {
            "count": len(out_players),
            "params": {
                "lookback_gameweeks": lookback_gameweeks,
                "fixture_count": fixture_count,
                "include_gw_stats": norm_stats,
                "sort_by": sort_key or None,
                "max_results": max_results,
            },
            "players": out_players,
        }
    except Exception as e:
        return {"error": f"Failed to enrich shortlist: {str(e)}"}


@mcp.tool()
async def get_current_squad(llm_team_id: str) -> Dict[str, Any]:
    """
    Current 15-man squad, bank (£m), free transfers, chips (from arena CSV/DB), plus live FPL
    gameweek (current_gw, next_gw, deadline) from bootstrap-static. Call first — do not hard-code ids.
    """
    from fpl_mcp_server.write_tools import get_current_squad as _impl

    return await _impl(llm_team_id)


@mcp.tool()
async def get_latest_lineup(llm_team_id: str) -> Dict[str, Any]:
    """
    Most recent saved starting XI, bench (sub order), captain and vice for an arena team.
    Use as the baseline before picking a new lineup for the upcoming gameweek.
    """
    from fpl_mcp_server.write_tools import get_latest_lineup as _impl

    return await _impl(llm_team_id)


@mcp.tool()
async def get_llm_team_state(llm_team_id: str) -> Dict[str, Any]:
    """Backward-compatible alias for get_current_squad."""
    from fpl_mcp_server.write_tools import get_current_squad as _impl

    return await _impl(llm_team_id)


@mcp.tool()
async def set_llm_team_state(
    llm_team_id: str,
    gw: int,
    squad_player_ids: List[int],
    bank_million_pounds: float,
    free_transfers: int = 1,
    chips_remaining: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Save or replace team_state for one gameweek: exactly 15 player ids, valid 2/5/5/3 shape,
    max 3 per club. Bank is in £ millions (e.g. 1.1). Use before preview/submit transfers if no row exists yet.
    """
    from fpl_mcp_server.write_tools import set_llm_team_state as _impl

    return await _impl(
        llm_team_id,
        gw,
        squad_player_ids,
        bank_million_pounds,
        free_transfers=free_transfers,
        chips_remaining=chips_remaining,
    )


@mcp.tool()
async def preview_transfers(
    llm_team_id: str,
    transfers: List[Dict[str, Any]],
    use_wildcard: bool = False,
) -> Dict[str, Any]:
    """
    Validate proposed transfers without persisting: budget, 3-per-club, 2/5/5/3 squad, hit cost.
    Each transfer must be {\"out_player_id\": int, \"in_player_id\": int}.
    """
    from fpl_mcp_server.write_tools import preview_transfers as _impl

    return await _impl(llm_team_id, transfers, use_wildcard=use_wildcard)


@mcp.tool()
async def submit_transfers(
    llm_team_id: str,
    gw: int,
    snapshot_id: str,
    transfers: List[Dict[str, Any]],
    use_wildcard: bool = False,
) -> Dict[str, Any]:
    """
    Validate and save transfers: updates team_state and appends a row to transfer_submissions CSV
    (when using CSV storage). snapshot_id can be a placeholder string (e.g. \"none\") if snapshots are unused.
    """
    from fpl_mcp_server.write_tools import submit_transfers as _impl

    return await _impl(llm_team_id, gw, snapshot_id, transfers, use_wildcard=use_wildcard)


@mcp.tool()
async def submit_team(
    llm_team_id: str,
    gw: int,
    snapshot_id: str,
    starting_xi: List[int],
    bench: List[int],
    captain_id: int,
    vice_id: int,
    chip: str = "none",
) -> Dict[str, Any]:
    """
    Save starting XI, bench order, captain, vice, and optional chip for a gameweek.

    FPL rules enforced: 11 in XI (1 GK, 3–5 DEF, 2–5 MID, 1–3 FWD); bench 4 (1 GK + 3 outfield);
    captain and vice in XI; XI+bench must be exactly the current 15-man squad after transfers.
    Call after submit_transfers for the same gw.
    """
    from fpl_mcp_server.write_tools import submit_team as _impl

    return await _impl(
        llm_team_id,
        gw,
        snapshot_id,
        starting_xi,
        bench,
        captain_id,
        vice_id,
        chip=chip,
    )


if __name__ == "__main__":
    # Validate config
    Config.validate()
    
    # Run the MCP server with HTTP transport so orchestrator/other clients can connect
    mcp.run(
        transport="http",
        host="127.0.0.1",
        port=Config.MCP_SERVER_PORT,
    )
