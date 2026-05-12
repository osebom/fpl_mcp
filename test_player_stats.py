"""Test script for player stats (season summary + gameweek averages)."""

import asyncio
from fpl_mcp_server.fpl_client import FPLClient
from fpl_mcp_server.player_stats_helper import (
    build_player_gameweek_averages,
    build_player_season_summary,
)


async def get_current_gw_meta_direct():
    """Get current gameweek metadata directly."""
    client = FPLClient()
    try:
        bootstrap = await client.get_bootstrap_static()
        events = bootstrap.get("events", [])

        current_event = next((e for e in events if e.get("is_current")), None)
        if not current_event:
            current_event = max(events, key=lambda x: x.get("id", 0)) if events else None

        if not current_event:
            return {"error": "No gameweek data available"}

        next_event = next(
            (e for e in events if e.get("id", 0) > current_event.get("id", 0)),
            None,
        )

        return {
            "current_gw": current_event.get("id", 0),
            "next_gw": next_event.get("id", 0) if next_event else current_event.get("id", 0),
            "deadline_time": current_event.get("deadline_time"),
            "is_finished": current_event.get("finished", False),
            "is_started": current_event.get("is_started", False),
        }
    except Exception as e:
        return {"error": f"Failed to get current GW meta: {str(e)}"}
    finally:
        await client.close()


async def test_player_stats():
    """Test season summary and rolling gameweek averages."""
    print("Testing FPL Player Stats\n")
    print("=" * 60)

    print("\n1. Getting current gameweek metadata...")
    try:
        gw_meta = await get_current_gw_meta_direct()
        if "error" in gw_meta:
            print(f"❌ Error: {gw_meta['error']}")
        else:
            print(f"✅ Current Gameweek: {gw_meta.get('current_gw')}")
            print(f"   Deadline: {gw_meta.get('deadline_time')}")
            print(f"   Finished: {gw_meta.get('is_finished')}")
    except Exception as e:
        print(f"❌ Exception: {str(e)}")
        import traceback
        traceback.print_exc()
        return

    print("\n2. Season summary + gameweek averages (player_id=430)...")
    client = FPLClient()
    try:
        summary = await build_player_season_summary(
            client,
            430,
            include_fields=["form", "form_rank", "goals_scored", "assists", "saves_per_90"],
        )
        if "error" in summary:
            print(f"❌ Error: {summary['error']}")
        else:
            print("✅ Season summary")
            print(f"   ID: {summary.get('id')} | Name: {summary.get('name')} | Position: {summary.get('position')}")
            print(f"   Status: {summary.get('status')} | ppg: {summary.get('ppg')} | form: {summary.get('form')}")

        gw = await build_player_gameweek_averages(
            client,
            430,
            lookback_gameweeks=5,
            stats=["points", "minutes", "goals_scored", "expected_goal_involvements"],
        )
        if "error" in gw:
            print(f"❌ GW averages error: {gw['error']}")
        else:
            print("✅ Gameweek averages (last 5)")
            print(f"   rounds: {gw.get('gameweek_rounds')}")
            print(f"   averages: {gw.get('averages')}")
    except Exception as e:
        print(f"❌ Exception: {str(e)}")
        import traceback
        traceback.print_exc()
    finally:
        await client.close()

    print("\n" + "=" * 60)
    print("Test completed!")


if __name__ == "__main__":
    asyncio.run(test_player_stats())
