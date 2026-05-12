"""Write tools for FPL MCP Server - team management actions."""

from typing import List, Dict, Any, Optional
from fpl_mcp_server.validation import FPLValidator
from fpl_mcp_server.fpl_client import FPLClient
from fpl_mcp_server.config import Config


# Initialize shared instances (lazy load SupabaseDB to avoid warnings)
db = None
fpl_client = FPLClient()
validator = FPLValidator(fpl_client)

def _get_db():
    """Lazy load SupabaseDB only when needed."""
    global db
    if db is None and Config.SUPABASE_URL and Config.SUPABASE_KEY:
        from fpl_mcp_server.db import SupabaseDB
        db = SupabaseDB()
    return db


async def create_snapshot(
    gw: int,
    fpl_payloads: Dict[str, Any],
    search_payloads: Optional[Dict[str, Any]] = None,
    note: Optional[str] = None
) -> dict:
    """
    Create a snapshot for a given gameweek.
    
    Args:
        gw: Gameweek number
        fpl_payloads: Cached FPL API responses
        search_payloads: Optional cached search results
        note: Optional note about the snapshot
    
    Returns:
        Dictionary with snapshot_id
    """
    db_instance = _get_db()
    if not db_instance:
        return {"error": "Database not configured"}
    
    try:
        snapshot_id = db_instance.create_snapshot(gw, fpl_payloads, search_payloads, note)
        return {
            "snapshot_id": snapshot_id,
            "gw": gw,
            "created": True
        }
    except Exception as e:
        return {"error": f"Failed to create snapshot: {str(e)}"}


async def get_snapshot(snapshot_id: str) -> dict:
    """
    Get snapshot metadata by ID.
    
    Args:
        snapshot_id: Snapshot UUID
    
    Returns:
        Dictionary with snapshot metadata
    """
    db_instance = _get_db()
    if not db_instance:
        return {"error": "Database not configured"}
    
    try:
        snapshot = db_instance.get_snapshot(snapshot_id)
        if not snapshot:
            return {"error": f"Snapshot {snapshot_id} not found"}
        
        return {
            "snapshot_id": snapshot_id,
            "gw": snapshot.get("gw"),
            "created_at": snapshot.get("created_at"),
            "note": snapshot.get("note"),
            "has_fpl_payloads": snapshot.get("fpl_payloads") is not None,
            "has_search_payloads": snapshot.get("search_payloads") is not None
        }
    except Exception as e:
        return {"error": f"Failed to get snapshot: {str(e)}"}


async def submit_transfers(
    llm_team_id: str,
    gw: int,
    snapshot_id: str,
    transfers: List[Dict[str, int]],
    use_wildcard: bool = False
) -> dict:
    """
    Submit transfers for an LLM team.
    
    Args:
        llm_team_id: LLM team UUID
        gw: Gameweek number
        snapshot_id: Snapshot UUID
        transfers: List of {out_player_id, in_player_id}
        use_wildcard: Whether to use wildcard
    
    Returns:
        Dictionary with transfer submission results
    """
    db_instance = _get_db()
    if not db_instance:
        return {"error": "Database not configured"}
    
    try:
        # Get current team state
        team_state = db_instance.get_latest_team_state(llm_team_id)
        if not team_state:
            return {"error": f"No team state found for team {llm_team_id}"}
        
        current_squad = team_state.get("squad_player_ids", [])
        current_bank = float(team_state.get("bank", 0))
        current_free_transfers = team_state.get("free_transfers", 1)
        chips_remaining = team_state.get("chips_remaining", {})
        
        # Validate transfers
        is_valid, error, calc_results = await validator.validate_transfers(
            transfers,
            current_squad,
            current_bank,
            current_free_transfers,
            chips_remaining,
            use_wildcard
        )
        
        if not is_valid:
            return {"error": error, "validation_failed": True}
        
        # Update chips if wildcard used
        new_chips = chips_remaining.copy()
        if use_wildcard:
            new_chips["wildcard"] = 0
        
        # Update team state
        new_squad = calc_results["new_squad"]
        new_bank = calc_results["new_bank"]
        new_free_transfers = calc_results["new_free_transfers"]
        
        db_instance.update_team_state(
            llm_team_id,
            gw,
            new_squad,
            new_bank,
            new_free_transfers,
            new_chips
        )
        
        # Create transfer submission
        hit_cost = calc_results["hit_cost"]
        transfer_submission_id = db_instance.create_transfer_submission(
            llm_team_id,
            gw,
            snapshot_id,
            transfers,
            hit_cost,
            use_wildcard
        )
        
        return {
            "transfer_submission_id": transfer_submission_id,
            "transfers": transfers,
            "hit_cost": hit_cost,
            "used_wildcard": use_wildcard,
            "new_squad": new_squad,
            "new_bank": new_bank,
            "new_free_transfers": new_free_transfers,
            "chips_remaining": new_chips
        }
    
    except Exception as e:
        return {"error": f"Failed to submit transfers: {str(e)}"}


async def submit_team(
    llm_team_id: str,
    gw: int,
    snapshot_id: str,
    starting_xi: List[int],
    bench: List[int],
    captain_id: int,
    vice_id: int,
    chip: str = "none"
) -> dict:
    """
    Submit team selection (starting XI, bench, captain, vice, chip).
    
    Args:
        llm_team_id: LLM team UUID
        gw: Gameweek number
        snapshot_id: Snapshot UUID
        starting_xi: List of 11 player IDs
        bench: List of 4 player IDs in order
        captain_id: Captain player ID
        vice_id: Vice-captain player ID
        chip: Chip to use (none, wildcard, bench_boost, triple_captain)
    
    Returns:
        Dictionary with team submission results
    """
    db_instance = _get_db()
    if not db_instance:
        return {"error": "Database not configured"}
    
    try:
        # Get current team state
        team_state = db_instance.get_latest_team_state(llm_team_id)
        if not team_state:
            return {"error": f"No team state found for team {llm_team_id}"}
        
        current_squad = team_state.get("squad_player_ids", [])
        chips_remaining = team_state.get("chips_remaining", {})
        
        # Validate chip availability
        if chip != "none":
            if chip not in ["wildcard", "bench_boost", "triple_captain"]:
                return {"error": f"Invalid chip: {chip}"}
            if chips_remaining.get(chip, 0) == 0:
                return {"error": f"{chip} not available"}
        
        # Load bootstrap for validation
        await validator._ensure_bootstrap()
        
        # Validate formation
        is_valid, error = validator.validate_formation(starting_xi, current_squad)
        if not is_valid:
            return {"error": f"Formation validation failed: {error}"}
        
        # Validate bench
        is_valid, error = validator.validate_bench(bench, current_squad)
        if not is_valid:
            return {"error": f"Bench validation failed: {error}"}
        
        # Validate captain/vice
        is_valid, error = validator.validate_captain_vice(captain_id, vice_id, starting_xi)
        if not is_valid:
            return {"error": f"Captain/vice validation failed: {error}"}
        
        # Create validation report
        validation_report = {
            "formation_valid": True,
            "bench_valid": True,
            "captain_vice_valid": True,
            "chip": chip
        }
        
        # Create team submission
        team_submission_id = db_instance.create_team_submission(
            llm_team_id,
            gw,
            snapshot_id,
            starting_xi,
            bench,
            captain_id,
            vice_id,
            chip,
            validation_report
        )
        
        return {
            "team_submission_id": team_submission_id,
            "starting_xi": starting_xi,
            "bench": bench,
            "captain_id": captain_id,
            "vice_id": vice_id,
            "chip": chip,
            "validation_report": validation_report
        }
    
    except Exception as e:
        return {"error": f"Failed to submit team: {str(e)}"}


async def lock_decision(
    llm_team_id: str,
    gw: int,
    snapshot_id: str
) -> dict:
    """
    Lock a decision for an LLM team.
    
    Args:
        llm_team_id: LLM team UUID
        gw: Gameweek number
        snapshot_id: Snapshot UUID
    
    Returns:
        Dictionary with lock decision results
    """
    db_instance = _get_db()
    if not db_instance:
        return {"error": "Database not configured"}
    
    try:
        # Check if already locked
        existing = db_instance.get_locked_decision(llm_team_id, gw)
        if existing:
            return {
                "error": f"Decision already locked for team {llm_team_id} GW {gw}",
                "lock_id": existing["id"],
                "status": existing["status"]
            }
        
        # Get latest team submission (required)
        # In a real implementation, we'd query for the latest submission
        # For now, we'll require it to be passed or retrieved
        
        # For simplicity, we'll create a lock with the snapshot
        # In production, you'd want to ensure transfers and team submissions exist
        
        lock_id = db_instance.lock_decision(
            llm_team_id,
            gw,
            snapshot_id,
            None,  # transfer_submission_id - would need to be retrieved
            None,  # team_submission_id - would need to be retrieved
            "LOCKED"
        )
        
        return {
            "lock_id": lock_id,
            "llm_team_id": llm_team_id,
            "gw": gw,
            "snapshot_id": snapshot_id,
            "status": "LOCKED",
            "locked": True
        }
    
    except Exception as e:
        return {"error": f"Failed to lock decision: {str(e)}"}
