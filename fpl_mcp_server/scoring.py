"""Points calculation logic for FPL teams."""

from typing import Dict, Any, List, Optional
from fpl_mcp_server.fpl_client import FPLClient
from fpl_mcp_server.db import SupabaseDB


class ScoringCalculator:
    """Calculates FPL points for teams."""
    
    def __init__(self, fpl_client: FPLClient, db: SupabaseDB):
        self.fpl_client = fpl_client
        self.db = db
        self.bootstrap_data: Optional[Dict[str, Any]] = None
    
    async def _ensure_bootstrap(self):
        """Ensure bootstrap data is loaded."""
        if not self.bootstrap_data:
            self.bootstrap_data = await self.fpl_client.get_bootstrap_static()
    
    async def get_player_gw_points(self, player_id: int, gw: int) -> int:
        """
        Get a player's points for a specific gameweek.
        
        Args:
            player_id: Player element ID
            gw: Gameweek number
        
        Returns:
            Points scored in that gameweek
        """
        element_summary = await self.fpl_client.get_element_summary(player_id)
        history = element_summary.get("history", [])
        
        # Find the gameweek in history
        gw_entry = next((h for h in history if h.get("round") == gw), None)
        if gw_entry:
            return gw_entry.get("total_points", 0)
        
        return 0
    
    async def calculate_team_gw_points(
        self,
        llm_team_id: str,
        gw: int
    ) -> Dict[str, Any]:
        """
        Calculate a team's points for a gameweek.
        
        Args:
            llm_team_id: LLM team UUID
            gw: Gameweek number
        
        Returns:
            Dictionary with points breakdown
        """
        # Get locked decision
        locked_decision = self.db.get_locked_decision(llm_team_id, gw)
        if not locked_decision:
            return {"error": f"No locked decision found for team {llm_team_id} GW {gw}"}
        
        # Get team submission
        team_submission_id = locked_decision.get("team_submission_id")
        if not team_submission_id:
            return {"error": "No team submission found in locked decision"}
        
        # Get team submission details
        try:
            submission_response = self.db.client.table("team_submissions").select("*").eq("id", team_submission_id).execute()
            if not submission_response.data:
                return {"error": "Team submission not found"}
            team_submission = submission_response.data[0]
        except Exception as e:
            return {"error": f"Failed to get team submission: {str(e)}"}
        
        starting_xi = team_submission.get("starting_xi", [])
        bench = team_submission.get("bench", [])
        captain_id = team_submission.get("captain_id")
        vice_id = team_submission.get("vice_id")
        chip = team_submission.get("chip", "none")
        
        # Get transfer hit cost
        transfer_submission_id = locked_decision.get("transfer_submission_id")
        hit_cost = 0
        if transfer_submission_id:
            try:
                transfer_response = self.db.client.table("transfer_submissions").select("*").eq("id", transfer_submission_id).execute()
                if transfer_response.data:
                    hit_cost = transfer_response.data[0].get("hit_cost", 0)
            except Exception:
                pass
        
        await self._ensure_bootstrap()
        
        # Calculate starting XI points
        starting_xi_points = 0
        captain_points = 0
        vice_points = 0
        
        for player_id in starting_xi:
            points = await self.get_player_gw_points(player_id, gw)
            starting_xi_points += points
            
            if player_id == captain_id:
                captain_points = points
            if player_id == vice_id:
                vice_points = points
        
        # Apply captain multiplier
        if chip == "triple_captain":
            captain_multiplier = 3
        else:
            captain_multiplier = 2
        
        # If captain didn't play, use vice (simplified - would need to check minutes)
        if captain_points == 0:
            captain_points = vice_points
        
        captain_bonus = captain_points * (captain_multiplier - 1)
        total_xi_points = starting_xi_points + captain_bonus
        
        # Calculate bench points
        bench_points = 0
        for player_id in bench:
            points = await self.get_player_gw_points(player_id, gw)
            bench_points += points
        
        # Apply bench boost
        if chip == "bench_boost":
            total_points = total_xi_points + bench_points + hit_cost
        else:
            total_points = total_xi_points + hit_cost
        
        return {
            "llm_team_id": llm_team_id,
            "gw": gw,
            "starting_xi_points": starting_xi_points,
            "bench_points": bench_points,
            "captain_points": captain_points,
            "captain_multiplier": captain_multiplier,
            "captain_bonus": captain_bonus,
            "hit_cost": hit_cost,
            "chip": chip,
            "total_points": total_points
        }
    
    async def calculate_and_store_gw_points(self, gw: int) -> Dict[str, Any]:
        """
        Calculate points for all teams for a gameweek and store in database.
        
        Args:
            gw: Gameweek number
        
        Returns:
            Summary of calculations
        """
        # Get all LLM teams
        try:
            teams_response = self.db.client.table("llm_teams").select("*").execute()
            teams = teams_response.data
        except Exception as e:
            return {"error": f"Failed to get LLM teams: {str(e)}"}
        
        results = []
        
        for team in teams:
            team_id = team["id"]
            
            # Calculate points
            points_result = await self.calculate_team_gw_points(team_id, gw)
            
            if "error" in points_result:
                results.append({
                    "team_id": team_id,
                    "team_name": team.get("name"),
                    "error": points_result["error"]
                })
                continue
            
            total_points = points_result["total_points"]
            
            # Get previous total points
            try:
                prev_result = self.db.client.table("gw_results").select("*").eq("llm_team_id", team_id).order("gw", desc=True).limit(1).execute()
                prev_total = prev_result.data[0].get("total_points", 0) if prev_result.data else 0
            except Exception:
                prev_total = 0
            
            new_total = prev_total + total_points
            
            # Store or update gw_results
            try:
                self.db.client.table("gw_results").upsert({
                    "llm_team_id": team_id,
                    "gw": gw,
                    "points": total_points,
                    "total_points": new_total
                }, on_conflict="llm_team_id,gw").execute()
            except Exception as e:
                results.append({
                    "team_id": team_id,
                    "team_name": team.get("name"),
                    "error": f"Failed to store results: {str(e)}"
                })
                continue
            
            results.append({
                "team_id": team_id,
                "team_name": team.get("name"),
                "gw_points": total_points,
                "total_points": new_total,
                "success": True
            })
        
        return {
            "gw": gw,
            "teams_calculated": len(results),
            "results": results
        }
