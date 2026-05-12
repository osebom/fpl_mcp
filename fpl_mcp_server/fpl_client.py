"""FPL API client with caching + throttling."""

import asyncio
import random
import time
from collections import deque
from typing import Deque, Dict, Any, Optional, List
import httpx
from fpl_mcp_server.config import Config


class FPLEndpointCache:
    """In-memory TTL cache for FPL API endpoints (supports per-key TTL)."""

    def __init__(self, ttl_seconds: int = 600):
        # key -> (value, expires_at_epoch_seconds)
        self.cache: Dict[str, tuple[Any, float]] = {}
        self.default_ttl_seconds = ttl_seconds

    def get(self, key: str) -> Optional[Any]:
        """Get cached value if not expired."""
        item = self.cache.get(key)
        if not item:
            return None
        value, expires_at = item
        if time.time() <= expires_at:
            return value
        # expired
        self.cache.pop(key, None)
        return None

    def set(self, key: str, value: Any, ttl_seconds: Optional[int] = None) -> None:
        """Set cached value with TTL (seconds)."""
        ttl = self.default_ttl_seconds if ttl_seconds is None else max(0, int(ttl_seconds))
        self.cache[key] = (value, time.time() + ttl)

    def clear(self) -> None:
        """Clear all cached values."""
        self.cache.clear()


class FPLClient:
    """Client for interacting with FPL API."""
    
    def __init__(self, base_url: str = None, cache_ttl: int = None):
        self.base_url = base_url or Config.FPL_API_BASE_URL
        self.cache = FPLEndpointCache(ttl_seconds=cache_ttl or Config.CACHE_TTL_SECONDS)
        # FPL endpoints can return 403 to "bot-like" clients. Use basic browser-ish headers.
        self.client = httpx.AsyncClient(
            timeout=30.0,
            follow_redirects=True,
            # Avoid picking up corporate/OS proxy env vars that can cause 403 ProxyError.
            trust_env=False,
            headers={
                "User-Agent": (
                    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/124.0.0.0 Safari/537.36"
                ),
                "Accept": "application/json,text/plain,*/*",
                "Accept-Language": "en-US,en;q=0.9",
                # Some edge cases behave better with an explicit origin/referer.
                "Referer": "https://fantasy.premierleague.com/",
                "Origin": "https://fantasy.premierleague.com",
            },
        )

        # Simple per-process rate limiter to avoid bursty traffic.
        self._rate_lock = asyncio.Lock()
        self._request_times: Deque[float] = deque()
        self._max_per_minute = max(1, int(getattr(Config, "FPL_MAX_REQUESTS_PER_MINUTE", 90)))
        self._jitter_sleep_ms = max(0, int(getattr(Config, "FPL_JITTER_SLEEP_MS", 80)))
    
    async def _throttle(self) -> None:
        """Ensure we do not exceed configured requests/minute; adds small jitter."""
        window_s = 60.0
        while True:
            async with self._rate_lock:
                now = time.time()
                # drop old timestamps
                cutoff = now - window_s
                while self._request_times and self._request_times[0] < cutoff:
                    self._request_times.popleft()
                if len(self._request_times) < self._max_per_minute:
                    self._request_times.append(now)
                    break
                # need to wait until the oldest request falls out of the window
                oldest = self._request_times[0]
                sleep_s = max(0.0, (oldest + window_s) - now)
            # sleep outside lock
            await asyncio.sleep(min(sleep_s, 5.0))
        if self._jitter_sleep_ms:
            await asyncio.sleep(random.uniform(0, self._jitter_sleep_ms) / 1000.0)

    async def _get(self, endpoint: str, use_cache: bool = True) -> Dict[str, Any]:
        """Make GET request with caching."""
        cache_key = endpoint
        endpoint_norm = endpoint.lstrip("/").lower()

        def _ttl_for_endpoint() -> int:
            # Most frequently hit endpoints in this project:
            # - bootstrap-static: very stable; safe to cache longer
            # - fixtures: updates but not constantly; cache longer
            # - element-summary/{id}: changes weekly; cache shorter
            if endpoint_norm == "bootstrap-static":
                return int(getattr(Config, "FPL_BOOTSTRAP_TTL_SECONDS", Config.CACHE_TTL_SECONDS))
            if endpoint_norm == "fixtures":
                return int(getattr(Config, "FPL_FIXTURES_TTL_SECONDS", Config.CACHE_TTL_SECONDS))
            if endpoint_norm.startswith("element-summary/"):
                return int(getattr(Config, "FPL_ELEMENT_SUMMARY_TTL_SECONDS", Config.CACHE_TTL_SECONDS))
            return int(getattr(Config, "CACHE_TTL_SECONDS", 600))
        
        # Check cache
        if use_cache:
            cached = self.cache.get(cache_key)
            if cached is not None:
                return cached
        
        # Make request
        url = f"{self.base_url}/{endpoint.lstrip('/')}"
        try:
            await self._throttle()
            response = await self.client.get(url)
            response.raise_for_status()
            data = response.json()
            
            # Cache response
            if use_cache:
                self.cache.set(cache_key, data, ttl_seconds=_ttl_for_endpoint())
            
            return data
        except httpx.HTTPError as e:
            raise Exception(f"FPL API error: {str(e)}")
    
    async def get_bootstrap_static(self) -> Dict[str, Any]:
        """Get bootstrap-static data (players, teams, events, etc.)."""
        return await self._get("bootstrap-static")
    
    async def get_fixtures(self) -> List[Dict[str, Any]]:
        """Get all fixtures."""
        return await self._get("fixtures")
    
    async def get_element_summary(self, player_id: int) -> Dict[str, Any]:
        """Get player element summary."""
        # This endpoint is frequently re-requested during LLM comparisons; cache it briefly.
        return await self._get(f"element-summary/{player_id}", use_cache=True)
    
    async def get_current_event(self) -> Dict[str, Any]:
        """Get current event (gameweek) information."""
        bootstrap = await self.get_bootstrap_static()
        events = bootstrap.get("events", [])
        current_event = next((e for e in events if e.get("is_current")), None)
        if not current_event:
            # Fallback: get the latest event
            current_event = max(events, key=lambda x: x.get("id", 0)) if events else None
        return current_event or {}
    
    def get_player_by_id(self, player_id: int, bootstrap_data: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """Get player data from bootstrap-static by ID."""
        players = bootstrap_data.get("elements", [])
        return next((p for p in players if p.get("id") == player_id), None)
    
    def get_team_by_id(self, team_id: int, bootstrap_data: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """Get team data from bootstrap-static by ID."""
        teams = bootstrap_data.get("teams", [])
        return next((t for t in teams if t.get("id") == team_id), None)
    
    def get_fixtures_for_team(self, team_id: int, fixtures: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Get fixtures for a specific team."""
        return [
            f for f in fixtures
            if f.get("team_h") == team_id or f.get("team_a") == team_id
        ]
    
    def get_fixtures_for_gw_range(self, gw_start: int, gw_end: int, fixtures: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Get fixtures for a gameweek range."""
        return [
            f for f in fixtures
            if gw_start <= f.get("event", 0) <= gw_end
        ]
    
    async def close(self):
        """Close the HTTP client."""
        await self.client.aclose()
