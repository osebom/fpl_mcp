"""Pydantic models for FPL MCP Server."""

from typing import Optional, List, Dict, Any
from pydantic import BaseModel, Field


class PlayerStatsResponse(BaseModel):
    """Player statistics response model."""
    player_id: int
    player_name: str
    team_name: str
    position: str
    current_price: float
    total_points: int
    points_per_game: float
    recent_form: List[Dict[str, Any]] = Field(default_factory=list)
    upcoming_fixtures: List[Dict[str, Any]] = Field(default_factory=list)
    season_totals: Dict[str, Any] = Field(default_factory=dict)


class TeamPerformanceResponse(BaseModel):
    """Team performance response model."""
    team_id: int
    team_name: str
    recent_fixtures: List[Dict[str, Any]] = Field(default_factory=list)
    goals_for: int = 0
    goals_against: int = 0
    recent_form: str = ""


class FixtureResponse(BaseModel):
    """Fixture response model."""
    fixture_id: int
    gameweek: int
    home_team: str
    away_team: str
    home_team_id: int
    away_team_id: int
    difficulty_home: int
    difficulty_away: int
    kickoff_time: Optional[str] = None
    finished: bool = False


class CurrentGWResponse(BaseModel):
    """Current gameweek metadata response model."""
    current_gw: int
    next_gw: int
    deadline_time: Optional[str] = None
    is_finished: bool = False
    is_started: bool = False
