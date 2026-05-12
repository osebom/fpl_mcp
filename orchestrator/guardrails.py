"""Guardrail enforcement for agent runs."""

import time
from typing import List, Dict, Any, Optional
from dataclasses import dataclass, field


@dataclass
class GuardrailConfig:
    """Configuration for guardrails."""
    max_tool_calls_per_run: int = 20
    max_agent_steps: int = 10
    timeout_seconds: int = 120
    detect_repeated_calls: bool = True
    max_repeated_calls: int = 3


@dataclass
class RunState:
    """State tracking for a single agent run."""
    tool_calls: List[Dict[str, Any]] = field(default_factory=list)
    agent_steps: int = 0
    start_time: float = field(default_factory=time.time)
    repeated_calls: Dict[str, int] = field(default_factory=dict)
    
    def add_tool_call(self, tool_name: str, args: Dict[str, Any]) -> None:
        """Add a tool call to the history."""
        call_key = f"{tool_name}_{str(args)}"
        self.tool_calls.append({
            "tool_name": tool_name,
            "args": args,
            "timestamp": time.time()
        })
        
        if call_key in self.repeated_calls:
            self.repeated_calls[call_key] += 1
        else:
            self.repeated_calls[call_key] = 1
    
    def increment_step(self) -> None:
        """Increment the agent step counter."""
        self.agent_steps += 1
    
    def check_timeout(self, timeout_seconds: int) -> bool:
        """Check if the run has exceeded the timeout."""
        return (time.time() - self.start_time) > timeout_seconds
    
    def check_repeated_calls(self, max_repeated: int) -> Optional[str]:
        """Check for repeated identical tool calls."""
        for call_key, count in self.repeated_calls.items():
            if count >= max_repeated:
                return f"Repeated call detected: {call_key} ({count} times)"
        return None


class GuardrailEnforcer:
    """Enforces guardrails during agent runs."""
    
    def __init__(self, config: Optional[GuardrailConfig] = None):
        self.config = config or GuardrailConfig()
        self.run_state: Optional[RunState] = None
    
    def start_run(self) -> RunState:
        """Start a new run and return its state."""
        self.run_state = RunState()
        return self.run_state
    
    def check_guardrails(self) -> tuple[bool, Optional[str]]:
        """
        Check if guardrails are violated.
        
        Returns:
            (is_violated, error_message)
        """
        if not self.run_state:
            return True, "No run state initialized"
        
        # Check tool call limit
        if len(self.run_state.tool_calls) >= self.config.max_tool_calls_per_run:
            return True, f"Maximum tool calls ({self.config.max_tool_calls_per_run}) exceeded"
        
        # Check agent step limit
        if self.run_state.agent_steps >= self.config.max_agent_steps:
            return True, f"Maximum agent steps ({self.config.max_agent_steps}) exceeded"
        
        # Check timeout
        if self.run_state.check_timeout(self.config.timeout_seconds):
            return True, f"Timeout ({self.config.timeout_seconds}s) exceeded"
        
        # Check repeated calls
        if self.config.detect_repeated_calls:
            repeated_error = self.run_state.check_repeated_calls(self.config.max_repeated_calls)
            if repeated_error:
                return True, repeated_error
        
        return False, None
    
    def record_tool_call(self, tool_name: str, args: Dict[str, Any]) -> tuple[bool, Optional[str]]:
        """
        Record a tool call and check guardrails.
        
        Returns:
            (should_stop, error_message)
        """
        if not self.run_state:
            return True, "No run state initialized"
        
        self.run_state.add_tool_call(tool_name, args)
        return self.check_guardrails()
    
    def record_step(self) -> tuple[bool, Optional[str]]:
        """
        Record an agent step and check guardrails.
        
        Returns:
            (should_stop, error_message)
        """
        if not self.run_state:
            return True, "No run state initialized"
        
        self.run_state.increment_step()
        return self.check_guardrails()
    
    def get_run_summary(self) -> Dict[str, Any]:
        """Get a summary of the current run."""
        if not self.run_state:
            return {"error": "No run state"}
        
        elapsed = time.time() - self.run_state.start_time
        return {
            "tool_calls_count": len(self.run_state.tool_calls),
            "agent_steps": self.run_state.agent_steps,
            "elapsed_seconds": elapsed,
            "repeated_calls": dict(self.run_state.repeated_calls)
        }
