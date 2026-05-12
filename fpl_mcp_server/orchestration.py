"""Orchestration tools for FastMCP server."""

from orchestrator.run_manager import RunManager
from fpl_mcp_server.db import SupabaseDB


# Initialize run manager
run_manager = RunManager(db=SupabaseDB() if SupabaseDB else None)


async def start_gw_run(gw: int) -> dict:
    """
    Start a gameweek run for all agents.
    
    Args:
        gw: Gameweek number
    
    Returns:
        Run summary dictionary
    """
    try:
        summary = await run_manager.run_gw(gw)
        return summary
    except Exception as e:
        return {"error": f"Failed to run gameweek: {str(e)}"}
