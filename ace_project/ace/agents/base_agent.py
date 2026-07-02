"""
A.C.E Agent Interface
Every specialized agent (Research, Coding, Planning, Automation,
Notification, Vision, Security) will implement this contract so the
Core Orchestrator can route tasks to them uniformly.

This pass only defines the interface. Concrete agents are built in
later passes and plug in via Orchestrator.register_agent().
"""
from abc import ABC, abstractmethod
from dataclasses import dataclass
from enum import Enum
from typing import Optional


class AgentStatus(Enum):
    IDLE = "idle"
    RUNNING = "running"
    BLOCKED = "blocked"
    FAILED = "failed"
    DONE = "done"


@dataclass
class AgentResult:
    status: AgentStatus
    output: str
    metadata: Optional[dict] = None


class BaseAgent(ABC):
    """Abstract base class all A.C.E agents must implement."""

    name: str = "base"
    description: str = "Base agent -- override in subclasses."

    @abstractmethod
    def can_handle(self, task: str) -> bool:
        """Return True if this agent should handle the given task description."""
        raise NotImplementedError

    @abstractmethod
    def run(self, task: str, context: dict) -> AgentResult:
        """Execute the task and return a structured result."""
        raise NotImplementedError
