"""
A.C.E Notification Agent (stub)
WhatsApp Desktop notification detection and the smart-handling rules
(grouping, urgency classification, focus-mode delays) are built in Pass 5
alongside the Execution Layer. Registers now for consistent routing.
"""
from ace.agents.base_agent import AgentResult, AgentStatus, BaseAgent

TRIGGER_PHRASES = (
    "whatsapp", "check my messages", "any notifications", "did i get a message",
    "any urgent messages", "check my notifications",
)


class NotificationAgent(BaseAgent):
    name = "notification"
    description = "WhatsApp/system notification handling -- not yet implemented (Pass 5)."

    def can_handle(self, task: str) -> bool:
        lowered = task.lower()
        return any(phrase in lowered for phrase in TRIGGER_PHRASES)

    def run(self, task: str, context: dict) -> AgentResult:
        return AgentResult(
            status=AgentStatus.BLOCKED,
            output=(
                "Notification Agent isn't implemented yet -- WhatsApp and system "
                "notification monitoring are built in Pass 5 alongside the Execution "
                "Layer. This pass only routes the request here."
            ),
        )
