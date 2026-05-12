# Setup Instructions

## Quick Setup

Run the setup script:

```bash
chmod +x setup_env.sh
./setup_env.sh
```

## Manual Setup

### 1. Create Virtual Environment

```bash
python3 -m venv venv
source venv/bin/activate  # On macOS/Linux
# or
venv\Scripts\activate  # On Windows
```

### 2. Install Dependencies

```bash
pip install --upgrade pip
pip install -r requirements.txt
```

### 3. Create .env File

Create a `.env` file in the project root with the following content:

```env
# FPL API Configuration
FPL_API_BASE_URL=https://fantasy.premierleague.com/api

# Supabase Configuration (optional - only needed for database features)
# SUPABASE_URL=your_supabase_url
# SUPABASE_KEY=your_supabase_key

# LLM API Keys (optional - only needed for agent orchestration)
# OPENAI_API_KEY=your_openai_key
# COHERE_API_KEY=your_cohere_key
# GROQ_API_KEY=your_groq_key

# LangSmith (optional - for tracing and comparing agent runs)
# Get your API key at https://smith.langchain.com
# LANGCHAIN_TRACING_V2=true
# LANGCHAIN_API_KEY=your_langsmith_api_key
# LANGCHAIN_PROJECT=fpl-arena

# Cache Configuration
CACHE_TTL_SECONDS=600

# MCP Server (for orchestrator / notebook tests)
MCP_SERVER_PORT=8000
# URL the orchestrator uses to call the MCP server (default http://127.0.0.1:8000/mcp)
# MCP_SERVER_URL=http://127.0.0.1:8000/mcp
```

**Note:** The FPL API doesn't require authentication, so you can test the basic functions without any API keys. Only add Supabase/LLM keys if you need those features.

### Running the MCP server (for notebook / orchestrator tests)

So that Cohere and Groq get data **from the MCP server** (over HTTP), start the server in a separate terminal:

```bash
python -m fpl_mcp_server.main
```

The server listens at `http://127.0.0.1:8000/mcp` by default. The orchestrator’s `MCPClient` connects to `MCP_SERVER_URL` (from `.env` or default above). If the server is not running, tool calls will fail; use in-process fallback by creating the client with `MCPClient(use_remote_server=False)` for local-only testing.

### Observability with LangSmith

To trace and compare agent runs (e.g. Cohere vs Groq) in LangSmith:

1. Sign up at [smith.langchain.com](https://smith.langchain.com) and create an API key.
2. Add to your `.env`:
   ```env
   LANGCHAIN_TRACING_V2=true
   LANGCHAIN_API_KEY=your_langsmith_api_key
   LANGCHAIN_PROJECT=fpl-arena
   ```
3. Run your agent (notebook or `scripts/run_player_scenario_langsmith.py`). Traces appear automatically in the LangSmith project.

No code changes are required—LangChain’s `ainvoke` uses these env vars to send traces when set.

## Testing

After setup, test the FPL client:

```bash
python test_fpl_client.py
```

Or test the full MCP server functions:

```bash
python test_player_stats.py
```

To compare Cohere and Groq on the same scenario (player 430 lookups) with LangSmith tracing:

```bash
# Ensure .env has LANGCHAIN_TRACING_V2=true and LANGCHAIN_API_KEY set
python scripts/run_player_scenario_langsmith.py
```

## Activating the Environment

Each time you work on this project, activate the virtual environment:

```bash
source venv/bin/activate  # macOS/Linux
# or
venv\Scripts\activate  # Windows
```
