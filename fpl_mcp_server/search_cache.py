"""Search result caching for snapshots."""

from typing import Dict, Any, Optional, List
from orchestrator.search_mcp_client import TavilyMCPClient
from fpl_mcp_server.db import SupabaseDB


class SearchCache:
    """Manages caching of search results in snapshots."""
    
    def __init__(self, tavily_client: Optional[TavilyMCPClient] = None, db: Optional[SupabaseDB] = None):
        self.tavily_client = tavily_client or TavilyMCPClient()
        self.db = db
    
    async def search_and_cache(
        self,
        snapshot_id: str,
        queries: List[str]
    ) -> Dict[str, Any]:
        """
        Perform searches and cache results in snapshot.
        
        Args:
            snapshot_id: Snapshot UUID
            queries: List of search queries
        
        Returns:
            Dictionary with search results
        """
        if not self.db:
            return {"error": "Database not configured"}
        
        search_results = {}
        
        for query in queries:
            result = await self.tavily_client.search(query)
            search_results[query] = result
        
        # Update snapshot with search payloads
        try:
            self.db.client.table("snapshots").update({
                "search_payloads": search_results
            }).eq("id", snapshot_id).execute()
        except Exception as e:
            return {"error": f"Failed to cache search results: {str(e)}"}
        
        return {
            "snapshot_id": snapshot_id,
            "queries": queries,
            "results": search_results
        }
    
    async def get_cached_results(self, snapshot_id: str) -> Optional[Dict[str, Any]]:
        """
        Get cached search results from a snapshot.
        
        Args:
            snapshot_id: Snapshot UUID
        
        Returns:
            Cached search results or None
        """
        if not self.db:
            return None
        
        snapshot = self.db.get_snapshot(snapshot_id)
        if snapshot:
            return snapshot.get("search_payloads")
        
        return None
