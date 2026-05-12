"""Tavily MCP client wrapper for web search."""

import httpx
from typing import Dict, Any, List, Optional


class TavilyMCPClient:
    """Client for interacting with Tavily MCP server."""
    
    def __init__(self, base_url: str = "http://localhost:8001"):
        """
        Initialize Tavily MCP client.
        
        Args:
            base_url: Base URL of the Tavily MCP server
        """
        self.base_url = base_url.rstrip("/")
        self.client = httpx.AsyncClient(timeout=30.0)
    
    async def search(self, query: str, max_results: int = 5) -> Dict[str, Any]:
        """
        Search the web using Tavily.
        
        Args:
            query: Search query
            max_results: Maximum number of results to return
        
        Returns:
            Search results dictionary
        """
        try:
            # Tavily MCP typically exposes a search tool
            # Adjust based on actual Tavily MCP server implementation
            response = await self.client.post(
                f"{self.base_url}/tools/search",
                json={
                    "query": query,
                    "max_results": max_results
                }
            )
            response.raise_for_status()
            return response.json()
        except httpx.HTTPError as e:
            return {"error": f"Tavily MCP error: {str(e)}"}
    
    async def search_fpl_news(self, player_name: Optional[str] = None, team_name: Optional[str] = None) -> Dict[str, Any]:
        """
        Search for FPL-related news.
        
        Args:
            player_name: Optional player name to search for
            team_name: Optional team name to search for
        
        Returns:
            Search results dictionary
        """
        if player_name:
            query = f"{player_name} FPL injury news fantasy premier league"
        elif team_name:
            query = f"{team_name} FPL lineup rotation news fantasy premier league"
        else:
            query = "Fantasy Premier League FPL injury news rotation"
        
        return await self.search(query, max_results=5)
    
    async def close(self):
        """Close the HTTP client."""
        await self.client.aclose()
