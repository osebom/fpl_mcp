"""Standalone script to run a gameweek."""

import asyncio
import sys
from pathlib import Path

# Add parent directory to path
sys.path.insert(0, str(Path(__file__).parent.parent))

from orchestrator.run_manager import RunManager
from fpl_mcp_server.db import SupabaseDB


async def main():
    """Main function to run a gameweek."""
    import argparse
    
    parser = argparse.ArgumentParser(description="Run FPL LLM Arena for a gameweek")
    parser.add_argument("gw", type=int, help="Gameweek number")
    args = parser.parse_args()
    
    # Initialize run manager
    db = SupabaseDB()
    run_manager = RunManager(db=db)
    
    # Run the gameweek
    print(f"Running Gameweek {args.gw}...")
    summary = await run_manager.run_gw(args.gw)
    
    # Print results
    print("\n" + "="*50)
    print("Run Summary")
    print("="*50)
    print(f"Gameweek: {summary.get('gw')}")
    print(f"Snapshot ID: {summary.get('snapshot_id')}")
    print(f"Teams Run: {summary.get('teams_run')}")
    print(f"Successful: {summary.get('successful')}")
    print(f"Failed: {summary.get('failed')}")
    print("\nResults:")
    for result in summary.get("results", []):
        status = "✓" if result.get("success") else "✗"
        print(f"  {status} {result.get('team_name')}: {result.get('error', 'Success')}")


if __name__ == "__main__":
    asyncio.run(main())
