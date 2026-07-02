"""
A.C.E Automation Agent
Controls applications, keyboard, and mouse via ace.core.desktop_controller.
This is the highest-stakes capability in A.C.E -- a misfire is physically
irreversible and, on a machine running live trading platforms, potentially
costly. So it never executes on first ask: run() only PROPOSES a plan and
returns it for review. Nothing happens on the real desktop until the user
explicitly runs `execute automation <plan_id>`, which calls execute_plan()
directly -- that command deliberately bypasses normal LLM routing.

Safety layers, in order:
  1. The LLM is only allowed to plan from a fixed action vocabulary --
     it cannot invent new capabilities.
  2. Blind mouse clicks are stripped unless the user's own request named
     exact pixel coordinates -- the agent cannot see the screen (that's
     Vision Agent territory, not yet implemented), so guessing where to
     click would be a real hazard, not a convenience.
  3. A short denylist of destructive hotkeys (Alt+F4, Ctrl+Alt+Delete,
     Win+L) is stripped from every plan outright.
  4. Typed text is run through SecurityAgent's dangerous-pattern check.
  5. Nothing executes without the explicit confirmation command.
  6. pyautogui's FAILSAFE stays on underneath all of this -- mouse to a
     screen corner aborts immediately, no matter what's running.
"""
import json
import logging
import re
import uuid
from datetime import datetime, timezone
from typing import Tuple

from ace.agents.base_agent import AgentResult, AgentStatus, BaseAgent
from ace.agents.security_agent import SecurityAgent
from ace.core import desktop_controller as desktop
from ace.core.llm_client import LLMClient, LLMConnectionError

logger = logging.getLogger("ace.agents.automation")

TRIGGER_PHRASES = (
    "open the app", "open application", "open notepad", "launch ",
    "click on", "type into", "press the", "automate my", "automate this",
    "control my desktop", "run this on my computer",
)

MAX_ACTIONS = 10
MAX_TYPED_CHARS = 500

ALLOWED_ACTIONS = (
    "open_app", "focus_window", "type", "press_key", "hotkey", "click", "wait"
)

PLAN_PROMPT = """Convert this desktop automation request into a JSON array of discrete \
actions. Use ONLY these action shapes, nothing else:
  {{"action": "open_app", "target": "<app name or path>"}}
  {{"action": "focus_window", "target": "<window title substring>"}}
  {{"action": "type", "text": "<text to type into whatever window is focused>"}}
  {{"action": "press_key", "key": "<single key name, e.g. enter, tab, esc>"}}
  {{"action": "hotkey", "keys": ["ctrl", "s"]}}
  {{"action": "click", "x": <int>, "y": <int>}}
  {{"action": "wait", "seconds": <number>}}

Only include a "click" action if the request itself states exact pixel coordinates --
never invent coordinates. Keep the plan to the minimum steps needed (max 10).
Respond with ONLY a raw JSON array, no markdown, no explanation.

Request: {task}"""

_COORD_PATTERN = re.compile(r"\d+\s*,\s*\d+")


class AutomationAgent(BaseAgent):
    name = "automation"
    description = "Controls apps/keyboard/mouse. Always proposes a plan first -- nothing runs without explicit confirmation."

    def __init__(self, llm: LLMClient, security: SecurityAgent):
        self._llm = llm
        self._security = security
        self._pending: dict = {}  # plan_id -> {"task": str, "actions": list, "created_at": str}

    def can_handle(self, task: str) -> bool:
        lowered = task.lower()
        return any(phrase in lowered for phrase in TRIGGER_PHRASES)

    def run(self, task: str, context: dict) -> AgentResult:
        try:
            raw = self._llm.chat_complete([{"role": "user", "content": PLAN_PROMPT.format(task=task)}])
        except LLMConnectionError as e:
            return AgentResult(status=AgentStatus.FAILED, output=f"Automation Agent offline: {e}")

        try:
            actions = json.loads(_strip_fences(raw))
            if not isinstance(actions, list):
                raise ValueError("plan is not a list")
        except (json.JSONDecodeError, ValueError):
            return AgentResult(
                status=AgentStatus.FAILED,
                output=f"Automation Agent could not parse a plan. Raw model output:\n{raw}",
            )

        actions, warnings = self._validate(actions, original_task=task)
        if not actions:
            return AgentResult(
                status=AgentStatus.BLOCKED,
                output="No safe actions remained after validation.\n" + "\n".join(warnings),
            )

        plan_id = uuid.uuid4().hex[:6]
        self._pending[plan_id] = {
            "task": task,
            "actions": actions,
            "created_at": datetime.now(timezone.utc).isoformat(),
        }

        rendered = "\n".join(f"  {i + 1}. {_describe(a)}" for i, a in enumerate(actions))
        warning_block = ("\n\nNote:\n" + "\n".join(f"  - {w}" for w in warnings)) if warnings else ""
        output = (
            f"Proposed plan [{plan_id}] (not yet executed):\n{rendered}{warning_block}\n\n"
            f"Nothing has happened on your desktop. Run 'execute automation {plan_id}' to "
            f"run it for real, or ignore this to cancel."
        )
        return AgentResult(status=AgentStatus.BLOCKED, output=output, metadata={"plan_id": plan_id})

    def execute_plan(self, plan_id: str) -> AgentResult:
        """Runs a previously proposed plan for real. Called directly by the CLI's
        'execute automation <id>' command -- deliberately not reachable through
        normal chat routing, so an LLM response can never trigger execution itself."""
        plan = self._pending.pop(plan_id, None)
        if plan is None:
            return AgentResult(status=AgentStatus.FAILED, output=f"No pending plan with id '{plan_id}'.")

        if not desktop.is_available():
            return AgentResult(
                status=AgentStatus.FAILED,
                output=(
                    "Desktop control unavailable on this machine -- no display/desktop session "
                    "detected. This plan needs to run on a real Windows desktop session."
                ),
            )

        log = []
        for i, action in enumerate(plan["actions"]):
            try:
                _execute_one(action)
                log.append(f"  {i + 1}. OK -- {_describe(action)}")
            except desktop.DesktopControlError as e:
                log.append(f"  {i + 1}. FAILED -- {_describe(action)} ({e})")
                return AgentResult(
                    status=AgentStatus.FAILED,
                    output=f"Stopped at step {i + 1}:\n" + "\n".join(log),
                )

        return AgentResult(status=AgentStatus.DONE, output=f"Plan [{plan_id}] complete:\n" + "\n".join(log))

    def _validate(self, actions: list, original_task: str) -> Tuple[list, list]:
        """Filters a raw LLM-generated plan down to what's safe to even propose."""
        warnings = []
        has_explicit_coords = bool(_COORD_PATTERN.search(original_task))
        safe_actions = []

        for action in actions[:MAX_ACTIONS]:
            if not isinstance(action, dict) or action.get("action") not in ALLOWED_ACTIONS:
                warnings.append(f"Dropped an action outside the allowed vocabulary: {action}")
                continue

            kind = action["action"]

            if kind == "click" and not has_explicit_coords:
                warnings.append(
                    "Dropped a 'click' action -- A.C.E can't see the screen yet (no Vision "
                    "Agent), so it won't guess pixel coordinates. State exact coordinates if "
                    "you need this."
                )
                continue

            if kind == "hotkey":
                keys = action.get("keys", [])
                if self._security.is_dangerous_hotkey(keys):
                    warnings.append(f"Dropped a blocked hotkey: {'+'.join(keys)}")
                    continue

            if kind == "type":
                text = str(action.get("text", ""))
                pattern = self._security.contains_dangerous_pattern(text)
                if pattern:
                    warnings.append(f"Dropped a 'type' action containing a flagged pattern ('{pattern}').")
                    continue
                if len(text) > MAX_TYPED_CHARS:
                    action["text"] = text[:MAX_TYPED_CHARS]
                    warnings.append(f"Truncated typed text to {MAX_TYPED_CHARS} characters.")

            safe_actions.append(action)

        if len(actions) > MAX_ACTIONS:
            warnings.append(f"Plan had more than {MAX_ACTIONS} steps -- truncated.")

        return safe_actions, warnings


def _execute_one(action: dict) -> None:
    kind = action["action"]
    if kind == "open_app":
        desktop.open_application(action["target"])
    elif kind == "focus_window":
        if not desktop.focus_window(action["target"]):
            raise desktop.DesktopControlError(f"No window matching '{action['target']}' found.")
    elif kind == "type":
        desktop.type_text(action["text"])
    elif kind == "press_key":
        desktop.press_key(action["key"])
    elif kind == "hotkey":
        desktop.hotkey(*action["keys"])
    elif kind == "click":
        desktop.click(action["x"], action["y"])
    elif kind == "wait":
        desktop.wait(float(action.get("seconds", 1)))
    else:
        raise desktop.DesktopControlError(f"Unknown action type: {kind}")


def _describe(action: dict) -> str:
    kind = action.get("action", "?")
    if kind == "open_app":
        return f"open_app: {action.get('target')}"
    if kind == "focus_window":
        return f"focus_window: {action.get('target')}"
    if kind == "type":
        return f"type: {action.get('text', '')[:60]!r}"
    if kind == "press_key":
        return f"press_key: {action.get('key')}"
    if kind == "hotkey":
        return f"hotkey: {'+'.join(action.get('keys', []))}"
    if kind == "click":
        return f"click: ({action.get('x')}, {action.get('y')})"
    if kind == "wait":
        return f"wait: {action.get('seconds')}s"
    return str(action)


def _strip_fences(raw: str) -> str:
    raw = raw.strip()
    for fence in ("```json", "```"):
        if raw.startswith(fence):
            raw = raw[len(fence):]
    if raw.endswith("```"):
        raw = raw[: -len("```")]
    return raw.strip()
