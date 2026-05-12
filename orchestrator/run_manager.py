"""Orchestration logic for running agents."""

import asyncio
from typing import Dict, Any, List, Optional
from orchestrator.llm_adapter import OpenAIAdapter, CohereAdapter
from orchestrator.agent_session import AgentOrchestrator
from orchestrator.mcp_client import MCPClient
from orchestrator.prompts import get_fpl_agent_prompt
from orchestrator.guardrails import GuardrailConfig
from fpl_mcp_server.db import SupabaseDB
from fpl_mcp_server.fpl_client import FPLClient


class RunManager:
    """Manages orchestration of agent runs."""
    
    def __init__(self, db: Optional[SupabaseDB] = None):
        self.db = db or (SupabaseDB() if SupabaseDB else None)
        self.fpl_client = FPLClient()
        self.mcp_client = MCPClient()
    
    async def run_agent(
        self,
        provider: str,
        model_name: str,
        llm_team_id: str,
        gw: int,
        snapshot_id: str,
        team_state: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        """
        Run a single agent for a gameweek.
        
        Args:
            provider: LLM provider (openai, cohere)
            model_name: Model name
            llm_team_id: LLM team UUID
            gw: Gameweek number
            snapshot_id: Snapshot UUID
            team_state: Optional current team state
        
        Returns:
            Run results dictionary
        """
        # Initialize LLM adapter
        if provider == "openai":
            llm_adapter = OpenAIAdapter(model_name=model_name)
        elif provider == "cohere":
            llm_adapter = CohereAdapter(model_name=model_name)
        else:
            return {"error": f"Unknown provider: {provider}"}
        
        # Initialize orchestrator
        guardrail_config = GuardrailConfig()
        orchestrator = AgentOrchestrator(
            llm_adapter=llm_adapter,
            mcp_client=self.mcp_client,
            guardrail_config=guardrail_config
        )
        
        # Start session
        system_prompt = get_fpl_agent_prompt(team_state)
        session = orchestrator.start_session(system_prompt)
        
        # Run agent (simplified - in production would have full agent loop)
        user_prompt = f"""
        Make your FPL team decisions for Gameweek {gw}.
        Use the available tools to analyze players, teams, and fixtures.
        Then submit your transfers, team selection, and lock your decision.
        """
        
        try:
            # Run agent steps (simplified - would iterate until completion)
            response, should_stop, error = await orchestrator.run_step(user_prompt)
            
            if error:
                return {
                    "success": False,
                    "error": error,
                    "provider": provider,
                    "model_name": model_name
                }
            
            # Get session summary
            summary = orchestrator.get_session_summary()
            
            # Log to database
            log_id = None
            if self.db:
                log_id = self.db.log_agent_run(
                    llm_team_id=llm_team_id,
                    gw=gw,
                    snapshot_id=snapshot_id,
                    provider=provider,
                    model_name=model_name,
                    tool_calls=session.tool_call_history,
                    final_output=session.final_output,
                    prompt_version="1.0"
                )
            
            return {
                "success": True,
                "provider": provider,
                "model_name": model_name,
                "log_id": log_id,
                "summary": summary
            }
        
        except Exception as e:
            return {
                "success": False,
                "error": str(e),
                "provider": provider,
                "model_name": model_name
            }
    
    async def run_gw(self, gw: int) -> Dict[str, Any]:
        """
        Run all agents for a gameweek.
        
        Args:
            gw: Gameweek number
        
        Returns:
            Run summary dictionary
        """
        if not self.db:
            return {"error": "Database not configured"}
        
        # Create snapshot
        bootstrap = await self.fpl_client.get_bootstrap_static()
        fixtures = await self.fpl_client.get_fixtures()
        
        fpl_payloads = {
            "bootstrap": bootstrap,
            "fixtures": fixtures
        }
        
        snapshot_id = self.db.create_snapshot(gw, fpl_payloads)
        
        # Get all LLM teams
        try:
            teams_response = self.db.client.table("llm_teams").select("*").execute()
            teams = teams_response.data
        except Exception as e:
            return {"error": f"Failed to get LLM teams: {str(e)}"}
        
        results = []
        
        # Run each agent sequentially
        for team in teams:
            team_id = team["id"]
            provider = team["provider"]
            team_name = team["name"]
            
            # Get team state
            team_state = self.db.get_latest_team_state(team_id)
            
            # Determine model name based on provider
            model_name = "gpt-4" if provider == "openai" else "command-r-plus"
            
            # Run agent
            result = await self.run_agent(
                provider=provider,
                model_name=model_name,
                llm_team_id=team_id,
                gw=gw,
                snapshot_id=snapshot_id,
                team_state=team_state
            )
            
            results.append({
                "team_name": team_name,
                "team_id": team_id,
                **result
            })
        
        # Create run summary
        summary = {
            "gw": gw,
            "snapshot_id": snapshot_id,
            "teams_run": len(results),
            "successful": sum(1 for r in results if r.get("success")),
            "failed": sum(1 for r in results if not r.get("success")),
            "results": results
        }
        
        return summary
