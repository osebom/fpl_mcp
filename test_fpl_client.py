"""Test script for FPL client functions (doesn't require MCP server)."""

import asyncio
import sys
import os

# Add the project root to path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

try:
    from fpl_mcp_server.fpl_client import FPLClient
except ImportError as e:
    print(f"❌ Import error: {e}")
    print("\nPlease install dependencies first:")
    print("  pip install -r requirements.txt")
    sys.exit(1)

async def test_fpl_client():
    """Test FPL client directly."""
    print("Testing FPL Client Functions\n")
    print("=" * 60)
    
    client = FPLClient()
    
    # Test 1: Get bootstrap data
    print("\n1. Getting bootstrap data...")
    try:
        bootstrap = await client.get_bootstrap_static()
        if bootstrap:
            print(f"✅ Success! Got bootstrap data")
            print(f"   Total players: {len(bootstrap.get('elements', []))}")
            print(f"   Total teams: {len(bootstrap.get('teams', []))}")
            
            # Show first few players
            players = bootstrap.get('elements', [])
            if players:
                print(f"\n   Sample players:")
                for player in players[:5]:
                    name = player.get('web_name', 'Unknown')
                    team_id = player.get('team', '?')
                    pos_id = player.get('element_type', '?')
                    price = player.get('now_cost', 0) / 10.0
                    print(f"      {name} (Team: {team_id}, Pos: {pos_id}, Price: £{price}m)")
        else:
            print("❌ Failed to get bootstrap data")
    except Exception as e:
        print(f"❌ Error: {str(e)}")
        import traceback
        traceback.print_exc()
        return
    
    # Test 2: Get current event
    print("\n2. Getting current gameweek...")
    try:
        current_event = await client.get_current_event()
        if current_event:
            print(f"✅ Current Gameweek: {current_event.get('id')}")
            print(f"   Name: {current_event.get('name', 'N/A')}")
            print(f"   Deadline: {current_event.get('deadline_time', 'N/A')}")
            print(f"   Finished: {current_event.get('finished', False)}")
            current_gw = current_event.get('id', 1)
        else:
            print("❌ Failed to get current event")
            current_gw = 1
    except Exception as e:
        print(f"❌ Error: {str(e)}")
        current_gw = 1
    
    # Test 3: Get a specific player's summary
    print("\n3. Getting player summary (testing with player_id=1)...")
    try:
        element_summary = await client.get_element_summary(1)
        if element_summary:
            print(f"✅ Success! Got player summary")
            history = element_summary.get('history', [])
            print(f"   History entries: {len(history)}")
            if history:
                latest = history[-1]
                print(f"   Latest GW: {latest.get('round')}, Points: {latest.get('total_points')}")
        else:
            print("❌ Failed to get player summary")
    except Exception as e:
        print(f"❌ Error: {str(e)}")
    
    # Test 4: Get fixtures
    print("\n4. Getting fixtures...")
    try:
        fixtures = await client.get_fixtures()
        if fixtures:
            print(f"✅ Success! Got {len(fixtures)} fixtures")
            # Show a few upcoming fixtures
            upcoming = [f for f in fixtures if f.get('event', 0) >= current_gw and not f.get('finished', False)]
            if upcoming:
                print(f"   Upcoming fixtures: {len(upcoming)}")
                for fixture in upcoming[:3]:
                    gw = fixture.get('event', '?')
                    home = fixture.get('team_h', '?')
                    away = fixture.get('team_a', '?')
                    print(f"      GW {gw}: Team {home} vs Team {away}")
        else:
            print("❌ Failed to get fixtures")
    except Exception as e:
        print(f"❌ Error: {str(e)}")
    
    print("\n" + "=" * 60)
    print("Test completed!")

if __name__ == "__main__":
    asyncio.run(test_fpl_client())
