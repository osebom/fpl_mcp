"""Leaderboard aggregation for FPL LLM Arena."""

from typing import List, Dict, Any, Optional
from fpl_mcp_server.db import SupabaseDB


class Leaderboard:
    """Manages leaderboard calculations."""
    
    def __init__(self, db: SupabaseDB):
        self.db = db
    
    def get_leaderboard(self, gw: Optional[int] = None) -> Dict[str, Any]:
        """
        Get the current leaderboard.
        
        Args:
            gw: Optional gameweek to get leaderboard at that point
        
        Returns:
            Leaderboard dictionary
        """
        try:
            # Get all teams with their latest total points
            if gw:
                # Get points up to and including this gameweek
                query = self.db.client.table("gw_results").select("*, llm_teams(name, provider)").eq("gw", gw).execute()
            else:
                # Get latest total points for each team
                # This requires a more complex query - for simplicity, get all results and aggregate
                query = self.db.client.table("gw_results").select("*, llm_teams(name, provider)").execute()
            
            results = query.data
            
            # Group by team and get latest total
            team_totals: Dict[str, Dict[str, Any]] = {}
            
            for result in results:
                team_id = result["llm_team_id"]
                team_name = result.get("llm_teams", {}).get("name", "Unknown")
                total_points = result.get("total_points", 0)
                result_gw = result.get("gw", 0)
                
                if team_id not in team_totals:
                    team_totals[team_id] = {
                        "team_id": team_id,
                        "team_name": team_name,
                        "total_points": total_points,
                        "latest_gw": result_gw
                    }
                else:
                    # Update if this is a later gameweek or higher total
                    if result_gw > team_totals[team_id]["latest_gw"]:
                        team_totals[team_id]["total_points"] = total_points
                        team_totals[team_id]["latest_gw"] = result_gw
            
            # Convert to list and sort by total points (descending)
            leaderboard = list(team_totals.values())
            leaderboard.sort(key=lambda x: x["total_points"], reverse=True)
            
            # Add rank
            for i, entry in enumerate(leaderboard, start=1):
                entry["rank"] = i
            
            return {
                "leaderboard": leaderboard,
                "count": len(leaderboard),
                "gw": gw
            }
        
        except Exception as e:
            return {"error": f"Failed to get leaderboard: {str(e)}"}
    
    def get_gw_standings(self, gw: int) -> Dict[str, Any]:
        """
        Get standings for a specific gameweek.
        
        Args:
            gw: Gameweek number
        
        Returns:
            Gameweek standings dictionary
        """
        try:
            query = self.db.client.table("gw_results").select("*, llm_teams(name, provider)").eq("gw", gw).execute()
            results = query.data
            
            # Sort by points (descending)
            standings = sorted(results, key=lambda x: x.get("points", 0), reverse=True)
            
            # Add rank
            for i, entry in enumerate(standings, start=1):
                entry["rank"] = i
            
            return {
                "gw": gw,
                "standings": standings,
                "count": len(standings)
            }
        
        except Exception as e:
            return {"error": f"Failed to get GW standings: {str(e)}"}
