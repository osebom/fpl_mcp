"""
Run the player 430 scenario with Cohere and Groq for LangSmith comparison.

Same user prompt is sent to both models. With tracing and API key set
(LANGCHAIN_* and/or LANGSMITH_*), both runs appear as traces in your LangSmith
project (default project name: fpl_arena).

Usage:
  Set in .env: LANGCHAIN_TRACING_V2=true, LANGSMITH_TRACING=true, LANGCHAIN_API_KEY=<key>,
  LANGSMITH_PROJECT=fpl_arena (optional; script defaults to fpl_arena)
  Then: python scripts/run_player_scenario_langsmith.py
"""

import asyncio
import os
import sys
from pathlib import Path

# Load .env before importing app code
try:
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).parent.parent / ".env")
except ImportError:
    pass

# LangSmith: mirror LANGCHAIN_* ↔ LANGSMITH_* and default project (matches notebook / .env)
if os.getenv("LANGSMITH_API_KEY") and not os.getenv("LANGCHAIN_API_KEY"):
    os.environ["LANGCHAIN_API_KEY"] = os.environ["LANGSMITH_API_KEY"]
if os.getenv("LANGCHAIN_API_KEY") and not os.getenv("LANGSMITH_API_KEY"):
    os.environ["LANGSMITH_API_KEY"] = os.environ["LANGCHAIN_API_KEY"]
_ls = os.getenv("LANGSMITH_PROJECT") or os.getenv("LANGCHAIN_PROJECT") or "fpl_arena"
os.environ["LANGSMITH_PROJECT"] = _ls
os.environ["LANGCHAIN_PROJECT"] = _ls
if os.getenv("LANGCHAIN_TRACING_V2", "").lower() in ("true", "1", "yes") or os.getenv(
    "LANGSMITH_TRACING", ""
).lower() in ("true", "1", "yes"):
    os.environ["LANGCHAIN_TRACING_V2"] = "true"
    os.environ["LANGSMITH_TRACING"] = "true"
else:
    os.environ.setdefault("LANGCHAIN_TRACING_V2", "true")
    os.environ.setdefault("LANGSMITH_TRACING", "true")
os.environ.setdefault("LANGCHAIN_CALLBACKS_BACKGROUND", "false")

# Add project root to path
sys.path.insert(0, str(Path(__file__).parent.parent))

from orchestrator.llm_adapter import CohereAdapter, GroqAdapter
from orchestrator.agent_session import AgentOrchestrator
from orchestrator.mcp_client import MCPClient
from orchestrator.prompts import get_fpl_agent_prompt
from orchestrator.guardrails import GuardrailConfig

# Fixed scenario: player 430 (Haaland) — info, his team's form, next fixture, opponent's form
PLAYER_430_USER_PROMPT = """For player ID 430:
1. Get the player's information and performance.
2. Get their team's recent performance (use team_id from step 1).
3. Get upcoming fixtures for that team and identify the next fixture and the opponent team.
4. Get that opponent team's recent performance.
Summarize in a short report: player form, own team form, next opponent, and opponent form."""


async def run_model(name: str, adapter, mcp_client: MCPClient, guardrail_config: GuardrailConfig):
    """Run the player 430 scenario with one LLM adapter. Returns (response_text, tool_calls_count, error)."""
    orchestrator = AgentOrchestrator(
        llm_adapter=adapter,
        mcp_client=mcp_client,
        guardrail_config=guardrail_config,
    )
    system_prompt = get_fpl_agent_prompt()
    orchestrator.start_session(system_prompt)

    response, should_stop, error = await orchestrator.run_step(PLAYER_430_USER_PROMPT)
    summary = orchestrator.get_session_summary()
    tool_calls = summary.get("tool_calls_count", 0)

    if error:
        return None, tool_calls, error
    return (response.content if response else None), tool_calls, None


async def main():
    # LangSmith reminder
    if os.getenv("LANGCHAIN_TRACING_V2", "").lower() not in ("true", "1", "yes"):
        print("Hint: Set LANGCHAIN_TRACING_V2=true and LANGCHAIN_API_KEY in .env to see traces in LangSmith.")
    elif not os.getenv("LANGCHAIN_API_KEY"):
        print("Hint: Set LANGCHAIN_API_KEY in .env to enable LangSmith tracing.")

    mcp_client = MCPClient()
    guardrail_config = GuardrailConfig(
        max_tool_calls_per_run=20,
        max_agent_steps=10,
        timeout_seconds=120,
    )

    print("=" * 60)
    print("Player 430 scenario — Cohere")
    print("=" * 60)
    try:
        cohere_adapter = CohereAdapter(model_name="command-a-03-2025")
        cohere_text, cohere_tools, cohere_err = await run_model(
            "Cohere", cohere_adapter, mcp_client, guardrail_config
        )
        if cohere_err:
            print(f"Error: {cohere_err}")
        else:
            print(f"Tool calls: {cohere_tools}")
            print(cohere_text[:800] + ("..." if len(cohere_text) > 800 else ""))
    except Exception as e:
        print(f"Error: {e}")
        cohere_tools = 0

    print("\n" + "=" * 60)
    print("Player 430 scenario — Groq (llama-3.3-70b-versatile)")
    print("=" * 60)
    try:
        groq_adapter = GroqAdapter(model_name="llama-3.3-70b-versatile")
        groq_text, groq_tools, groq_err = await run_model(
            "Groq", groq_adapter, mcp_client, guardrail_config
        )
        if groq_err:
            print(f"Error: {groq_err}")
        else:
            print(f"Tool calls: {groq_tools}")
            print(groq_text[:800] + ("..." if len(groq_text) > 800 else ""))
    except Exception as e:
        print(f"Error: {e}")
        groq_tools = 0

    print("\n" + "=" * 60)
    print("Done. Compare both runs in LangSmith:")
    print("  https://smith.langchain.com")
    print(
        "  (Project: "
        + (os.getenv("LANGSMITH_PROJECT") or os.getenv("LANGCHAIN_PROJECT") or "default")
        + ")"
    )
    print("=" * 60)


if __name__ == "__main__":
    asyncio.run(main())
