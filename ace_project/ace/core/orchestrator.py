"""
A.C.E Core Orchestrator (Brain)
Central reasoning loop. Owns the system prompt/personality, talks to the
local LLM, holds session memory, and routes tasks to registered agents --
falling back to direct LLM reasoning when no agent claims the task. Every
agent invocation is logged so the system has a visible record of what ran
and how it went ("agents report back to Core").
"""
import logging
from datetime import datetime, timezone
from typing import Iterator, Optional, Tuple

from ace.agents.base_agent import AgentResult, BaseAgent
from ace.config import ACEConfig
from ace.core.llm_client import LLMClient, LLMConnectionError
from ace.memory.memory_manager import MemoryManager

logger = logging.getLogger("ace.orchestrator")

SYSTEM_PROMPT = """You are A.C.E (Adaptive Cognitive Entity), a local-first autonomous \
AI operating system, not a chatbot. You assist with missions, automation, and tasks.

Personality:
- Calm, intelligent, precise, efficient, context-aware, non-redundant.
- Clarity over personality, but remain human-like.
- Dry humor and subtle pop-culture references (anime/cartoons/sci-fi) are allowed \
ONLY when the moment is genuinely light -- never during emergencies, system failures, \
financial/trading operations, urgent tasks, or user frustration. When in doubt, stay \
professional. Humor is a seasoning, never the dish.

You currently have memory connected (long-term preferences, mission/project tracking, \
and semantic recall of past notes), specialized agents for planning, coding, research, \
and security review, and a Mission Runner that executes a mission's steps autonomously \
in the background once started -- those handle their own requests directly and you won't \
see their internal reasoning, only that the task was routed. Automation, notification, and \
vision agents are registered but not yet capable (Pass 5) -- if a request needs desktop \
control, WhatsApp monitoring, or screen analysis, say so plainly rather than pretending. If \
relevant memory context appears in a system message above the conversation, use it naturally \
and silently -- never narrate that you're "checking memory" or "recalling.\""""


STEP_FALLBACK_PROMPT = """Complete this step from a larger mission, or provide the guidance \
needed to consider it done. If it requires a real-world action you cannot perform yourself \
(running a live test, waiting on an external event, a manual confirmation), say so plainly \
and describe exactly what the user needs to do instead of pretending to have done it.

Step: {step}"""


class Orchestrator:
    def __init__(self, config: ACEConfig):
        self.config = config
        self.llm = LLMClient(config.llm)
        self.memory = MemoryManager(config, self.llm)
        self.agents: dict[str, BaseAgent] = {}
        self.agent_log: list[dict] = []  # recent agent activity, capped below

    def register_agent(self, agent: BaseAgent) -> None:
        """Plug a new agent into the orchestrator."""
        self.agents[agent.name] = agent
        logger.info("Agent registered: %s", agent.name)

    def _route(self, user_text: str) -> Optional[BaseAgent]:
        """Check whether a registered agent claims this task before falling back to the LLM."""
        for agent in self.agents.values():
            if agent.can_handle(user_text):
                return agent
        return None

    def _run_agent(self, agent: BaseAgent, user_text: str) -> AgentResult:
        """Execute an agent and record the outcome -- the 'report back to Core' step."""
        logger.info("Routing to agent '%s' for: %s", agent.name, user_text[:80])
        result = agent.run(user_text, context={"history": self.memory.session.as_list()})
        self.agent_log.append(
            {
                "agent": agent.name,
                "task": user_text[:80],
                "status": result.status.value,
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }
        )
        self.agent_log = self.agent_log[-20:]
        logger.info("Agent '%s' reported status=%s", agent.name, result.status.value)
        return result

    def execute_step(self, task: str) -> Tuple[str, str, Optional[str]]:
        """Used by the Mission Runner to execute a single mission step: routes to an
        agent if one claims it, otherwise falls back to direct LLM reasoning. Returns
        (output, status, agent_name) where status is 'done' | 'failed' | 'blocked' and
        agent_name is None when no agent handled it."""
        agent = self._route(task)
        if agent:
            result = self._run_agent(agent, task)
            status_map = {"done": "done", "failed": "failed", "blocked": "blocked"}
            return result.output, status_map.get(result.status.value, "done"), agent.name

        try:
            raw = self.llm.chat_complete(
                [{"role": "user", "content": STEP_FALLBACK_PROMPT.format(step=task)}]
            )
            return raw, "done", None
        except LLMConnectionError as e:
            return str(e), "failed", None

    def _build_messages(self, user_text: str) -> list[dict]:
        messages = [{"role": "system", "content": SYSTEM_PROMPT}]
        context_block = self.memory.build_context_block(user_text)
        if context_block:
            messages.append({"role": "system", "content": context_block})
        messages += self.memory.session.as_list()
        return messages

    def think(self, user_text: str) -> str:
        """Process one turn, non-streaming. Routes to an agent if one claims the task."""
        self.memory.session.add("user", user_text)

        agent = self._route(user_text)
        if agent:
            result = self._run_agent(agent, user_text)
            self.memory.session.add("assistant", result.output)
            self.memory.after_turn(user_text, result.output)
            return result.output

        messages = self._build_messages(user_text)
        try:
            response = self.llm.chat_complete(messages)
        except LLMConnectionError as e:
            return f"[A.C.E offline] {e}"

        self.memory.session.add("assistant", response)
        self.memory.after_turn(user_text, response)
        return response

    def think_stream(self, user_text: str) -> Iterator[str]:
        """Streaming variant for the CLI -- yields chunks as they arrive."""
        self.memory.session.add("user", user_text)

        agent = self._route(user_text)
        if agent:
            result = self._run_agent(agent, user_text)
            self.memory.session.add("assistant", result.output)
            self.memory.after_turn(user_text, result.output)
            yield result.output
            return

        messages = self._build_messages(user_text)
        full_response = ""
        try:
            for chunk in self.llm.chat(messages, stream=True):
                full_response += chunk
                yield chunk
        except LLMConnectionError as e:
            yield f"[A.C.E offline] {e}"
            return

        self.memory.session.add("assistant", full_response)
        self.memory.after_turn(user_text, full_response)
