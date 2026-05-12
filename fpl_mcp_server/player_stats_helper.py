"""
Player tools: season summary (bootstrap) and rolling gameweek averages (element-summary history).
"""

from typing import Any, Dict, List, Optional, Set

from fpl_mcp_server.fpl_client import FPLClient
from fpl_mcp_server.gameweek_stat_catalog import (
    ROW_VALUE_EXTRACTORS,
    VALID_GW_STAT_IDS,
    gameweek_stats_reference_doc,
)

SEASON_SUMMARY_FIELD_DOC = """
Default response (include_fields omitted) includes: id, name, web_name, team_id, element_type_id,
position, position_name, ppg, points_per_game (string from FPL), status. status is availability
(a, i, d, s, u) — always returned.

Optional include_fields adds only these extra bootstrap fields (if omitted, only defaults):
form, form_rank, influence_rank, points_per_game_rank, threat_rank, goals_scored, assists,
now_cost (0.1m units), selected_by_percent, total_points, ict_index, expected_goals,
expected_assists, news, chance_of_playing_next_round, chance_of_playing_this_round,
defensive_contribution_per_90, expected_assists_per_90, expected_goal_involvements_per_90,
saves_per_90.

If include_fields is a non-empty list, only default keys plus requested extras are returned
(status and id are always kept).
"""


def gameweek_averages_tool_doc() -> str:
    return gameweek_stats_reference_doc()


def _resolve_position(bootstrap: Dict[str, Any], player: Dict[str, Any]) -> Dict[str, Any]:
    et_id = player.get("element_type")
    out: Dict[str, Any] = {"element_type_id": et_id}
    if et_id is None:
        out["position"] = None
        out["position_name"] = None
        return out
    for et in bootstrap.get("element_types", []):
        if et.get("id") == et_id:
            out["position"] = et.get("singular_name_short") or et.get("plural_name_short")
            out["position_name"] = et.get("singular_name") or et.get("plural_name")
            return out
    out["position"] = None
    out["position_name"] = None
    return out


def _normalize_field_set(include_fields: Optional[List[str]]) -> Optional[Set[str]]:
    if not include_fields:
        return None
    return {f.strip().lower().replace("-", "_") for f in include_fields if f and str(f).strip()}


def _season_extra_keys() -> Set[str]:
    return {
        "form",
        "form_rank",
        "influence_rank",
        "points_per_game_rank",
        "threat_rank",
        "goals_scored",
        "assists",
        "now_cost",
        "selected_by_percent",
        "total_points",
        "ict_index",
        "expected_goals",
        "expected_assists",
        "news",
        "chance_of_playing_next_round",
        "chance_of_playing_this_round",
        "defensive_contribution_per_90",
        "expected_assists_per_90",
        "expected_goal_involvements_per_90",
        "saves_per_90",
    }


async def build_player_season_summary(
    fpl_client: FPLClient,
    player_id: int,
    include_fields: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """
    Core season profile from bootstrap-static. Default = identity + position + ppg + status.
    """
    bootstrap = await fpl_client.get_bootstrap_static()
    players = bootstrap.get("elements", [])
    player = next((p for p in players if p.get("id") == player_id), None)
    if not player:
        return {"error": f"Player with ID {player_id} not found"}

    first_name = player.get("first_name", "")
    second_name = player.get("second_name", "")
    name = f"{first_name} {second_name}".strip()
    ppg_str = player.get("points_per_game", "0.0")
    ppg = float(ppg_str) if ppg_str else 0.0
    pos_info = _resolve_position(bootstrap, player)

    minutes = int(player.get("minutes", 0) or 0)
    minutes_per_90 = minutes / 90.0 if minutes > 0 else 0.0
    clean_sheets = int(player.get("clean_sheets", 0) or 0)
    saves = int(player.get("saves", 0) or 0)
    goals_conceded = int(player.get("goals_conceded", 0) or 0)
    defensive_contribution_per_90 = (
        (clean_sheets + saves - goals_conceded) / minutes_per_90 if minutes_per_90 > 0 else 0.0
    )
    expected_assists = float(player.get("expected_assists", 0.0) or 0.0)
    expected_goals = float(player.get("expected_goals", 0.0) or 0.0)
    expected_assists_per_90 = expected_assists / minutes_per_90 if minutes_per_90 > 0 else 0.0
    expected_goal_involvements_per_90 = (
        (expected_goals + expected_assists) / minutes_per_90 if minutes_per_90 > 0 else 0.0
    )
    saves_per_90 = saves / minutes_per_90 if minutes_per_90 > 0 else 0.0

    core: Dict[str, Any] = {
        "id": player_id,
        "name": name,
        "web_name": player.get("web_name", ""),
        "team_id": player.get("team"),
        "element_type_id": pos_info["element_type_id"],
        "position": pos_info["position"],
        "position_name": pos_info["position_name"],
        "ppg": ppg,
        "points_per_game": player.get("points_per_game", "0.0"),
        "status": player.get("status", ""),
    }

    extras: Dict[str, Any] = {
        "form": float(player.get("form", "0.0") or 0.0),
        "form_rank": player.get("form_rank"),
        "influence_rank": player.get("influence_rank"),
        "points_per_game_rank": player.get("points_per_game_rank"),
        "threat_rank": player.get("threat_rank"),
        "goals_scored": player.get("goals_scored", 0),
        "assists": player.get("assists", 0),
        "now_cost": player.get("now_cost"),
        "selected_by_percent": player.get("selected_by_percent"),
        "total_points": player.get("total_points", 0),
        "ict_index": player.get("ict_index"),
        "expected_goals": expected_goals,
        "expected_assists": expected_assists,
        "news": player.get("news"),
        "chance_of_playing_next_round": player.get("chance_of_playing_next_round"),
        "chance_of_playing_this_round": player.get("chance_of_playing_this_round"),
        "defensive_contribution_per_90": round(defensive_contribution_per_90, 2),
        "expected_assists_per_90": round(expected_assists_per_90, 2),
        "expected_goal_involvements_per_90": round(expected_goal_involvements_per_90, 2),
        "saves_per_90": round(saves_per_90, 2),
    }

    allowed_extras = _normalize_field_set(include_fields)
    if allowed_extras is None:
        return core

    out = dict(core)
    valid_extra = _season_extra_keys()
    for key in allowed_extras:
        if key in valid_extra and key in extras:
            out[key] = extras[key]
    return out


def _mean(values: List[float]) -> float:
    if not values:
        return 0.0
    return sum(values) / len(values)


async def build_player_gameweek_averages(
    fpl_client: FPLClient,
    player_id: int,
    lookback_gameweeks: int,
    stats: List[str],
) -> Dict[str, Any]:
    """
    Mean of selected stats over the last `lookback_gameweeks` gameweek rows in element history.
    """
    if lookback_gameweeks < 1 or lookback_gameweeks > 38:
        return {"error": "lookback_gameweeks must be between 1 and 38"}
    if not stats:
        return {"error": "stats must include at least one stat id; see tool description catalog"}

    norm_stats = [s.strip().lower().replace("-", "_") for s in stats if s and str(s).strip()]
    unknown = [s for s in norm_stats if s not in VALID_GW_STAT_IDS]
    if unknown:
        return {
            "error": f"Unknown stat id(s): {unknown}. Valid ids: {sorted(VALID_GW_STAT_IDS)}",
        }

    bootstrap = await fpl_client.get_bootstrap_static()
    players = bootstrap.get("elements", [])
    player = next((p for p in players if p.get("id") == player_id), None)
    if not player:
        return {"error": f"Player with ID {player_id} not found"}

    try:
        element_summary = await fpl_client.get_element_summary(player_id)
    except Exception as e:
        return {"error": f"Failed to load element summary: {e!s}"}

    history = element_summary.get("history", [])
    if not history:
        return {
            "player_id": player_id,
            "gameweeks_requested": lookback_gameweeks,
            "gameweeks_in_sample": 0,
            "gameweek_rounds": [],
            "averages": {s: None for s in norm_stats},
            "note": "No gameweek history for this player.",
        }

    by_round: Dict[int, Dict[str, Any]] = {}
    for h in history:
        r = h.get("round")
        if r is None:
            continue
        try:
            ri = int(r)
        except (TypeError, ValueError):
            continue
        by_round[ri] = h

    sorted_rounds = sorted(by_round.keys())
    selected_rounds = sorted_rounds[-lookback_gameweeks :]
    rows = [by_round[r] for r in selected_rounds]

    averages: Dict[str, Any] = {}
    for sid in norm_stats:
        fn = ROW_VALUE_EXTRACTORS[sid]
        vals = [fn(h) for h in rows]
        averages[sid] = round(_mean(vals), 3) if vals else None

    return {
        "player_id": player_id,
        "gameweeks_requested": lookback_gameweeks,
        "gameweeks_in_sample": len(rows),
        "gameweek_rounds": selected_rounds,
        "averages": averages,
    }
