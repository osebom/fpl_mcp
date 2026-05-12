"""
Canonical stat IDs for get_player_gameweek_averages (rolling means over recent gameweeks).

Each stat is averaged across the player's last K gameweek rows in element-summary history
(one row per gameweek they appear in; blank gameweeks usually have no row).
"""

from typing import Any, Callable, Dict, List, Tuple

# (stat_id, one-line description, role_hint)
# role_hint: which positions often care; LLM still chooses freely.
GAMEWEEK_STAT_ENTRIES: List[Tuple[str, str, str]] = [
    (
        "points",
        "Mean FPL points per gameweek (history total_points).",
        "all",
    ),
    (
        "minutes",
        "Mean minutes played per gameweek.",
        "all",
    ),
    (
        "goals_scored",
        "Mean goals scored per gameweek.",
        "def,mid,fwd",
    ),
    (
        "assists",
        "Mean assists per gameweek.",
        "def,mid,fwd",
    ),
    (
        "clean_sheets",
        "Mean clean sheets per gameweek (defensive; often 0 for FWD).",
        "gk,def",
    ),
    (
        "goals_conceded",
        "Mean goals conceded per gameweek (team while player was on pitch).",
        "gk,def",
    ),
    (
        "saves",
        "Mean saves per gameweek.",
        "gk",
    ),
    (
        "saves_per_90",
        "Mean of per-gameweek saves per 90 (saves / (minutes/90)); noisy if minutes low.",
        "gk",
    ),
    (
        "bonus",
        "Mean bonus points per gameweek.",
        "all",
    ),
    (
        "bps",
        "Mean bonus points system score per gameweek.",
        "all",
    ),
    (
        "yellow_cards",
        "Mean yellow cards per gameweek.",
        "all",
    ),
    (
        "red_cards",
        "Mean red cards per gameweek.",
        "all",
    ),
    (
        "influence",
        "Mean ICT influence per gameweek.",
        "all",
    ),
    (
        "creativity",
        "Mean ICT creativity per gameweek.",
        "mid,fwd,def",
    ),
    (
        "threat",
        "Mean ICT threat per gameweek.",
        "all",
    ),
    (
        "ict_index",
        "Mean ICT index per gameweek.",
        "all",
    ),
    (
        "expected_goals",
        "Mean expected goals (xG) per gameweek.",
        "mid,fwd,def",
    ),
    (
        "expected_assists",
        "Mean expected assists (xA) per gameweek.",
        "def,mid,fwd",
    ),
    (
        "expected_goal_involvements",
        "Mean (xG + xA) per gameweek.",
        "mid,fwd,def",
    ),
    (
        "defensive_contribution",
        "Mean (clean_sheets + saves - goals_conceded) per gameweek.",
        "gk,def",
    ),
]

VALID_GW_STAT_IDS = {e[0] for e in GAMEWEEK_STAT_ENTRIES}


def gameweek_stats_reference_doc() -> str:
    """Human-readable catalog for MCP / LangChain tool descriptions."""
    lines = [
        "stats[] must use these exact ids (pick only what matters for the player's role):",
        "",
    ]
    for sid, desc, roles in GAMEWEEK_STAT_ENTRIES:
        lines.append(f"- {sid}: {desc} (often relevant: {roles})")
    return "\n".join(lines)


def _f(h: Dict[str, Any], key: str, default: float = 0.0) -> float:
    v = h.get(key, default)
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def _i(h: Dict[str, Any], key: str) -> int:
    v = h.get(key, 0)
    try:
        return int(v)
    except (TypeError, ValueError):
        return 0


def _row_saves_per_90(h: Dict[str, Any]) -> float:
    m = _i(h, "minutes")
    s = _i(h, "saves")
    return s / (m / 90.0) if m > 0 else 0.0


def _row_defensive_contribution(h: Dict[str, Any]) -> float:
    return float(_i(h, "clean_sheets") + _i(h, "saves") - _i(h, "goals_conceded"))


# stat_id -> (per-gameweek value extractor)
ROW_VALUE_EXTRACTORS: Dict[str, Callable[[Dict[str, Any]], float]] = {
    "points": lambda h: _f(h, "total_points"),
    "minutes": lambda h: _f(h, "minutes"),
    "goals_scored": lambda h: _f(h, "goals_scored"),
    "assists": lambda h: _f(h, "assists"),
    "clean_sheets": lambda h: _f(h, "clean_sheets"),
    "goals_conceded": lambda h: _f(h, "goals_conceded"),
    "saves": lambda h: _f(h, "saves"),
    "saves_per_90": _row_saves_per_90,
    "bonus": lambda h: _f(h, "bonus"),
    "bps": lambda h: _f(h, "bps"),
    "yellow_cards": lambda h: _f(h, "yellow_cards"),
    "red_cards": lambda h: _f(h, "red_cards"),
    "influence": lambda h: _f(h, "influence"),
    "creativity": lambda h: _f(h, "creativity"),
    "threat": lambda h: _f(h, "threat"),
    "ict_index": lambda h: _f(h, "ict_index"),
    "expected_goals": lambda h: _f(h, "expected_goals"),
    "expected_assists": lambda h: _f(h, "expected_assists"),
    "expected_goal_involvements": lambda h: _f(h, "expected_goals") + _f(h, "expected_assists"),
    "defensive_contribution": _row_defensive_contribution,
}
