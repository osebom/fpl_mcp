# FPL LLM Arena

A Model Context Protocol (MCP) server and agent orchestration system for Fantasy Premier League (FPL) team management. This project enables multiple LLM agents (GPT, Cohere) to compete in FPL by making weekly team decisions.

## Architecture

- **FastMCP Server**: Exposes FPL data and team management tools via MCP protocol
- **Supabase**: Persistent storage for team states, decisions, and results
- **LangChain Orchestrator**: Manages multi-LLM agent interactions with session memory and guardrails
- **External Search MCP**: Tavily integration for injury/news updates

## Setup

1. **Python environment** (recommended):

   ```bash
   python3 -m venv venv
   source venv/bin/activate   # macOS/Linux
   # venv\Scripts\activate    # Windows
   pip install --upgrade pip
   pip install -r requirements.txt
   ```

2. **Environment variables**: create a `.env` file in the **project root** (same directory as this README). For a full template and optional keys (LLMs, LangSmith, Supabase), see [`SETUP.md`](SETUP.md).

3. **Jupyter** (for notebooks): included in `requirements.txt` (`jupyter`, `ipykernel`).

## Run the MCP server

The orchestrator and notebooks call tools **over HTTP** against this server. Start it **before** running agent notebooks that use `MCPClient` with the remote server (default).

From the **project root**, with your virtual environment activated:

```bash
source venv/bin/activate   # if you use venv
python -m fpl_mcp_server.main
```

You should see logs indicating HTTP transport, for example:

- **URL**: `http://127.0.0.1:8000/mcp` (default)
- **Port**: set `MCP_SERVER_PORT` in `.env` to change the port (default `8000`).
- **Client URL**: the orchestrator reads `MCP_SERVER_URL` (default `http://127.0.0.1:8000/mcp`). Keep it in sync if you change host or port.

Leave this terminal running. Use a **second** terminal for Jupyter or scripts.

## Run the Jupyter notebooks

1. Start the **MCP server** (see above) unless you intentionally use in-process tools (`MCPClient(use_remote_server=False)` in your own code; the stock notebooks expect the server).

2. From the **project root**, with `venv` activated and `.env` present if you use API keys:

   ```bash
   jupyter lab
   # or: jupyter notebook
   ```

3. Open a notebook under `notebooks/`:

   | Notebook | Purpose |
   | --- | --- |
   | [`notebooks/player_430_langsmith_test.ipynb`](notebooks/player_430_langsmith_test.ipynb) | Same FPL scenario for **Cohere vs Groq**; **LangSmith** tracing when API key + tracing flags are set (`LANGCHAIN_*` and/or `LANGSMITH_TRACING`, `LANGSMITH_PROJECT`; the notebook defaults the project to **`fpl_arena`** if unset). Run the **first code cell before others** (or **Restart Kernel → Run All**) so `.env` loads before LangChain imports. For how exported runs map to tools and the final answer, see [LangSmith traces](#langsmith-traces-how-to-read-a-run) below. |
   | [`notebooks/cohere_agent.ipynb`](notebooks/cohere_agent.ipynb) | Interactive tests for the **Cohere** agent and MCP tools. Requires `COHERE_API_KEY` in `.env` for model calls. |
   | [`notebooks/gpt_agent.ipynb`](notebooks/gpt_agent.ipynb) | Tests with **OpenAI** via `OpenAIAdapter`. Requires `OPENAI_API_KEY` (or `OPEN_AI_KEY`) in `.env`. |

4. **What you should see**: cells that hit the MCP server print tool summaries and model answers (e.g. transfer recommendations or player summaries). If the server is down, you will see connection errors; start `python -m fpl_mcp_server.main` and re-run.

For LangSmith setup and a CLI alternative (`scripts/run_player_scenario_langsmith.py`), see [`SETUP.md`](SETUP.md).

### LangSmith traces: how to read a run

Each traced run is one end-to-end agent turn. In the LangSmith UI you see a tree (LLM steps and tool spans). In the **Run → Inputs / Outputs** (or exported JSON), the same story is stored as a **message list** plus the **final generation**.

**What each part is**

| Field | What it contains |
| --- | --- |
| `inputs.messages` | Conversation so far: `SystemMessage` and `HumanMessage` first, then alternating **`AIMessage`** (model text + optional `tool_calls`) and **`ToolMessage`** (JSON string returned by each tool). |
| Middle of `messages` | Each `AIMessage` with `finish_reason: TOOL_CALL` (or equivalent) is one model step that requested tools; the following `ToolMessage` blocks are those results, in order. Parallel tool calls appear as multiple `tool_calls` on one `AIMessage`, then multiple `ToolMessage`s. |
| `outputs.generations` | The **last** model reply when it stops calling tools: plain-text transfer advice (`N transfers:` / `0 transfers:`) and token usage for that step only. In the trace table below this maps to **row 28** (**Output**). |

The **Input** panel in LangSmith is the same sequence as `inputs.messages[0]` in an export: one row per message, top to bottom. The **final recommendation** does **not** appear there; it is only under **Output** (see row **28** below). Previews are shortened like the UI ellipsis.

| # | Role | What you see (scroll order) |
| ---: | --- | --- |
| 1 | **System** | `You are an FPL assistant…` — rules for transfers, tools, and strict plain-text output formats. |
| 2 | **User** | `Here are the player IDs in my current squad (15 players):` `470, 411, 5, … 683` — plus `My most recent starters…` and the instruction to decide on transfers. |
| 3 | **AI** | Plan text (`I will first use get_players_season_summary…`) and a **tool call** to `get_players_season_summary` with all 15 IDs and `include_fields` like `now_cost`, `total_points`, `form`, `ict_index`, `chance_of_playing_next_round`. |
| 4 | **Tool** | JSON: `"count": 15`, `"players": [` … `]` — full squad snapshot (e.g. Dúbravka id 470, Gibbs-White id 515 `status: "d"`, Vicario id 565 `status: "i"`, etc.). |
| 5 | **AI** | Summarises positions (e.g. GKP×2, DEF×5, MID×5, FWD×3), then **tool calls**: eleven `get_player_gameweek_averages` (one per listed starter id) with `lookback_gameweeks: 5` and stats `points`, `minutes`, … plus one `get_upcoming_fixtures` with `{}`. |
| 6–16 | **Tool** | **Eleven** JSON blobs from `get_player_gameweek_averages` — one per starter, e.g. `{ "player_id": 470, "gameweeks_requested": 5, "gameweek_rounds": [31,32,…], "averages": { "points": 2.0, "minutes": 72.0, … } }` through id **136** (same pattern for 411, 5, 74, 517, 21, 515, 449, 430, 249, …). |
| 17 | **Tool** | `get_upcoming_fixtures` → `"fixtures": [` … `]`, `"count": 21` — upcoming rows with `gameweek`, `home_team` / `away_team`, `difficulty_*`, `kickoff_time`. |
| 18 | **AI** | Short plan, then **four** `find_players_by_position` calls (GKP / DEF / MID / FWD), each with the full squad in `exclude_player_ids`, `max_results`, `include_fields`. |
| 19 | **Tool** | GKP shortlist JSON — `"position": "GKP"`, `"players": [` Benitez, Ellborg, Raya … `]`. |
| 20 | **Tool** | DEF shortlist — e.g. Guéhi, Muñoz, Senesi. |
| 21 | **Tool** | MID shortlist — e.g. Semenyo, Bruno G., Casemiro. |
| 22 | **Tool** | FWD shortlist — e.g. Bowen, Watkins, Calvert-Lewin. |
| 23 | **AI** | Plan to enrich shortlists; **four** `enrich_player_shortlist` calls (candidate id triples per position, same `exclude_player_ids`, `lookback_gameweeks: 5`, `fixture_count: 3`, etc.). |
| 24 | **Tool** | Enriched GKP candidates — each player with `recent.avg_minutes_last_k`, `recent.avg_points_last_k`, `fixtures.next_fixtures`, … |
| 25–27 | **Tool** | Same **enrich** shape for DEF, MID, and FWD groups. |
| 28 | **Output** (LangSmith **Output** tab; not a row in **Input**) | Plain-text recommendation — the model stops calling tools. In exports: `outputs.generations[0].text` (or `message.kwargs.content`). Example from the same run: `0 transfers:` then `reason: …` with `finish_reason: COMPLETE`. |

**Example final result** (truncated wording from a real trace):

```text
0 transfers:
reason: I couldn't identify any transfer options that would clearly improve your starting XI. Your current squad seems well-balanced and performing adequately.
```

If the model recommends moves, the **Output** block uses the `N transfers:` / `transfer 1` / `player out:` … format from the system prompt instead.

When reading JSON exports, each **AI** row’s `tool_calls` array lines up with the next **Tool** rows **in order** until the model returns only text.

## Project Structure

- `fpl_mcp_server/` - FastMCP server with FPL tools
- `orchestrator/` - Agent orchestration and LLM adapters
- `notebooks/` - Jupyter notebooks for testing agents
- `db/migrations/` - Supabase database migrations
- `scripts/` - Utility scripts

## Stages

1. ✅ FPL MCP Read-only tools
2. ⏳ Notebook agent tests
3. ⏳ Supabase integration + write tools
4. ⏳ Full E2E submission flow
5. ⏳ Manual run trigger
6. ⏳ Scoring + leaderboard
7. ⏳ Search MCP integration

## License

MIT
