"""Session memory and state management for agents."""

import asyncio
from typing import List, Dict, Any, Optional
from dataclasses import dataclass, field
from langchain_core.messages import BaseMessage, HumanMessage, AIMessage, SystemMessage, ToolMessage
from langchain_core.tools import BaseTool
from fpl_mcp_server.config import Config
from .guardrails import GuardrailEnforcer, GuardrailConfig
from .mcp_client import MCPClient
from .search_mcp_client import TavilyMCPClient
from .tool_adapters import get_adapter_for_provider

_TRANSIENT_HTTP_STATUS = frozenset({408, 429, 500, 502, 503, 504})


def _is_invalid_tool_generation_error(e: BaseException) -> bool:
    """Cohere 422 when tool-call history / definitions confuse the model."""
    msg = str(e).lower()
    if "invalid_tool_generation" in msg:
        return True
    if "unprocessableentityerror" in type(e).__name__.lower() and "422" in msg:
        return True
    status = _http_status_from_exception(e)
    if status == 422 and "tool" in msg:
        return True
    return False


def _strip_tool_phase_human_messages(messages: List[BaseMessage]) -> List[BaseMessage]:
    """
    Cohere v2 rejects user messages placed directly after tool results (mid tool-loop).
    Legacy runs may have HumanMessage nudges there; drop them before the next LLM call.
    """
    cleaned: List[BaseMessage] = []
    for m in messages:
        if (
            isinstance(m, HumanMessage)
            and cleaned
            and isinstance(cleaned[-1], ToolMessage)
        ):
            continue
        cleaned.append(m)
    return cleaned


def _inject_arena_guidance_on_tool_message(
    session: "AgentSession", tool_name: str, guidance: str
) -> None:
    """Append retry / give-up text to the tool result message (Cohere-safe)."""
    if not guidance.strip():
        return
    suffix = "\n\n---\n" + guidance.strip()
    last_ai_idx: Optional[int] = None
    for i in range(len(session.messages) - 1, -1, -1):
        if isinstance(session.messages[i], AIMessage):
            last_ai_idx = i
            break
    if last_ai_idx is None:
        return

    target_ids: set[str] = set()
    ai = session.messages[last_ai_idx]
    for tc in getattr(ai, "tool_calls", None) or []:
        name = tc.get("name") if isinstance(tc, dict) else getattr(tc, "name", "")
        if name != tool_name:
            continue
        tc_id = tc.get("id") if isinstance(tc, dict) else getattr(tc, "id", None)
        if tc_id:
            target_ids.add(str(tc_id))

    for i in range(last_ai_idx + 1, len(session.messages)):
        m = session.messages[i]
        if not isinstance(m, ToolMessage):
            continue
        if target_ids and m.tool_call_id not in target_ids:
            continue
        content = m.content if isinstance(m.content, str) else str(m.content or "")
        if suffix.strip() in content:
            return
        session.messages[i] = ToolMessage(
            content=content + suffix,
            tool_call_id=m.tool_call_id,
        )
        return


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


def _is_token_rate_limit_error(e: BaseException) -> bool:
    """Groq (and similar) may return 413/429 when input+tools exceed TPM or burst limits."""
    msg = str(e).lower()
    if "rate_limit_exceeded" in msg:
        return True
    if "tokens per minute" in msg or ("tpm" in msg and "limit" in msg):
        return True
    if "rate_limit" in msg and "token" in msg:
        return True
    if "too large for model" in msg and "token" in msg:
        return True
    if "413" in msg and "token" in msg:
        return True
    return False


def _iter_exception_chain(e: BaseException):
    seen: set[int] = set()
    exc: Optional[BaseException] = e
    while exc is not None and id(exc) not in seen:
        seen.add(id(exc))
        yield exc
        exc = exc.__cause__ or exc.__context__


def _http_status_from_exception(e: BaseException) -> Optional[int]:
    for exc in _iter_exception_chain(e):
        for attr in ("status_code", "status", "http_status"):
            code = getattr(exc, attr, None)
            if code is not None:
                try:
                    return int(code)
                except (TypeError, ValueError):
                    pass
    msg = str(e).lower()
    for code in _TRANSIENT_HTTP_STATUS:
        if f"status_code: {code}" in msg or f"status_code={code}" in msg:
            return code
        if f" {code} server error" in msg:
            return code
    return None


def _is_transient_llm_error(e: BaseException) -> bool:
    """Retryable LLM failures: 5xx/429, gateway errors, timeouts, TPM limits."""
    if _is_token_rate_limit_error(e):
        return True
    try:
        import httpx

        if isinstance(
            e,
            (
                httpx.ReadTimeout,
                httpx.ConnectTimeout,
                httpx.TimeoutException,
                httpx.ConnectError,
            ),
        ):
            return True
    except ImportError:
        pass
    for exc in _iter_exception_chain(e):
        if type(exc).__name__ in (
            "ReadTimeout",
            "ConnectTimeout",
            "TimeoutError",
            "APITimeoutError",
            "APIConnectionError",
        ):
            return True
    msg = str(e).lower()
    if "readtimeout" in msg or "timed out" in msg or "timeout exceeded" in msg:
        return True
    if "connection error" in msg or "connection reset" in msg:
        return True
    status = _http_status_from_exception(e)
    if status is not None and status in _TRANSIENT_HTTP_STATUS:
        return True
    if any(
        phrase in msg
        for phrase in (
            "502 server error",
            "bad gateway",
            "service unavailable",
            "gateway timeout",
            "internal server error",
        )
    ):
        return True
    return False


def _llm_retry_reason(e: BaseException) -> str:
    status = _http_status_from_exception(e)
    if status is not None:
        return f"transient HTTP {status} from LLM API"
    if _is_token_rate_limit_error(e):
        return "token/TPM rate limit"
    return "transient LLM API error"


def _llm_retry_wait_seconds(attempt: int, e: BaseException) -> float:
    if _is_token_rate_limit_error(e):
        return 2.0 * (2**attempt)
    return float(Config.LLM_RETRY_BASE_DELAY_SECONDS) * (2**attempt)


def _llm_retry_max_attempts() -> int:
    return int(Config.LLM_RETRY_MAX_ATTEMPTS)


def _groq_tool_result_max_chars() -> int:
    return int(Config.GROQ_TOOL_RESULT_MAX_CHARS)


def _truncate_for_groq(text: str) -> str:
    max_chars = _groq_tool_result_max_chars()
    if len(text) <= max_chars:
        return text
    return text[:max_chars] + "\n…[truncated for Groq TPM]"


def _prepare_messages_for_groq(
    messages: List[BaseMessage], *, force_compress: bool = False
) -> List[BaseMessage]:
    """Shrink system prompt and tool payloads so Groq stays under ~12k TPM."""
    from orchestrator.prompts import FPL_AGENT_SYSTEM_PROMPT

    prepared: List[BaseMessage] = []
    for m in messages:
        if isinstance(m, SystemMessage):
            content = m.content if isinstance(m.content, str) else str(m.content or "")
            if force_compress or len(content) > 1500:
                prepared.append(SystemMessage(content=FPL_AGENT_SYSTEM_PROMPT))
            else:
                prepared.append(m)
        elif isinstance(m, ToolMessage) and force_compress:
            content = m.content if isinstance(m.content, str) else str(m.content or "")
            prepared.append(
                ToolMessage(
                    content=_truncate_for_groq(content),
                    tool_call_id=m.tool_call_id,
                )
            )
        else:
            prepared.append(m)
    return prepared


_ARENA_SUBMIT_TOOLS = frozenset({"submit_transfers", "submit_team"})


def _unwrap_stored_tool_payload(stored: Any) -> Any:
    if isinstance(stored, dict) and "error" in stored:
        return stored
    if isinstance(stored, dict) and "result" in stored and len(stored) == 1:
        return stored["result"]
    return stored


def _tool_payload_failed(tool_name: str, payload: Any) -> bool:
    if not isinstance(payload, dict):
        return False
    if payload.get("error") or payload.get("validation_failed"):
        return True
    if tool_name == "submit_transfers":
        return not payload.get("transfer_submission_id")
    if tool_name == "submit_team":
        return not payload.get("team_submission_id")
    return False


def _tool_payload_succeeded(tool_name: str, payload: Any) -> bool:
    if not isinstance(payload, dict) or _tool_payload_failed(tool_name, payload):
        return False
    if tool_name == "submit_transfers":
        return bool(payload.get("transfer_submission_id"))
    if tool_name == "submit_team":
        return bool(payload.get("team_submission_id"))
    return True


def _last_tool_attempt(session: "AgentSession", tool_name: str) -> Optional[Dict[str, Any]]:
    for tc in reversed(session.tool_call_history):
        if tc.get("tool_name") == tool_name:
            return tc
    return None


def _arena_submit_max_retries() -> int:
    return max(1, int(Config.ARENA_SUBMIT_MAX_RETRIES))


def _count_submit_failures(session: "AgentSession", tool_name: str) -> int:
    count = 0
    for tc in session.tool_call_history:
        if tc.get("tool_name") != tool_name:
            continue
        payload = _unwrap_stored_tool_payload(tc.get("result"))
        if isinstance(payload, dict) and payload.get("error"):
            count += 1
        elif _tool_payload_failed(tool_name, payload):
            count += 1
    return count


def _last_submit_error(session: "AgentSession", tool_name: str) -> str:
    entry = _last_tool_attempt(session, tool_name)
    if not entry:
        return "No attempt recorded"
    payload = _unwrap_stored_tool_payload(entry.get("result"))
    if isinstance(payload, dict):
        if isinstance(payload.get("error"), str):
            return payload["error"][:500]
        if payload.get("error"):
            return str(payload["error"])[:500]
    return "Unknown error"


def _last_submit_failed(session: "AgentSession", tool_name: str) -> bool:
    entry = _last_tool_attempt(session, tool_name)
    if not entry:
        return False
    payload = _unwrap_stored_tool_payload(entry.get("result"))
    if isinstance(payload, dict) and payload.get("error"):
        return True
    return _tool_payload_failed(tool_name, payload)


def _arena_submit_retry_needed(session: "AgentSession") -> Optional[str]:
    """If a submit_* tool failed and retries remain, return its name for another attempt."""
    max_retries = _arena_submit_max_retries()
    for tool_name in ("submit_transfers", "submit_team"):
        if not _last_submit_failed(session, tool_name):
            continue
        if _count_submit_failures(session, tool_name) < max_retries:
            return tool_name
    return None


def _arena_unsaved_submits(session: "AgentSession") -> Dict[str, str]:
    """Tools that were attempted but never succeeded (with last error text)."""
    unsaved: Dict[str, str] = {}
    for tool_name in ("submit_transfers", "submit_team"):
        if not _last_tool_attempt(session, tool_name):
            continue
        if _tool_payload_succeeded(tool_name, _unwrap_stored_tool_payload(
            (_last_tool_attempt(session, tool_name) or {}).get("result")
        )):
            continue
        if _last_submit_failed(session, tool_name):
            unsaved[tool_name] = _last_submit_error(session, tool_name)
    return unsaved


def _arena_submit_retries_exhausted(session: "AgentSession") -> Dict[str, str]:
    """Submit tools that failed and hit the max retry limit."""
    max_retries = _arena_submit_max_retries()
    exhausted: Dict[str, str] = {}
    for tool_name, err in _arena_unsaved_submits(session).items():
        if _count_submit_failures(session, tool_name) >= max_retries:
            exhausted[tool_name] = err
    return exhausted


def _sync_arena_save_metadata(session: "AgentSession") -> None:
    status: Dict[str, Any] = {}
    for tool_name in ("submit_transfers", "submit_team"):
        if not _last_tool_attempt(session, tool_name):
            status[tool_name] = "not_attempted"
        elif _tool_payload_succeeded(
            tool_name,
            _unwrap_stored_tool_payload(
                (_last_tool_attempt(session, tool_name) or {}).get("result")
            ),
        ):
            status[tool_name] = "saved"
        elif _arena_submit_retries_exhausted(session).get(tool_name):
            status[tool_name] = "failed_exhausted"
        else:
            status[tool_name] = "failed_retrying"
    session.metadata["arena_save_status"] = status
    session.metadata["arena_unsaved"] = _arena_unsaved_submits(session)


def _arena_submit_label(tool_name: str) -> str:
    if tool_name == "submit_transfers":
        return "transfers"
    if tool_name == "submit_team":
        return "lineup / team selection"
    return tool_name


def _arena_submit_give_up_nudge(exhausted: Dict[str, str]) -> str:
    max_retries = _arena_submit_max_retries()
    lines = [
        f"Maximum retry attempts ({max_retries}) reached for arena save tool(s). "
        "Do not call those tools again this run.",
        "Reply in plain text only. Your reply MUST state clearly what was NOT saved, for example:",
    ]
    for tool_name, err in exhausted.items():
        label = _arena_submit_label(tool_name)
        snippet = (err or "unknown error").split("\n")[0][:200]
        lines.append(f"- {label}: NOT SAVED — {snippet}")
    lines.append(
        "You may still describe your recommended transfers and lineup, but label them as not persisted."
    )
    return "\n".join(lines)


def _arena_unsaved_notice_text(unsaved: Dict[str, str]) -> str:
    if not unsaved:
        return ""
    lines = ["=== ARENA SAVE STATUS (system) ==="]
    for tool_name, err in unsaved.items():
        label = _arena_submit_label(tool_name)
        snippet = (err or "unknown error").split("\n")[0][:300]
        lines.append(f"NOT SAVED — {label}: {snippet}")
    return "\n".join(lines)


def _append_unsaved_notice_to_response(
    response: BaseMessage, session: "AgentSession"
) -> BaseMessage:
    unsaved = _arena_unsaved_submits(session)
    notice = _arena_unsaved_notice_text(unsaved)
    if not notice:
        return response
    content = getattr(response, "content", None)
    if isinstance(content, list):
        content = " ".join(
            str(p.get("text", p)) for p in content
            if isinstance(p, dict) and "text" in p
        ) or (str(content[0]) if content else "")
    text = (content or "").strip()
    if notice in text:
        return response
    new_text = f"{text}\n\n{notice}" if text else notice
    if isinstance(response, AIMessage):
        return AIMessage(
            content=new_text,
            additional_kwargs=getattr(response, "additional_kwargs", {}) or {},
            response_metadata=getattr(response, "response_metadata", {}) or {},
            tool_calls=getattr(response, "tool_calls", None),
            id=getattr(response, "id", None),
        )
    return AIMessage(content=new_text)


def _format_tool_failure(tool_name: str, tool_args: Dict[str, Any], exc: BaseException) -> str:
    """Actionable tool error for the model (no stack traces)."""
    lines = [
        f"TOOL FAILED: {tool_name}",
        "Fix the arguments and call this tool again with corrected inputs.",
    ]
    validation_cls = None
    try:
        from pydantic import ValidationError as PydanticValidationError

        validation_cls = PydanticValidationError
    except ImportError:
        pass

    if validation_cls is not None and isinstance(exc, validation_cls):
        for err in exc.errors():
            loc = ".".join(str(x) for x in err.get("loc", ()))
            lines.append(f"- {loc}: {err.get('msg')}")
    elif "ValidationError" in type(exc).__name__:
        for line in str(exc).strip().splitlines():
            stripped = line.strip()
            if stripped and not stripped.startswith("Traceback"):
                lines.append(f"- {stripped}")
    else:
        lines.append(f"- {exc}")

    if tool_name == "submit_team" and isinstance(tool_args, dict):
        xi = tool_args.get("starting_xi") or []
        bench = tool_args.get("bench") or []
        lines.append(f"- starting_xi sent: {len(xi)} ids (must be 11): {xi}")
        lines.append(f"- bench sent: {len(bench)} ids (must be 4): {bench}")
        lines.append(
            "- starting_xi and bench must partition the 15-man squad; captain_id and vice_id must be in starting_xi."
        )
    elif tool_name == "submit_transfers" and isinstance(tool_args, dict):
        transfers = tool_args.get("transfers") or []
        lines.append(f"- transfers sent: {len(transfers)} move(s)")

    return "\n".join(lines)


def _format_tool_error_response(
    tool_name: str, tool_args: Dict[str, Any], payload: Dict[str, Any]
) -> str:
    err = payload.get("error") or "Validation failed"
    lines = [
        f"TOOL FAILED: {tool_name}",
        f"- {err}",
        "Fix the issue and call this tool again with corrected inputs.",
    ]
    if tool_name == "submit_team" and isinstance(tool_args, dict):
        xi = tool_args.get("starting_xi") or []
        bench = tool_args.get("bench") or []
        lines.append(f"- starting_xi sent: {len(xi)} ids (must be 11): {xi}")
        lines.append(f"- bench sent: {len(bench)} ids (must be 4): {bench}")
    return "\n".join(lines)


def _arena_submit_retry_nudge(session: "AgentSession", failed_tool: str) -> str:
    entry = _last_tool_attempt(session, failed_tool) or {}
    args = entry.get("args") if isinstance(entry.get("args"), dict) else {}
    if failed_tool == "submit_team":
        return (
            f"submit_team did not save. Read the tool error above, then call submit_team again with "
            f"exactly 11 starting_xi ids and 4 bench ids from the current 15-man squad "
            f"(llm_team_id={args.get('llm_team_id', '<team>')}, gw={args.get('gw', '<gw>')}). "
            f"Do not reply with a text-only summary until submit_team returns team_submission_id."
        )
    return (
        f"submit_transfers did not save. Read the tool error above, then call submit_transfers again "
        f"(llm_team_id={args.get('llm_team_id', '<team>')}, gw={args.get('gw', '<gw>')}). "
        f"Do not reply with a text-only summary until submit_transfers returns transfer_submission_id."
    )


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

    async def _llm_generate_with_retries(
        self,
        messages: List[BaseMessage],
        tools: Optional[List[BaseTool]],
        *,
        temperature: float = 0.7,
        label: str = "LLM",
    ) -> BaseMessage:
        max_attempts = _llm_retry_max_attempts()
        last_err: Optional[BaseException] = None
        cohere_sanitized = False
        groq_compressed = False
        provider = getattr(self.llm_adapter, "provider_name", "")
        if provider == "cohere" and tools:
            messages = _strip_tool_phase_human_messages(messages)
        if provider == "groq":
            messages = _prepare_messages_for_groq(messages)

        for attempt in range(max_attempts):
            try:
                return await self.llm_adapter.generate(
                    messages,
                    tools=tools,
                    temperature=temperature,
                )
            except Exception as inner:
                last_err = inner
                if (
                    provider == "cohere"
                    and tools
                    and not cohere_sanitized
                    and _is_invalid_tool_generation_error(inner)
                ):
                    cohere_sanitized = True
                    messages = _strip_tool_phase_human_messages(messages)
                    print(
                        "\n⚠️  Cohere INVALID_TOOL_GENERATION; stripping mid-loop user "
                        "messages and retrying once…"
                    )
                    continue
                if (
                    provider == "groq"
                    and not groq_compressed
                    and _is_token_rate_limit_error(inner)
                ):
                    groq_compressed = True
                    messages = _prepare_messages_for_groq(messages, force_compress=True)
                    print(
                        "\n⚠️  Groq TPM limit; compressing system prompt + tool results "
                        "and retrying once…"
                    )
                    continue
                if attempt >= max_attempts - 1 or not _is_transient_llm_error(inner):
                    raise inner
                wait_s = _llm_retry_wait_seconds(attempt, inner)
                print(
                    f"\n⚠️  {label}: {_llm_retry_reason(inner)}; waiting {wait_s:.0f}s "
                    f"then retrying ({attempt + 1}/{max_attempts})…"
                )
                await asyncio.sleep(wait_s)
        raise last_err if last_err else RuntimeError("LLM generate returned no response")
    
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
                response = await self._llm_generate_with_retries(
                    self.session.messages,
                    tools=tools,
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
                    response = await self._llm_generate_with_retries(
                        self.session.messages,
                        tools=None,
                        label="LLM (text-only fallback)",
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
                        safe_args = tool_args if isinstance(tool_args, dict) else {}
                        try:
                            # Execute tool - LangChain's ainvoke should handle async properly
                            tool_result = await tool_func.ainvoke(tool_args)
                            
                            # Double-check: if result is still a coroutine, await it
                            # This can happen if the tool wrapper doesn't properly handle async
                            import inspect
                            import json
                            
                            # Check multiple ways a coroutine might appear
                            if inspect.iscoroutine(tool_result):
                                print(f"⚠️  Warning: Tool result is a coroutine, awaiting...")
                                tool_result = await tool_result
                            elif hasattr(tool_result, '__await__'):
                                print(f"⚠️  Warning: Tool result has __await__, awaiting...")
                                tool_result = await tool_result

                            if (
                                tool_name in _ARENA_SUBMIT_TOOLS
                                and isinstance(tool_result, dict)
                                and _tool_payload_failed(tool_name, tool_result)
                            ):
                                result_content = _format_tool_error_response(
                                    tool_name, safe_args, tool_result
                                )
                                self.session.add_tool_call(
                                    tool_name, safe_args, {"error": result_content}
                                )
                                self.session.add_message(
                                    ToolMessage(
                                        content=result_content,
                                        tool_call_id=tool_call_id,
                                    )
                                )
                                print(f"\n❌ Tool '{tool_name}' returned an error (shown to model for retry)")
                                print(f"   Args: {safe_args}")
                                print(f"   {result_content[:300]}...")
                                continue
                            
                            # Record tool call (store as dict for serialization)
                            result_for_storage = tool_result if isinstance(tool_result, (str, dict, list)) else str(tool_result)
                            self.session.add_tool_call(tool_name, safe_args, {"result": result_for_storage})
                            
                            # Format tool result for Cohere
                            # The tool functions already return strings (JSON formatted)
                            if isinstance(tool_result, str):
                                result_content = tool_result
                            elif tool_result is None:
                                result_content = "No result returned"
                            else:
                                # If somehow we get a dict/list, convert to JSON string
                                try:
                                    result_content = json.dumps(tool_result, indent=2)
                                except (TypeError, ValueError) as e:
                                    # If it's still a coroutine somehow, convert to string
                                    if inspect.iscoroutine(tool_result) or hasattr(tool_result, '__await__'):
                                        result_content = f"Error: Tool returned a coroutine that couldn't be awaited. Type: {type(tool_result)}"
                                    else:
                                        result_content = f"Error formatting result: {str(e)}\nRaw result: {str(tool_result)}"
                            
                            if provider == "groq":
                                result_content = _truncate_for_groq(result_content)
                            # Add tool result to conversation
                            tool_msg = ToolMessage(
                                content=result_content,
                                tool_call_id=tool_call_id
                            )
                            self.session.add_message(tool_msg)
                            
                            # Debug: print tool result
                            print(f"\n🔧 Tool '{tool_name}' executed successfully")
                            print(f"   Args: {safe_args}")
                            result_preview = result_content[:200] if len(result_content) > 200 else result_content
                            print(f"   Result preview: {result_preview}...")
                        except Exception as e:
                            result_content = _format_tool_failure(
                                tool_name, safe_args, e
                            )
                            import traceback
                            print(f"\n❌ Tool '{tool_name}' error (shown to model for retry)")
                            print(f"   {result_content}")
                            print(traceback.format_exc())
                            self.session.add_tool_call(
                                tool_name,
                                safe_args,
                                {"error": result_content},
                            )
                            if provider == "groq":
                                result_content = _truncate_for_groq(result_content)
                            tool_msg = ToolMessage(
                                content=result_content,
                                tool_call_id=tool_call_id
                            )
                            self.session.add_message(tool_msg)

                retry_tool = _arena_submit_retry_needed(self.session)
                if retry_tool:
                    failures = _count_submit_failures(self.session, retry_tool)
                    print(
                        f"\n↻ Arena submit incomplete ({retry_tool}); "
                        f"retry {failures}/{_arena_submit_max_retries()}"
                    )
                    _inject_arena_guidance_on_tool_message(
                        self.session,
                        retry_tool,
                        _arena_submit_retry_nudge(self.session, retry_tool),
                    )
                else:
                    exhausted = _arena_submit_retries_exhausted(self.session)
                    if exhausted and not self.session.metadata.get(
                        "arena_give_up_nudge_sent"
                    ):
                        self.session.metadata["arena_give_up_nudge_sent"] = True
                        print(
                            f"\n⛔ Arena submit max retries reached: {', '.join(exhausted)}"
                        )
                        # One appended note on the last failed submit tool (Cohere-safe).
                        last_failed = (
                            "submit_team"
                            if "submit_team" in exhausted
                            else next(iter(exhausted))
                        )
                        _inject_arena_guidance_on_tool_message(
                            self.session,
                            last_failed,
                            _arena_submit_give_up_nudge(exhausted),
                        )
                _sync_arena_save_metadata(self.session)
                # Continue loop to let LLM process tool results (and retry after failures)
                continue
            else:
                retry_tool = _arena_submit_retry_needed(self.session)
                if retry_tool:
                    failures = _count_submit_failures(self.session, retry_tool)
                    print(
                        f"\n↻ Arena submit incomplete ({retry_tool}); "
                        f"retry {failures}/{_arena_submit_max_retries()} — asking model to retry."
                    )
                    self.session.add_message(
                        HumanMessage(
                            content=_arena_submit_retry_nudge(self.session, retry_tool)
                        )
                    )
                    _sync_arena_save_metadata(self.session)
                    continue
                exhausted = _arena_submit_retries_exhausted(self.session)
                if exhausted and not self.session.metadata.get("arena_give_up_nudge_sent"):
                    self.session.metadata["arena_give_up_nudge_sent"] = True
                    print(
                        f"\n⛔ Arena submit max retries reached: {', '.join(exhausted)} — requesting final summary."
                    )
                    self.session.add_message(
                        HumanMessage(content=_arena_submit_give_up_nudge(exhausted))
                    )
                    _sync_arena_save_metadata(self.session)
                    continue
                _sync_arena_save_metadata(self.session)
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
            if _arena_unsaved_submits(self.session):
                follow_up = HumanMessage(
                    content=(
                        "Reply in plain text only. Summarize your recommendations and "
                        "clearly state which arena saves (transfers / lineup) were NOT persisted."
                    )
                )
            else:
                follow_up = HumanMessage(
                    content=(
                        "You have all the data from the tools. Reply in 2-3 sentences only "
                        "with a short summary. Do not call any tools."
                    )
                )
            self.session.add_message(follow_up)
            response = await self._llm_generate_with_retries(
                self.session.messages,
                tools=None,
                label="LLM (summary)",
            )
            self.session.add_message(response)

        _sync_arena_save_metadata(self.session)
        response = _append_unsaved_notice_to_response(response, self.session)

        # Check guardrails after step
        should_stop, error = self.guardrail_enforcer.check_guardrails()

        return response, should_stop, error
    
    def get_session_summary(self) -> Dict[str, Any]:
        """Get a summary of the current session."""
        if not self.session:
            return {"error": "No active session"}
        
        session_summary = self.session.get_summary()
        run_summary = self.guardrail_enforcer.get_run_summary()
        
        arena_status = {}
        if self.session:
            arena_status = dict(self.session.metadata.get("arena_save_status") or {})
        return {
            **session_summary,
            "run_state": run_summary,
            "arena_save_status": arena_status,
        }
