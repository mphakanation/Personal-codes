"""
A.C.E Mission Runner
Executes a mission's pending steps in the background: each step is handed
to Orchestrator.execute_step(), which routes it to whichever agent claims
it (same routing used for direct chat) or falls back to direct LLM
reasoning. Status is persisted after every single step, so if the process
dies mid-mission, the next startup's reset_interrupted_steps() puts any
step stuck at 'running' back to 'pending' and execution resumes exactly
where it left off -- nothing is re-run, nothing is lost.
"""
import logging
import threading
from typing import TYPE_CHECKING

logger = logging.getLogger("ace.missions.runner")

if TYPE_CHECKING:
    from ace.core.orchestrator import Orchestrator

# Background announcements share this lock with the CLI's input prompt so a
# step completing mid-conversation doesn't garble whatever's on screen. This
# is a terminal-MVP-level concession -- a proper async UI is a Pass 5 concern.
_print_lock = threading.Lock()


class MissionRunner:
    def __init__(self, orchestrator: "Orchestrator"):
        self._orchestrator = orchestrator
        self._project = orchestrator.memory.project
        self._active: dict = {}   # mission_id -> Thread
        self._ws_server = None    # set by integrate_ws() after WS server is created

    def integrate_ws(self, ws_server) -> None:
        """Wire in the WebSocket server so mission events reach the dashboard."""
        self._ws_server = ws_server

    def _push(self, text: str, event_type: str = "mission") -> None:
        if self._ws_server:
            self._ws_server.broadcast_event_sync({
                "id":   str(__import__('time').time_ns()),
                "time": __import__('datetime').datetime.now().strftime("%H:%M"),
                "text": text,
                "type": event_type,
            })

    def is_running(self, mission_id: str) -> bool:
        thread = self._active.get(mission_id)
        return thread is not None and thread.is_alive()

    def start(self, mission_id: str) -> bool:
        """Launch background execution of a mission's remaining steps.
        Returns False if it's already running (no duplicate threads).
        Retries any previously failed steps -- starting/resuming a mission
        always means 'attempt whatever isn't done yet'."""
        if self.is_running(mission_id):
            return False
        retried = self._project.retry_failed_steps(mission_id)
        if retried:
            logger.info("Retrying %d previously failed step(s) for mission %s", retried, mission_id)
        thread = threading.Thread(target=self._execute, args=(mission_id,), daemon=True)
        self._active[mission_id] = thread
        thread.start()
        return True

    def _announce(self, message: str) -> None:
        with _print_lock:
            print(f"\n{message}\nyou> ", end="", flush=True)
        self._push(message)

    def _execute(self, mission_id: str) -> None:
        mission = self._project.get_mission(mission_id)
        if not mission:
            logger.warning("MissionRunner: mission %s not found", mission_id)
            return

        self._project.update_mission(mission_id, status="in_progress")
        self._announce(f"[mission {mission_id}] starting: {mission['title']}")

        while True:
            step = self._project.get_next_pending_step(mission_id)
            if step is None:
                break

            self._project.update_step(step["id"], status="running")
            output, status, agent_name = self._orchestrator.execute_step(step["description"])
            self._project.update_step(
                step["id"], status=status, agent_name=agent_name, result_summary=output[:500]
            )

            progress = self._project.compute_progress(mission_id)
            self._project.update_mission(mission_id, progress=progress)

            total = len(self._project.get_steps(mission_id))
            self._announce(
                f"[mission {mission_id}] step {step['step_index'] + 1}/{total} "
                f"{status}: {step['description'][:60]}"
            )

            if status == "failed":
                self._announce(
                    f"[mission {mission_id}] stopped on a failed step -- fix the issue "
                    f"(e.g. start Ollama) and run 'run mission {mission_id}' to resume."
                )
                return

        self._finalize(mission_id)

    def _finalize(self, mission_id: str) -> None:
        steps = self._project.get_steps(mission_id)
        if all(s["status"] == "done" for s in steps):
            self._project.update_mission(mission_id, status="completed", progress=100)
            self._announce(f"[mission {mission_id}] complete -- all {len(steps)} steps done.")
        elif any(s["status"] == "blocked" for s in steps):
            self._project.update_mission(mission_id, status="blocked")
            self._announce(
                f"[mission {mission_id}] blocked -- some steps need attention (see 'mission {mission_id}')."
            )
        else:
            self._project.update_mission(mission_id, status="in_progress")
