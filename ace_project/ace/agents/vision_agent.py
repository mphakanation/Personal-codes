"""
A.C.E Vision Agent (stub)
Screen capture and image analysis are optional per the original spec and
are built alongside the Execution Layer in Pass 5. Registers now for
consistent routing.
"""
from ace.agents.base_agent import AgentResult, AgentStatus, BaseAgent

TRIGGER_PHRASES = (
    "screenshot", "what's on my screen", "look at this image",
    "analyze this screen", "what do you see on screen",
)


class VisionAgent(BaseAgent):
    name = "vision"
    description = "Screen/image analysis -- not yet implemented (Pass 5, optional per spec)."

    def can_handle(self, task: str) -> bool:
        lowered = task.lower()
        return any(phrase in lowered for phrase in TRIGGER_PHRASES)

    def run(self, task: str, context: dict) -> AgentResult:
        return AgentResult(
            status=AgentStatus.BLOCKED,
            output=(
                "Vision Agent isn't implemented yet -- screen capture and image "
                "analysis are built in Pass 5. This pass only routes the request here."
            ),
        )
