"""Unified LLM interface using LangChain."""

from typing import List, Dict, Any, Optional
from abc import ABC, abstractmethod
from langchain_openai import ChatOpenAI
from langchain_cohere import ChatCohere
from langchain_core.messages import BaseMessage, HumanMessage, AIMessage, SystemMessage
from langchain_core.tools import BaseTool
from fpl_mcp_server.config import Config

# Try to import langchain_groq, fallback to OpenAI-compatible approach if not available
try:
    from langchain_groq import ChatGroq
    GROQ_AVAILABLE = True
except ImportError:
    GROQ_AVAILABLE = False


def _llm_timeout_seconds(*, with_tools: bool) -> float:
    if with_tools:
        return float(Config.LLM_TIMEOUT_WITH_TOOLS_SECONDS)
    return float(Config.LLM_TIMEOUT_SECONDS)


class LLMAdapter(ABC):
    """Abstract base class for LLM adapters."""
    
    @abstractmethod
    async def generate(
        self,
        messages: List[BaseMessage],
        tools: Optional[List[BaseTool]] = None,
        temperature: float = 0.7
    ) -> BaseMessage:
        """Generate a response from the LLM."""
        pass
    
    @abstractmethod
    def get_model_name(self) -> str:
        """Get the model name."""
        pass


class OpenAIAdapter(LLMAdapter):
    """Adapter for OpenAI GPT models."""
    provider_name = "openai"

    def __init__(self, model_name: str = "gpt-4", api_key: Optional[str] = None):
        self.model_name = model_name
        # Store the API key for later use
        self._api_key = api_key or Config.OPENAI_API_KEY
        if not self._api_key:
            raise ValueError("OpenAI API key is required. Set OPENAI_API_KEY or OPEN_AI_KEY in your .env file or pass api_key parameter.")
        self.llm = ChatOpenAI(
            model=model_name,
            api_key=self._api_key,
            temperature=0.7,
            timeout=_llm_timeout_seconds(with_tools=False),
            max_retries=Config.LLM_MAX_RETRIES,
        )
    
    async def generate(
        self,
        messages: List[BaseMessage],
        tools: Optional[List[BaseTool]] = None,
        temperature: float = 0.7
    ) -> BaseMessage:
        """Generate a response using OpenAI."""
        # Use the api_key from initialization, fallback to config
        api_key = getattr(self, '_api_key', None) or Config.OPENAI_API_KEY
        timeout = _llm_timeout_seconds(with_tools=bool(tools))
        
        if tools:
            self.llm = ChatOpenAI(
                model=self.model_name,
                api_key=api_key,
                temperature=temperature,
                timeout=timeout,
                max_retries=Config.LLM_MAX_RETRIES,
            ).bind_tools(tools)
        else:
            # Recreate LLM with current settings if tools not provided
            self.llm = ChatOpenAI(
                model=self.model_name,
                api_key=api_key,
                temperature=temperature,
                timeout=timeout,
                max_retries=Config.LLM_MAX_RETRIES,
            )
        
        response = await self.llm.ainvoke(messages)
        return response
    
    def get_model_name(self) -> str:
        """Get the model name."""
        return self.model_name


class CohereAdapter(LLMAdapter):
    """Adapter for Cohere Command models."""
    provider_name = "cohere"

    def __init__(self, model_name: str = "command-a-03-2025", api_key: Optional[str] = None):
        self.model_name = model_name
        self.llm = ChatCohere(
            model=model_name,
            cohere_api_key=api_key or Config.COHERE_API_KEY,
            temperature=0.7,
            # Ensure transient network issues don't crash the run
            timeout=_llm_timeout_seconds(with_tools=False),
            max_retries=Config.LLM_MAX_RETRIES,
        )
    
    async def generate(
        self,
        messages: List[BaseMessage],
        tools: Optional[List[BaseTool]] = None,
        temperature: float = 0.7
    ) -> BaseMessage:
        """Generate a response using Cohere."""
        timeout = _llm_timeout_seconds(with_tools=bool(tools))
        llm = ChatCohere(
            model=self.model_name,
            cohere_api_key=Config.COHERE_API_KEY,
            temperature=temperature,
            timeout=timeout,
            max_retries=Config.LLM_MAX_RETRIES,
        )
        
        # Bind tools if provided (Cohere supports tool calling via bind_tools)
        if tools:
            try:
                llm = llm.bind_tools(tools)
            except AttributeError:
                # If bind_tools not available, try alternative method
                # Cohere may use different tool binding approach
                pass
        
        response = await llm.ainvoke(messages)
        return response
    
    def get_model_name(self) -> str:
        """Get the model name."""
        return self.model_name


class GroqAdapter(LLMAdapter):
    """Adapter for Groq models (using OpenAI-compatible API or langchain-groq)."""
    provider_name = "groq"

    def __init__(self, model_name: str = "llama-3.3-70b-versatile", api_key: Optional[str] = None):
        self.model_name = model_name
        # Store the API key for later use
        self._api_key = api_key or Config.GROQ_API_KEY
        if not self._api_key:
            raise ValueError("Groq API key is required. Set GROQ_API_KEY in your .env file or pass api_key parameter.")
        
        if GROQ_AVAILABLE:
            # Use langchain-groq if available
            self.llm = ChatGroq(
                model=model_name,
                groq_api_key=self._api_key,
                temperature=0.7,
                timeout=_llm_timeout_seconds(with_tools=False),
                max_retries=Config.LLM_MAX_RETRIES,
            )
        else:
            # Fallback to OpenAI-compatible API (Groq supports OpenAI-compatible endpoints)
            self.llm = ChatOpenAI(
                model=model_name,
                api_key=self._api_key,
                base_url="https://api.groq.com/openai/v1",
                temperature=0.7,
                timeout=_llm_timeout_seconds(with_tools=False),
                max_retries=Config.LLM_MAX_RETRIES,
            )
    
    async def generate(
        self,
        messages: List[BaseMessage],
        tools: Optional[List[BaseTool]] = None,
        temperature: float = 0.7
    ) -> BaseMessage:
        """Generate a response using Groq."""
        api_key = getattr(self, '_api_key', None) or Config.GROQ_API_KEY
        timeout = _llm_timeout_seconds(with_tools=bool(tools))
        
        if GROQ_AVAILABLE:
            llm = ChatGroq(
                model=self.model_name,
                groq_api_key=api_key,
                temperature=temperature,
                timeout=timeout,
                max_retries=Config.LLM_MAX_RETRIES,
            )
        else:
            llm = ChatOpenAI(
                model=self.model_name,
                api_key=api_key,
                base_url="https://api.groq.com/openai/v1",
                temperature=temperature,
                timeout=timeout,
                max_retries=Config.LLM_MAX_RETRIES,
            )
        
        # Bind tools if provided
        if tools:
            llm = llm.bind_tools(tools)
        
        response = await llm.ainvoke(messages)
        return response
    
    def get_model_name(self) -> str:
        """Get the model name."""
        return self.model_name
