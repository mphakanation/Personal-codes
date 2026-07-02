"""
A.C.E Research Agent
Gathers and synthesizes information from two local sources: semantic memory
(past notes you've saved) and files inside the workspace sandbox. No
external web access yet -- per the spec, external APIs are for data only,
not intelligence, and that integration is scoped to a later pass.
"""
import logging
from typing import Optional, Tuple

from ace.agents.base_agent import AgentResult, AgentStatus, BaseAgent
from ace.core.file_sandbox import FileSandbox, SecurityViolation
from ace.core.llm_client import LLMClient, LLMConnectionError
from ace.memory.semantic_memory import SemanticMemory

logger = logging.getLogger("ace.agents.research")

TRIGGER_PHRASES = (
    "research ", "look into", "find information about", "summarize file",
    "read file", "what do we know about", "look up",
)

SYNTHESIS_PROMPT = """Answer the request using the supporting material below. If the \
material doesn't cover it, say so plainly rather than guessing.

Request: {task}

Supporting material:
{material}"""


class ResearchAgent(BaseAgent):
    name = "research"
    description = "Gathers and synthesizes information from semantic memory and workspace files."

    def __init__(self, llm: LLMClient, semantic_memory: SemanticMemory, sandbox: FileSandbox):
        self._llm = llm
        self._semantic = semantic_memory
        self._sandbox = sandbox

    def can_handle(self, task: str) -> bool:
        lowered = task.lower()
        return any(phrase in lowered for phrase in TRIGGER_PHRASES)

    def run(self, task: str, context: dict) -> AgentResult:
        material_parts = []

        file_content, file_note = self._maybe_read_file(task)
        if file_content:
            material_parts.append(f"[workspace file]\n{file_content}")
        elif file_note:
            material_parts.append(file_note)

        related = self._semantic.search(task, top_k=5)
        if related:
            material_parts.append(
                "[past notes]\n" + "\n".join(f"- {r['content']}" for r in related)
            )

        material = "\n\n".join(material_parts) if material_parts else "(no supporting material found)"
        prompt = SYNTHESIS_PROMPT.format(task=task, material=material)

        try:
            answer = self._llm.chat_complete([{"role": "user", "content": prompt}])
        except LLMConnectionError as e:
            return AgentResult(status=AgentStatus.FAILED, output=f"Research Agent offline: {e}")

        return AgentResult(
            status=AgentStatus.DONE, output=answer, metadata={"sources_used": len(material_parts)}
        )

    def _maybe_read_file(self, task: str) -> Tuple[Optional[str], Optional[str]]:
        """Look for 'file <relative_path>' in the task and try to read it from the workspace."""
        lowered = task.lower()
        marker = "file "
        if marker not in lowered:
            return None, None
        start = lowered.index(marker) + len(marker)
        candidate = task[start:].split()[0].strip(":,") if task[start:].split() else ""
        if not candidate:
            return None, None
        try:
            return self._sandbox.read_text(candidate), None
        except FileNotFoundError:
            return None, f"(requested file '{candidate}' was not found in the workspace)"
        except SecurityViolation as e:
            return None, f"(blocked: {e})"
