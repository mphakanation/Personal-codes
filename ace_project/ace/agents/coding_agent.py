"""
A.C.E Coding Agent
Generates code using the local LLM with a code-focused prompt. Can save
output to the workspace sandbox if the task names a file ("save as ..."
/ "save to ..."), but every write goes through SecurityAgent first --
this agent never touches the filesystem directly.
"""
import logging
import re

from ace.agents.base_agent import AgentResult, AgentStatus, BaseAgent
from ace.agents.security_agent import SecurityAgent
from ace.core.file_sandbox import SecurityViolation
from ace.core.llm_client import LLMClient, LLMConnectionError

logger = logging.getLogger("ace.agents.coding")

TRIGGER_PHRASES = (
    "write a script", "write code", "write a function", "implement ",
    "generate a function", "create a script", "fix this code", "debug this",
    "mql5", "expert advisor code", "python script",
)

SAVE_PATTERN = re.compile(r"save\s+(?:as|to)\s+([^\s,;]+)", re.IGNORECASE)

CODE_PROMPT = """You are a precise coding assistant. Produce working, well-commented code \
for the following request. Return ONLY the code in a single fenced code block -- no \
explanation before or after unless the request explicitly asks for one.

Request: {task}"""


class CodingAgent(BaseAgent):
    name = "coding"
    description = "Generates code via the local LLM, optionally saving it to the sandboxed workspace."

    def __init__(self, llm: LLMClient, security: SecurityAgent):
        self._llm = llm
        self._security = security

    def can_handle(self, task: str) -> bool:
        lowered = task.lower()
        return any(phrase in lowered for phrase in TRIGGER_PHRASES)

    def run(self, task: str, context: dict) -> AgentResult:
        try:
            raw = self._llm.chat_complete(
                [{"role": "user", "content": CODE_PROMPT.format(task=task)}]
            )
        except LLMConnectionError as e:
            return AgentResult(status=AgentStatus.FAILED, output=f"Coding Agent offline: {e}")

        code = _extract_code_block(raw)
        save_match = SAVE_PATTERN.search(task)

        if not save_match:
            return AgentResult(status=AgentStatus.DONE, output=raw, metadata={"saved_to": None})

        relative_path = save_match.group(1)
        try:
            path = self._security.write_workspace_file(relative_path, code)
        except SecurityViolation as e:
            return AgentResult(
                status=AgentStatus.BLOCKED,
                output=f"{raw}\n\n[Security Agent blocked the save: {e}]",
            )

        return AgentResult(
            status=AgentStatus.DONE,
            output=f"{raw}\n\n[Saved to workspace: {path}]",
            metadata={"saved_to": str(path)},
        )


def _extract_code_block(text: str) -> str:
    match = re.search(r"```[a-zA-Z0-9_+-]*\n(.*?)```", text, re.DOTALL)
    return match.group(1).strip() if match else text.strip()
