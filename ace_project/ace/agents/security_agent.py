"""
A.C.E Security Agent
Two roles in one: (1) a routable agent that reviews code/text for obvious
risk when asked directly, and (2) the gatekeeper other agents call through
before touching the filesystem. Every file write from any agent goes
through write_workspace_file() here -- enforced once, shared everywhere.
"""
import logging
from pathlib import Path
from typing import Optional

from ace.agents.base_agent import AgentResult, AgentStatus, BaseAgent
from ace.core.file_sandbox import FileSandbox, SecurityViolation
from ace.core.llm_client import LLMClient, LLMConnectionError

logger = logging.getLogger("ace.agents.security")

TRIGGER_PHRASES = ("is this safe", "security check", "review this for safety", "is this code safe")

# Coarse, intentionally simple pattern checks -- not a substitute for real static
# analysis. Good enough to catch obviously destructive content before it's saved
# to disk or typed by the Automation Agent.
DANGEROUS_PATTERNS = (
    "rm -rf", "format c:", "del /f /s /q", ":(){ :|:& };:",
    "os.system(", "subprocess.call(", "shell=True", "eval(", "exec(",
)

# Hotkeys that close windows, lock the session, or trigger system-level dialogs --
# blocked outright from any automation plan rather than left to a confirmation
# prompt, since a misfire (e.g. closing a live trading platform) is irreversible.
DANGEROUS_HOTKEYS = (
    frozenset({"alt", "f4"}),
    frozenset({"ctrl", "alt", "delete"}),
    frozenset({"ctrl", "alt", "del"}),
    frozenset({"win", "l"}),
    frozenset({"windows", "l"}),
)

REVIEW_PROMPT = """Review the following for obvious security or safety risk (destructive \
commands, credential leaks, unsafe eval/exec, etc.). Be concise: either "No obvious issues" \
or a short list of specific concerns.

Content:
{content}"""


class SecurityAgent(BaseAgent):
    name = "security"
    description = "Reviews content for risk on request; enforces sandboxed file writes for every agent."

    def __init__(self, llm: LLMClient, sandbox: FileSandbox):
        self._llm = llm
        self._sandbox = sandbox

    def can_handle(self, task: str) -> bool:
        lowered = task.lower()
        return any(phrase in lowered for phrase in TRIGGER_PHRASES)

    def run(self, task: str, context: dict) -> AgentResult:
        try:
            review = self._llm.chat_complete(
                [{"role": "user", "content": REVIEW_PROMPT.format(content=task)}]
            )
        except LLMConnectionError as e:
            return AgentResult(status=AgentStatus.FAILED, output=f"Security Agent offline: {e}")
        return AgentResult(status=AgentStatus.DONE, output=review)

    # --- shared enforcement, called directly by other agents (not via routing) ---

    def contains_dangerous_pattern(self, text: str) -> Optional[str]:
        """Returns the matched pattern if text contains a known-dangerous pattern, else None."""
        for pattern in DANGEROUS_PATTERNS:
            if pattern in text:
                return pattern
        return None

    def is_dangerous_hotkey(self, keys: list) -> bool:
        """Returns True if a key combination matches a blocked hotkey (e.g. alt+f4)."""
        normalized = frozenset(k.strip().lower() for k in keys)
        return normalized in DANGEROUS_HOTKEYS

    def write_workspace_file(self, relative_path: str, content: str) -> Path:
        """The single choke point every agent must use to write files.
        Raises SecurityViolation if the path escapes the sandbox or the
        content matches a known-dangerous pattern."""
        pattern = self.contains_dangerous_pattern(content)
        if pattern:
            logger.warning(
                "Blocked write containing dangerous pattern '%s' in %s", pattern, relative_path
            )
            raise SecurityViolation(
                f"Content contains a flagged pattern ('{pattern}') and was not saved."
            )
        return self._sandbox.write_text(relative_path, content)
