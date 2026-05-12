"""Configuration management for FPL MCP Server."""

import os
from typing import Optional
from dotenv import load_dotenv

load_dotenv()


class Config:
    """Application configuration."""
    
    # FPL API
    FPL_API_BASE_URL: str = os.getenv("FPL_API_BASE_URL", "https://fantasy.premierleague.com/api")
    
    # Supabase
    SUPABASE_URL: Optional[str] = os.getenv("SUPABASE_URL")
    SUPABASE_KEY: Optional[str] = os.getenv("SUPABASE_KEY")
    
    # LLM API Keys
    # Support both OPENAI_API_KEY and OPEN_AI_KEY for flexibility
    OPENAI_API_KEY: Optional[str] = os.getenv("OPENAI_API_KEY") or os.getenv("OPEN_AI_KEY")
    COHERE_API_KEY: Optional[str] = os.getenv("COHERE_API_KEY")
    GROQ_API_KEY: Optional[str] = os.getenv("GROQ_API_KEY")
    
    # Cache
    CACHE_TTL_SECONDS: int = int(os.getenv("CACHE_TTL_SECONDS", "600"))
    # Per-endpoint cache TTL overrides (seconds). If unset, falls back to CACHE_TTL_SECONDS.
    FPL_BOOTSTRAP_TTL_SECONDS: int = int(os.getenv("FPL_BOOTSTRAP_TTL_SECONDS", "3600"))
    FPL_FIXTURES_TTL_SECONDS: int = int(os.getenv("FPL_FIXTURES_TTL_SECONDS", "3600"))
    FPL_ELEMENT_SUMMARY_TTL_SECONDS: int = int(os.getenv("FPL_ELEMENT_SUMMARY_TTL_SECONDS", "600"))

    # FPL API throttling (helps avoid bot/rate limiting)
    # Conservative defaults; tune via .env if needed.
    FPL_MAX_REQUESTS_PER_MINUTE: int = int(os.getenv("FPL_MAX_REQUESTS_PER_MINUTE", "90"))
    FPL_JITTER_SLEEP_MS: int = int(os.getenv("FPL_JITTER_SLEEP_MS", "80"))
    
    # MCP Server (server runs here; clients connect to MCP_SERVER_URL)
    MCP_SERVER_PORT: int = int(os.getenv("MCP_SERVER_PORT", "8000"))
    MCP_SERVER_URL: str = os.getenv("MCP_SERVER_URL", "http://127.0.0.1:8000/mcp")

    # LLM network resilience (LangChain adapters)
    # Kept intentionally conservative so notebook runs don't fail on transient timeouts.
    LLM_TIMEOUT_SECONDS: float = float(os.getenv("LLM_TIMEOUT_SECONDS", "60"))
    LLM_MAX_RETRIES: int = int(os.getenv("LLM_MAX_RETRIES", "2"))
    
    @classmethod
    def validate(cls) -> None:
        """Validate required configuration."""
        if not cls.FPL_API_BASE_URL:
            raise ValueError("FPL_API_BASE_URL is required")
