"""Test player stats functions through MCP client (without requiring Cohere API key)."""

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from orchestrator.mcp_client import MCPClient


async def test_mcp_client_player_stats():
    """Test MCP client calling season summary + gameweek averages."""
    print("Testing MCP Client with Player Stats Tools\n")
    print("=" * 60)

    mcp_client = MCPClient()

    print("\n1. get_player_season_summary (player_id=430)...")
    try:
        summary = await mcp_client.get_player_season_summary(
            player_id=430,
            include_fields=["form", "form_rank", "goals_scored", "assists"],
        )
        if "error" in summary:
            print(f"❌ Error: {summary['error']}")
        else:
            print("✅ Success!")
            print(f"   Name: {summary.get('name')} | Position: {summary.get('position')} | Status: {summary.get('status')}")
            print(f"   ppg: {summary.get('ppg')} | form: {summary.get('form')}")
    except Exception as e:
        print(f"❌ Error: {e!s}")
        import traceback
        traceback.print_exc()

    print("\n2. get_player_gameweek_averages (5 GWs, forward-friendly stats)...")
    try:
        gw = await mcp_client.get_player_gameweek_averages(
            player_id=430,
            lookback_gameweeks=5,
            stats=["points", "minutes", "goals_scored", "assists", "expected_goal_involvements"],
        )
        if "error" in gw:
            print(f"❌ Error: {gw['error']}")
        else:
            print("✅ Success!")
            print(f"   rounds: {gw.get('gameweek_rounds')} | averages: {gw.get('averages')}")
    except Exception as e:
        print(f"❌ Error: {e!s}")
        import traceback
        traceback.print_exc()

    print("\n3. call_tool get_player_season_summary...")
    try:
        result = await mcp_client.call_tool("get_player_season_summary", player_id=430)
        if "error" in result:
            print(f"❌ Error: {result['error']}")
        else:
            print(f"✅ Success! Player: {result.get('name')}")
    except Exception as e:
        print(f"❌ Error: {e!s}")
        import traceback
        traceback.print_exc()

    print("\n" + "=" * 60)
    print("Test completed!")


if __name__ == "__main__":
    asyncio.run(test_mcp_client_player_stats())
