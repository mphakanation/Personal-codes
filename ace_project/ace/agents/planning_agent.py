"""
A.C.E Planning Agent
Breaks a task into ordered steps and tracks it as a mission in
ProjectMemory (built in Pass 2). The full Mission System -- automatic
agent assignment per step, autonomous execution, resume-after-interruption
-- is Pass 4; this agent does the breakdown and durable tracking it will
run on.
"""
import json
import logging

from ace.agents.base_agent import AgentResult, AgentStatus, BaseAgent
from ace.core.llm_client import LLMClient, LLMConnectionError
from ace.memory.project_memory import ProjectMemory

logger = logging.getLogger("ace.agents.planning")

TRIGGER_PHRASES = (
    "plan ", "break down", "breakdown", "new mission", "create a mission",
    "steps for", "steps to", "how should i approach", "outline a plan",
)

PLANNING_PROMPT = """Break the following task into a short ordered list of concrete steps \
(4-8 steps, each one line, no sub-bullets). Also produce a short title (under 8 words).
Respond with ONLY raw JSON, no markdown, in this exact shape:
{{"title": "...", "steps": ["...", "...", "..."]}}

Task: {task}"""


class PlanningAgent(BaseAgent):
    name = "planning"
    description = "Breaks tasks into ordered steps and tracks them as missions."

    def __init__(self, llm: LLMClient, project_memory: ProjectMemory):
        self._llm = llm
        self._project = project_memory

    def can_handle(self, task: str) -> bool:
        lowered = task.lower()
        return any(phrase in lowered for phrase in TRIGGER_PHRASES)

    def run(self, task: str, context: dict) -> AgentResult:
        prompt = PLANNING_PROMPT.format(task=task)
        try:
            raw = self._llm.chat_complete([{"role": "user", "content": prompt}])
        except LLMConnectionError as e:
            return AgentResult(status=AgentStatus.FAILED, output=f"Planning Agent offline: {e}")

        cleaned = _strip_fences(raw)
        try:
            data = json.loads(cleaned)
            title = str(data["title"]).strip()
            steps = [str(s).strip() for s in data["steps"] if str(s).strip()]
            if not steps:
                raise ValueError("empty steps")
        except (json.JSONDecodeError, KeyError, ValueError):
            return AgentResult(
                status=AgentStatus.FAILED,
                output=f"Planning Agent could not parse a step breakdown. Raw model output:\n{raw}",
            )

        mission_id = self._project.create_mission(title, description=task)
        self._project.add_steps(mission_id, steps)
        self._project.log_event(mission_id, f"Mission planned with {len(steps)} steps.")

        formatted_steps = "\n".join(f"{i + 1}. {s}" for i, s in enumerate(steps))
        output = (
            f"Mission [{mission_id}] created: {title}\n\n{formatted_steps}\n\n"
            f"Run it with: run mission {mission_id}"
        )
        return AgentResult(
            status=AgentStatus.DONE,
            output=output,
            metadata={"mission_id": mission_id, "steps": steps},
        )


def _strip_fences(raw: str) -> str:
    raw = raw.strip()
    for fence in ("```json", "```"):
        if raw.startswith(fence):
            raw = raw[len(fence):]
    if raw.endswith("```"):
        raw = raw[: -len("```")]
    return raw.strip()
