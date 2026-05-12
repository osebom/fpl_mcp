"""Session memory and state management for agents."""

from typing import List, Dict, Any, Optional
from dataclasses import dataclass, field
from langchain_core.messages import BaseMessage, HumanMessage, AIMessage, SystemMessage, ToolMessage
from langchain_core.tools import BaseTool
from .guardrails import GuardrailEnforcer, GuardrailConfig
from .mcp_client import MCPClient
from .search_mcp_client import TavilyMCPClient
from .tool_adapters import get_adapter_for_provider


def _is_tool_parse_error(e: BaseException) -> bool:
    """True if the error is a 400 from the LLM API due to tool-call issues (e.g. Groq)."""
    msg = str(e).lower()
    if "output_parse_failed" in msg or "parsing failed" in msg or "could not be parsed" in msg:
        return True
    if "tool_use_failed" in msg or "tool call validation failed" in msg or "which was not in request.tools" in msg:
        return True
    if "400" in msg and ("bad request" in msg or "invalid_request" in msg):
        return True
    exc = e
    while exc:
        if type(exc).__name__ == "BadRequestError":
            return True
        exc = getattr(exc, "__context__", None)
    return False


@dataclass
class AgentSession:
    """Session state for an agent run."""
    messages: List[BaseMessage] = field(default_factory=list)
    tool_call_history: List[Dict[str, Any]] = field(default_factory=list)
    final_output: Optional[Dict[str, Any]] = None
    metadata: Dict[str, Any] = field(default_factory=dict)
    
    def add_message(self, message: BaseMessage) -> None:
        """Add a message to the session."""
        self.messages.append(message)
    
    def add_tool_call(self, tool_name: str, args: Dict[str, Any], result: Dict[str, Any]) -> None:
        """Record a tool call and its result."""
        self.tool_call_history.append({
            "tool_name": tool_name,
            "args": args,
            "result": result
        })
    
    def set_final_output(self, output: Dict[str, Any]) -> None:
        """Set the final output of the session."""
        self.final_output = output
    
    def get_summary(self) -> Dict[str, Any]:
        """Get a summary of the session."""
        return {
            "message_count": len(self.messages),
            "tool_calls_count": len(self.tool_call_history),
            "has_final_output": self.final_output is not None,
            "metadata": self.metadata
        }


class AgentOrchestrator:
    """Orchestrates agent runs with session memory and guardrails."""
    
    def __init__(
        self,
        llm_adapter,
        mcp_client: Optional[MCPClient] = None,
        guardrail_config: Optional[GuardrailConfig] = None,
        search_client: Optional[TavilyMCPClient] = None
    ):
        self.llm_adapter = llm_adapter
        self.mcp_client = mcp_client or MCPClient()
        self.search_client = search_client or TavilyMCPClient()
        self.guardrail_enforcer = GuardrailEnforcer(guardrail_config)
        self.session: Optional[AgentSession] = None
    
    def start_session(self, system_prompt: str) -> AgentSession:
        """Start a new agent session."""
        self.session = AgentSession()
        self.guardrail_enforcer.start_run()
        
        # Add system message
        system_msg = SystemMessage(content=system_prompt)
        self.session.add_message(system_msg)
        
        return self.session
    
    async def run_step(self, user_input: str, max_iterations: int = 10) -> tuple[BaseMessage, bool, Optional[str]]:
        """
        Run a single agent step with tool calling support.
        
        Args:
            user_input: User's input message
            max_iterations: Maximum number of tool call iterations
        
        Returns:
            (response_message, should_stop, error_message)
        """
        if not self.session:
            raise ValueError("No active session. Call start_session() first.")
        
        # Add user message
        user_msg = HumanMessage(content=user_input)
        self.session.add_message(user_msg)
        
        # Check guardrails before step
        should_stop, error = self.guardrail_enforcer.record_step()
        if should_stop:
            return None, True, error
        
        # Discover tools from MCP server and get adapter for this LLM (Cohere, Groq, etc.)
        provider = getattr(self.llm_adapter, "provider_name", "cohere")
        adapter_fn = get_adapter_for_provider(provider)
        tools = await adapter_fn(self.mcp_client)

        # Run agent loop with tool calling
        for iteration in range(max_iterations):
            try:
                response = await self.llm_adapter.generate(
                    self.session.messages,
                    tools=tools,
                    temperature=0.7
                )
            except Exception as e:
                if _is_tool_parse_error(e):
                    # Groq/some models return 400 when tool-call output can't be parsed; fallback to text-only
                    print("\n⚠️  LLM returned a parse error with tools; retrying with text-only request.")
                    print(f"   Parse error detail: {e!s}")
                    if self.session.tool_call_history:
                        follow_up = HumanMessage(
                            content="Your response could not be processed. Summarize the tool results above in 2-3 sentences. Do not call tools."
                        )
                    else:
                        follow_up = HumanMessage(
                            content="Reply in 2-3 sentences only. Do not use tools."
                        )
                    self.session.add_message(follow_up)
                    response = await self.llm_adapter.generate(
                        self.session.messages,
                        tools=None,
                        temperature=0.7
                    )
                    self.session.add_message(response)
                    break
                raise
            self.session.add_message(response)

            # Check if LLM wants to call tools
            # Cohere/LangChain may structure tool_calls differently
            tool_calls = None
            if hasattr(response, 'tool_calls') and response.tool_calls:
                tool_calls = response.tool_calls
            elif hasattr(response, 'additional_kwargs') and 'tool_calls' in response.additional_kwargs:
                tool_calls = response.additional_kwargs['tool_calls']
            
            if tool_calls:
                # Execute tool calls
                for tool_call in tool_calls:
                    # Handle different tool call formats
                    if isinstance(tool_call, dict):
                        tool_name = tool_call.get('name') or tool_call.get('function', {}).get('name', '')
                        tool_args = tool_call.get('args') or tool_call.get('function', {}).get('arguments', {})
                        tool_call_id = tool_call.get('id', f"{tool_name}_{iteration}")
                    else:
                        # Handle LangChain ToolCall object
                        tool_name = getattr(tool_call, 'name', '')
                        tool_args = getattr(tool_call, 'args', {})
                        tool_call_id = getattr(tool_call, 'id', f"{tool_name}_{iteration}")
                    
                    # Parse JSON args if string
                    if isinstance(tool_args, str):
                        import json
                        try:
                            tool_args = json.loads(tool_args)
                        except json.JSONDecodeError:
                            tool_args = {}

                    # Some providers/tool-bindings wrap args under {"kwargs": {...}}.
                    if (
                        isinstance(tool_args, dict)
                        and "kwargs" in tool_args
                        and isinstance(tool_args.get("kwargs"), dict)
                        and len(tool_args) == 1
                    ):
                        tool_args = tool_args["kwargs"]
                    
                    # Find the tool
                    tool_func = None
                    for tool in tools:
                        if tool.name == tool_name:
                            tool_func = tool
                            break
                    
                    if tool_func:
                        try:
                            # Execute tool - LangChain's ainvoke should handle async properly
                            tool_result = await tool_func.ainvoke(tool_args)
                            
                            # Double-check: if result is still a coroutine, await it
                            # This can happen if the tool wrapper doesn't properly handle async
                            import inspect
                            import asyncio
                            
                            # Check multiple ways a coroutine might appear
                            if inspect.iscoroutine(tool_result):
                                print(f"⚠️  Warning: Tool result is a coroutine, awaiting...")
                                tool_result = await tool_result
                            elif hasattr(tool_result, '__await__'):
                                print(f"⚠️  Warning: Tool result has __await__, awaiting...")
                                tool_result = await tool_result
                            
                            # Record tool call (store as dict for serialization)
                            result_for_storage = tool_result if isinstance(tool_result, (str, dict, list)) else str(tool_result)
                            self.session.add_tool_call(tool_name, tool_args, {"result": result_for_storage})
                            
                            # Format tool result for Cohere
                            # The tool functions already return strings (JSON formatted)
                            if isinstance(tool_result, str):
                                result_content = tool_result
                            elif tool_result is None:
                                result_content = "No result returned"
                            else:
                                # If somehow we get a dict/list, convert to JSON string
                                import json
                                try:
                                    result_content = json.dumps(tool_result, indent=2)
                                except (TypeError, ValueError) as e:
                                    # If it's still a coroutine somehow, convert to string
                                    if inspect.iscoroutine(tool_result) or hasattr(tool_result, '__await__'):
                                        result_content = f"Error: Tool returned a coroutine that couldn't be awaited. Type: {type(tool_result)}"
                                    else:
                                        result_content = f"Error formatting result: {str(e)}\nRaw result: {str(tool_result)}"
                            
                            # Add tool result to conversation
                            tool_msg = ToolMessage(
                                content=result_content,
                                tool_call_id=tool_call_id
                            )
                            self.session.add_message(tool_msg)
                            
                            # Debug: print tool result
                            print(f"\n🔧 Tool '{tool_name}' executed successfully")
                            print(f"   Args: {tool_args}")
                            result_preview = result_content[:200] if len(result_content) > 200 else result_content
                            print(f"   Result preview: {result_preview}...")
                        except Exception as e:
                            error_msg = f"Error calling {tool_name}: {str(e)}"
                            import traceback
                            print(f"\n❌ Tool '{tool_name}' error: {error_msg}")
                            print(traceback.format_exc())
                            tool_msg = ToolMessage(
                                content=error_msg,
                                tool_call_id=tool_call_id
                            )
                            self.session.add_message(tool_msg)
                # Continue loop to let LLM process tool results
                continue
            else:
                # No more tool calls, return final response
                break
        
        # Some models (e.g. Groq) return empty content when done with tools; force a text summary
        content = getattr(response, "content", None)
        if isinstance(content, list):
            content = " ".join(
                str(p.get("text", p)) for p in content
                if isinstance(p, dict) and "text" in p
            ) or (str(content[0]) if content else "")
        content = (content or "").strip()
        if not content and self.session.tool_call_history:
            follow_up = HumanMessage(
                content="You have all the data from the tools. Reply in 2-3 sentences only with a short summary. Do not call any tools."
            )
            self.session.add_message(follow_up)
            response = await self.llm_adapter.generate(
                self.session.messages,
                tools=None,
                temperature=0.7
            )
            self.session.add_message(response)

        # Check guardrails after step
        should_stop, error = self.guardrail_enforcer.check_guardrails()

        return response, should_stop, error
    
    def get_session_summary(self) -> Dict[str, Any]:
        """Get a summary of the current session."""
        if not self.session:
            return {"error": "No active session"}
        
        session_summary = self.session.get_summary()
        run_summary = self.guardrail_enforcer.get_run_summary()
        
        return {
            **session_summary,
            "run_state": run_summary
        }
