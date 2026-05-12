# Testing Cohere Agent with MCP Server

This guide explains how to test that Cohere can talk to the MCP server and use tools in its answers.

## Prerequisites

1. **Set up your `.env` file** with your Cohere API key:
   ```
   COHERE_API_KEY=your_api_key_here
   ```

2. **Install dependencies** (if not already done):
   ```bash
   pip install -r requirements.txt
   ```

## Testing in the Notebook

Open `notebooks/cohere_agent.ipynb` and run the cells in order:

### Cell 1: Imports
This sets up all necessary imports.

### Cell 2: Initialize Components
This creates:
- `CohereAdapter` - Wrapper for Cohere LLM
- `MCPClient` - Client for calling MCP tools
- `AgentOrchestrator` - Orchestrates agent runs with tool calling

### Cell 3: Start Session
This starts a new agent session with the FPL system prompt.

### Cell 4: Test Direct MCP Calls
This verifies that the MCP tools work directly (without Cohere):
- Gets current gameweek metadata
- Gets player stats for Haaland (ID 430)

### Cell 5: Test Cohere with Tools
This is the main test - it asks Cohere a question that requires using MCP tools:
- Question: "What is the current gameweek and when is the deadline? Also, get me the stats for player ID 430 (Erling Haaland)."
- Cohere should:
  1. Call `get_current_gw_meta` tool
  2. Call `get_player_stats` tool with player_id=430
  3. Use the results to answer the question

### Cell 6: Verify Configuration
This checks that your API key is loaded correctly.

## Expected Behavior

When Cohere receives a question that requires tool usage:

1. **First Response**: Cohere will call the appropriate tools (e.g., `get_current_gw_meta`, `get_player_stats`)
2. **Tool Execution**: The orchestrator executes the tools and returns results
3. **Final Response**: Cohere uses the tool results to provide a complete answer

## Troubleshooting

### "COHERE_API_KEY not found"
- Make sure your `.env` file is in the project root
- Check that the key is named exactly `COHERE_API_KEY`
- Restart your notebook kernel after adding the key

### "No tool calls detected"
- Cohere may not always use tools for simple questions
- Try asking more specific questions that clearly require data (e.g., "Get me player stats for ID 430")
- Check that tools are properly bound to the LLM (see `orchestrator/llm_adapter.py`)

### "Error calling tool"
- Check that the MCP client can call tools directly (Cell 4 should work)
- Verify the tool names match exactly: `get_player_stats`, `get_current_gw_meta`, etc.

## Available MCP Tools

The following tools are available to Cohere:

1. **get_player_stats(player_id: int)**
   - Get player information including last 2 gameweeks
   - Example: `get_player_stats(player_id=430)`

2. **get_team_performance(team_id: int, lookback_matches: int = 5)**
   - Get team performance and recent results
   - Example: `get_team_performance(team_id=13, lookback_matches=5)`

3. **get_upcoming_fixtures(team_id: Optional[int] = None, gw_range: Optional[str] = None)**
   - Get upcoming fixtures
   - Example: `get_upcoming_fixtures(team_id=13)` or `get_upcoming_fixtures(gw_range="10-15")`

4. **get_current_gw_meta()**
   - Get current gameweek metadata
   - Example: `get_current_gw_meta()`

## Example Test Questions

Try these questions to test tool calling:

1. **Simple tool call:**
   ```
   What is the current gameweek?
   ```

2. **Multiple tool calls:**
   ```
   What is the current gameweek and get me stats for player ID 430?
   ```

3. **Complex analysis:**
   ```
   Get stats for player ID 430, then get upcoming fixtures for team ID 13, 
   and provide an analysis of Haaland's prospects.
   ```

## How It Works

1. **Tool Creation**: `orchestrator/mcp_tools.py` converts MCP client methods to LangChain tools
2. **Tool Binding**: `orchestrator/llm_adapter.py` binds tools to the Cohere LLM
3. **Tool Execution**: `orchestrator/agent_session.py` handles the tool calling loop:
   - LLM generates response with tool calls
   - Orchestrator executes tools
   - Tool results are added back to conversation
   - LLM generates final response using tool results
