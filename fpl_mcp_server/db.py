"""Supabase client wrapper."""

from typing import Optional, Dict, Any, List
from fpl_mcp_server.config import Config


class SupabaseDB:
    """Wrapper for Supabase database operations."""
    
    def __init__(self, url: Optional[str] = None, key: Optional[str] = None):
        # Lazy import to avoid loading supabase/pyiceberg unless actually needed
        # This prevents deprecation warnings when supabase isn't being used
        try:
            from supabase import create_client, Client
        except ImportError:
            raise ImportError("supabase package not installed. Install with: pip install supabase")
        
        if not url:
            url = Config.SUPABASE_URL
        if not key:
            key = Config.SUPABASE_KEY
        
        if not url or not key:
            raise ValueError("Supabase URL and key must be provided")
        
        self.client: Client = create_client(url, key)
    
    def get_llm_team_by_name(self, name: str) -> Optional[Dict[str, Any]]:
        """Get LLM team by name."""
        try:
            response = self.client.table("llm_teams").select("*").eq("name", name).execute()
            if response.data:
                return response.data[0]
            return None
        except Exception as e:
            raise Exception(f"Failed to get LLM team: {str(e)}")
    
    def get_team_state(self, llm_team_id: str, gw: int) -> Optional[Dict[str, Any]]:
        """Get team state for a specific gameweek."""
        try:
            response = self.client.table("team_state").select("*").eq("llm_team_id", llm_team_id).eq("gw", gw).execute()
            if response.data:
                return response.data[0]
            return None
        except Exception as e:
            raise Exception(f"Failed to get team state: {str(e)}")
    
    def get_latest_team_state(self, llm_team_id: str) -> Optional[Dict[str, Any]]:
        """Get the latest team state for a team."""
        try:
            response = self.client.table("team_state").select("*").eq("llm_team_id", llm_team_id).order("gw", desc=True).limit(1).execute()
            if response.data:
                return response.data[0]
            return None
        except Exception as e:
            raise Exception(f"Failed to get latest team state: {str(e)}")
    
    def create_snapshot(self, gw: int, fpl_payloads: Dict[str, Any], search_payloads: Optional[Dict[str, Any]] = None, note: Optional[str] = None) -> str:
        """Create a snapshot and return its ID."""
        try:
            data = {
                "gw": gw,
                "fpl_payloads": fpl_payloads,
                "search_payloads": search_payloads or {},
                "note": note
            }
            response = self.client.table("snapshots").insert(data).execute()
            return response.data[0]["id"]
        except Exception as e:
            raise Exception(f"Failed to create snapshot: {str(e)}")
    
    def get_snapshot(self, snapshot_id: str) -> Optional[Dict[str, Any]]:
        """Get snapshot by ID."""
        try:
            response = self.client.table("snapshots").select("*").eq("id", snapshot_id).execute()
            if response.data:
                return response.data[0]
            return None
        except Exception as e:
            raise Exception(f"Failed to get snapshot: {str(e)}")
    
    def update_team_state(
        self,
        llm_team_id: str,
        gw: int,
        squad_player_ids: List[int],
        bank: float,
        free_transfers: int,
        chips_remaining: Dict[str, int],
        team_value: Optional[float] = None
    ) -> Dict[str, Any]:
        """Update or create team state."""
        try:
            data = {
                "llm_team_id": llm_team_id,
                "gw": gw,
                "squad_player_ids": squad_player_ids,
                "bank": bank,
                "free_transfers": free_transfers,
                "chips_remaining": chips_remaining,
                "team_value": team_value
            }
            # Use upsert (insert or update)
            response = self.client.table("team_state").upsert(data, on_conflict="llm_team_id,gw").execute()
            return response.data[0]
        except Exception as e:
            raise Exception(f"Failed to update team state: {str(e)}")
    
    def create_transfer_submission(
        self,
        llm_team_id: str,
        gw: int,
        snapshot_id: str,
        transfers: List[Dict[str, int]],
        hit_cost: int,
        used_wildcard: bool
    ) -> str:
        """Create a transfer submission and return its ID."""
        try:
            data = {
                "llm_team_id": llm_team_id,
                "gw": gw,
                "snapshot_id": snapshot_id,
                "transfers": transfers,
                "hit_cost": hit_cost,
                "used_wildcard": used_wildcard
            }
            response = self.client.table("transfer_submissions").insert(data).execute()
            return response.data[0]["id"]
        except Exception as e:
            raise Exception(f"Failed to create transfer submission: {str(e)}")
    
    def create_team_submission(
        self,
        llm_team_id: str,
        gw: int,
        snapshot_id: str,
        starting_xi: List[int],
        bench: List[int],
        captain_id: int,
        vice_id: int,
        chip: str,
        validation_report: Optional[Dict[str, Any]] = None
    ) -> str:
        """Create a team submission and return its ID."""
        try:
            data = {
                "llm_team_id": llm_team_id,
                "gw": gw,
                "snapshot_id": snapshot_id,
                "starting_xi": starting_xi,
                "bench": bench,
                "captain_id": captain_id,
                "vice_id": vice_id,
                "chip": chip,
                "validation_report": validation_report
            }
            response = self.client.table("team_submissions").insert(data).execute()
            return response.data[0]["id"]
        except Exception as e:
            raise Exception(f"Failed to create team submission: {str(e)}"

    def get_latest_team_submission(self, llm_team_id: str) -> Optional[Dict[str, Any]]:
        """Most recent team_submissions row for this team."""
        try:
            response = (
                self.client.table("team_submissions")
                .select("*")
                .eq("llm_team_id", llm_team_id)
                .order("created_at", desc=True)
                .limit(1)
                .execute()
            )
            if response.data:
                return response.data[0]
            return None
        except Exception as e:
            raise Exception(f"Failed to get latest team submission: {str(e)}")
    
    def lock_decision(
        self,
        llm_team_id: str,
        gw: int,
        snapshot_id: str,
        transfer_submission_id: Optional[str],
        team_submission_id: str,
        status: str = "LOCKED"
    ) -> str:
        """Lock a decision and return its ID."""
        try:
            data = {
                "llm_team_id": llm_team_id,
                "gw": gw,
                "snapshot_id": snapshot_id,
                "transfer_submission_id": transfer_submission_id,
                "team_submission_id": team_submission_id,
                "status": status
            }
            response = self.client.table("locked_decisions").upsert(data, on_conflict="llm_team_id,gw").execute()
            return response.data[0]["id"]
        except Exception as e:
            raise Exception(f"Failed to lock decision: {str(e)}")
    
    def get_locked_decision(self, llm_team_id: str, gw: int) -> Optional[Dict[str, Any]]:
        """Get locked decision for a team and gameweek."""
        try:
            response = self.client.table("locked_decisions").select("*").eq("llm_team_id", llm_team_id).eq("gw", gw).execute()
            if response.data:
                return response.data[0]
            return None
        except Exception as e:
            raise Exception(f"Failed to get locked decision: {str(e)}")
    
    def log_agent_run(
        self,
        llm_team_id: Optional[str],
        gw: Optional[int],
        snapshot_id: Optional[str],
        provider: str,
        model_name: str,
        tool_calls: List[Dict[str, Any]],
        final_output: Optional[Dict[str, Any]] = None,
        tokens_in: Optional[int] = None,
        tokens_out: Optional[int] = None,
        cost_estimate: Optional[float] = None,
        prompt_version: Optional[str] = None
    ) -> str:
        """Log an agent run and return its ID."""
        try:
            data = {
                "llm_team_id": llm_team_id,
                "gw": gw,
                "snapshot_id": snapshot_id,
                "provider": provider,
                "model_name": model_name,
                "tool_calls": tool_calls,
                "final_output": final_output,
                "tokens_in": tokens_in,
                "tokens_out": tokens_out,
                "cost_estimate": cost_estimate,
                "prompt_version": prompt_version
            }
            response = self.client.table("agent_run_logs").insert(data).execute()
            return response.data[0]["id"]
        except Exception as e:
            raise Exception(f"Failed to log agent run: {str(e)}")
