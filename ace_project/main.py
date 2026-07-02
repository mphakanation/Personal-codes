"""
A.C.E -- Adaptive Cognitive Entity
Terminal entry point (MVP interface per spec; desktop/web UI come later).
"""
import logging
import sys
from pathlib import Path

from ace.agents.automation_agent import AutomationAgent
from ace.agents.coding_agent import CodingAgent
from ace.agents.notification_agent import NotificationAgent
from ace.agents.planning_agent import PlanningAgent
from ace.agents.research_agent import ResearchAgent
from ace.agents.security_agent import SecurityAgent
from ace.agents.vision_agent import VisionAgent
from ace.config import ACEConfig
from ace.core.file_sandbox import FileSandbox
from ace.core.orchestrator import Orchestrator
from ace.intelligence import briefing as briefing_mod
from ace.intelligence.scheduler import BackgroundScheduler
from ace.missions.mission_runner import MissionRunner

BANNER = r"""
   ___          ______
  / _ |  ___   / ____/__
 / __ | / __\ / /   / _ \
/_/ |_|/____//_/____\___/
 Adaptive Cognitive Entity
"""


def setup_logging(config: ACEConfig) -> None:
    log_path = Path(config.system.log_file)
    log_path.parent.mkdir(parents=True, exist_ok=True)
    handlers = [logging.FileHandler(log_path, encoding="utf-8")]
    if config.system.log_level.upper() == "DEBUG":
        handlers.append(logging.StreamHandler(sys.stdout))
    logging.basicConfig(
        level=getattr(logging, config.system.log_level.upper(), logging.INFO),
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        handlers=handlers,
    )


def register_agents(orchestrator: Orchestrator, config: ACEConfig) -> None:
    """Composition root for the agent system. Orchestrator stays unaware of
    concrete agent classes -- this is the only place that wires them up."""
    sandbox = FileSandbox(root=config.system.workspace_dir)
    security = SecurityAgent(orchestrator.llm, sandbox)

    # Registration order = tie-break priority when more than one agent's
    # can_handle() matches; each agent's trigger phrases are scoped to keep
    # collisions rare.
    for agent in (
        security,
        PlanningAgent(orchestrator.llm, orchestrator.memory.project),
        CodingAgent(orchestrator.llm, security),
        ResearchAgent(orchestrator.llm, orchestrator.memory.semantic, sandbox),
        AutomationAgent(orchestrator.llm, security),
        NotificationAgent(),
        VisionAgent(),
    ):
        orchestrator.register_agent(agent)


def main() -> None:
    config = ACEConfig.load()
    setup_logging(config)
    orchestrator = Orchestrator(config)
    register_agents(orchestrator, config)

    print(BANNER)
    print(f"Model: {config.llm.model}  |  Backend: {config.llm.host}")

    if not orchestrator.llm.health_check():
        print(
            "\n[!] Cannot reach the local model. Make sure Ollama is running and "
            f"the model is pulled:\n    ollama pull {config.llm.model}\n"
        )
        print("Continuing anyway -- fix it and your next message will work without a restart.\n")
    else:
        print("Local LLM connected. A.C.E is online.")

    if not orchestrator.memory._embedding.health_check():
        print(
            f"[!] Embedding model '{config.embedding.model}' not found -- semantic memory "
            f"(notes/recall) will be skipped until you run:\n    ollama pull {config.embedding.model}\n"
        )
    else:
        print("Semantic memory connected.")

    from ace.core import desktop_controller
    if desktop_controller.is_available():
        print("Desktop control available.")
    else:
        print(
            "[!] Desktop control unavailable -- no display/desktop session detected. "
            "Automation Agent will still propose plans but can't execute them here."
        )

    print(f"{len(orchestrator.agents)} agents registered: {', '.join(orchestrator.agents)}")

    mission_runner = MissionRunner(orchestrator)
    resumed = orchestrator.memory.project.reset_interrupted_steps()
    if resumed:
        ids = ", ".join(resumed)
        print(
            f"[!] Detected {len(resumed)} mission(s) interrupted last session: {ids}\n"
            f"    Run 'run mission <id>' to resume from where they left off.\n"
        )
    else:
        print()

    # WebSocket server (dashboard integration)
    ws_server = None
    if config.websocket.enabled:
        try:
            from ace.core.ws_server import ACEWebSocketServer
            ws_server = ACEWebSocketServer(config, orchestrator, mission_runner)
            ws_server.start()
            mission_runner.integrate_ws(ws_server)
            print(f"Web dashboard: http://localhost:3000  (ws://localhost:{config.websocket.port})")
        except Exception as e:
            print(f"[!] WebSocket server could not start: {e}")

    scheduler = BackgroundScheduler(config, orchestrator.memory)
    if ws_server:
        scheduler.integrate_ws(ws_server)
    if config.briefing.enabled or config.monitor.enabled:
        scheduler.start()
        parts = []
        if config.briefing.enabled:
            parts.append(f"briefing @ {config.briefing.time}")
        if config.monitor.enabled:
            parts.append(f"system monitor every {config.monitor.interval_seconds}s")
        print(f"Scheduler running: {', '.join(parts)}.")

    print(
        "\nType a message. Commands:\n"
        "  remember <key>: <value>   save a long-term preference/fact\n"
        "  note <text>               save a freeform note to semantic memory\n"
        "  recall <query>            search long-term + semantic memory\n"
        "  prefs                     list stored preferences\n"
        "  missions                  list tracked missions\n"
        "  mission <id>              show a mission's full step-by-step detail\n"
        "  run mission <id>          start/resume autonomous background execution\n"
        "  execute automation <id>   confirm and run a proposed desktop automation plan\n"
        "  briefing                  generate a morning briefing right now\n"
        "  weather                   fetch current weather for your configured city\n"
        "  status                    show live system resource snapshot\n"
        "  agents                    list registered agents and what they do\n"
        "  activity                  show recent agent activity\n"
        "  clear                     reset session (short-term) memory\n"
        "  exit                      quit\n"
    )

    try:
        _run_loop(orchestrator, mission_runner)
    finally:
        scheduler.stop()
        orchestrator.memory.close()

def _run_loop(orchestrator: Orchestrator, mission_runner: MissionRunner) -> None:
    while True:
        try:
            user_text = input("you> ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nShutting down A.C.E.")
            break

        if not user_text:
            continue

        lowered = user_text.lower()

        if lowered in ("exit", "quit"):
            print("Shutting down A.C.E.")
            break

        if lowered == "clear":
            orchestrator.memory.session.clear()
            print("[session memory cleared]\n")
            continue

        if lowered == "prefs":
            prefs = orchestrator.memory.long_term.all()
            if not prefs:
                print("[no preferences stored yet]\n")
            else:
                print("[stored preferences]")
                for k, v in prefs.items():
                    print(f"  {k}: {v}")
                print()
            continue

        if lowered == "missions":
            missions = orchestrator.memory.project.list_missions()
            if not missions:
                print("[no missions tracked yet]\n")
            else:
                print("[missions]")
                for m in missions:
                    print(f"  [{m['id']}] {m['title']} -- {m['status']} ({m['progress']}%)")
                print()
            continue

        if lowered.startswith("mission "):
            mission_id = user_text[len("mission "):].strip()
            mission = orchestrator.memory.project.get_mission(mission_id)
            if not mission:
                print(f"[no mission found with id '{mission_id}']\n")
                continue
            steps = orchestrator.memory.project.get_steps(mission_id)
            print(f"[{mission['id']}] {mission['title']} -- {mission['status']} ({mission['progress']}%)")
            if mission["description"]:
                print(f"  {mission['description']}")
            if not steps:
                print("  (no steps recorded)")
            for s in steps:
                agent_tag = f" [{s['agent_name']}]" if s["agent_name"] else ""
                print(f"  {s['step_index'] + 1}. ({s['status']}){agent_tag} {s['description']}")
                if s["result_summary"]:
                    preview = s["result_summary"][:100].replace("\n", " ")
                    print(f"       -> {preview}{'...' if len(s['result_summary']) > 100 else ''}")
            print()
            continue

        if lowered.startswith("run mission "):
            mission_id = user_text[len("run mission "):].strip()
            mission = orchestrator.memory.project.get_mission(mission_id)
            if not mission:
                print(f"[no mission found with id '{mission_id}']\n")
                continue
            if mission_runner.is_running(mission_id):
                print(f"[mission {mission_id}] is already running\n")
                continue
            mission_runner.start(mission_id)
            print(f"[mission {mission_id}] queued for background execution -- keep chatting, I'll report progress here.\n")
            continue

        if lowered == "briefing":
            print("[generating briefing...]\n")
            text = briefing_mod.generate(orchestrator.config, orchestrator.memory)
            print(text)
            print()
            continue

        if lowered == "weather":
            from ace.core.weather_client import WeatherClient, WeatherError
            if not orchestrator.config.weather.enabled:
                print("[weather is disabled in config.yaml]\n")
                continue
            print(f"[fetching weather for {orchestrator.config.weather.city}...]\n")
            try:
                client = WeatherClient(
                    city=orchestrator.config.weather.city,
                    timeout=orchestrator.config.weather.timeout_seconds,
                )
                report = client.fetch()
                print(report.summary())
            except WeatherError as e:
                print(f"[weather error: {e}]")
            print()
            continue

        if lowered == "status":
            from ace.core.system_monitor import snapshot
            try:
                snap = snapshot(disk_path=orchestrator.config.briefing.disk_path)
                print("[system status]")
                print(snap.summary())
                alerts = snap.alerts()
                if alerts:
                    for a in alerts:
                        print(f"  [!] {a}")
            except Exception as e:
                print(f"[system monitor error: {e}]")
            print()
            continue

        if lowered.startswith("execute automation "):
            plan_id = user_text[len("execute automation "):].strip()
            automation_agent = orchestrator.agents.get("automation")
            if automation_agent is None:
                print("[automation agent not registered]\n")
                continue
            result = automation_agent.execute_plan(plan_id)
            print(f"[{result.status.value}] {result.output}\n")
            continue

        if lowered == "agents":
            print("[registered agents]")
            for agent in orchestrator.agents.values():
                print(f"  {agent.name:<12} {agent.description}")
            print()
            continue

        if lowered == "activity":
            if not orchestrator.agent_log:
                print("[no agent activity yet this session]\n")
            else:
                print("[recent agent activity]")
                for entry in orchestrator.agent_log[-10:]:
                    print(f"  [{entry['status']}] {entry['agent']} -- {entry['task']}")
                print()
            continue

        if lowered.startswith("remember "):
            payload = user_text[len("remember "):].strip()
            if ":" not in payload:
                print("[usage: remember <key>: <value>]\n")
                continue
            key, _, value = payload.partition(":")
            key, value = key.strip(), value.strip()
            orchestrator.memory.long_term.set(key, value)
            orchestrator.memory.semantic.add(f"{key}: {value}", category="preference")
            print(f"[remembered] {key}: {value}\n")
            continue

        if lowered.startswith("note "):
            content = user_text[len("note "):].strip()
            saved = orchestrator.memory.semantic.add(content, category="note")
            if saved:
                print("[note saved]\n")
            else:
                print(
                    f"[note NOT saved -- embedding model unavailable. "
                    f"Run: ollama pull {orchestrator.config.embedding.model}]\n"
                )
            continue

        if lowered.startswith("recall "):
            query = user_text[len("recall "):].strip()
            results = orchestrator.memory.semantic.search(query, top_k=5)
            if not results:
                print("[no relevant memories found]\n")
            else:
                print("[recalled]")
                for r in results:
                    print(f"  ({r['score']:.2f}) {r['content']}")
                print()
            continue

        print("a.c.e> ", end="", flush=True)
        for chunk in orchestrator.think_stream(user_text):
            print(chunk, end="", flush=True)
        print("\n")


if __name__ == "__main__":
    main()
