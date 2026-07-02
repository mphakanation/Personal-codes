"""
A.C.E Daemon Mode
Runs A.C.E as a long-lived background process with no interactive terminal:
briefing, system monitoring, mission execution, and notification watching
all continue while you work in other apps. Output goes to the log file
only; no terminal prompt is printed.

To start A.C.E in the background:
    python daemon.py

To stop it:
    python daemon.py --stop

Windows Task Scheduler integration (auto-start on login):
    python daemon.py --install    <- registers the Task Scheduler entry
    python daemon.py --uninstall  <- removes it

The PID file (data/ace_daemon.pid) lets --stop find the running process
without needing an open socket or a service manager.
"""
import argparse
import logging
import os
import signal
import sys
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(PROJECT_ROOT))

from ace.config import ACEConfig
from ace.core.orchestrator import Orchestrator
from ace.intelligence.scheduler import BackgroundScheduler
from ace.missions.mission_runner import MissionRunner

PID_FILE = PROJECT_ROOT / "data" / "ace_daemon.pid"
DAEMON_LOG = PROJECT_ROOT / "logs" / "ace_daemon.log"


def setup_logging(config: ACEConfig) -> None:
    DAEMON_LOG.parent.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=getattr(logging, config.system.log_level.upper(), logging.INFO),
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        handlers=[logging.FileHandler(DAEMON_LOG, encoding="utf-8")],
    )


def write_pid() -> None:
    PID_FILE.parent.mkdir(parents=True, exist_ok=True)
    PID_FILE.write_text(str(os.getpid()))


def read_pid() -> int | None:
    try:
        return int(PID_FILE.read_text().strip())
    except (FileNotFoundError, ValueError):
        return None


def clear_pid() -> None:
    try:
        PID_FILE.unlink()
    except FileNotFoundError:
        pass


def stop_daemon() -> None:
    pid = read_pid()
    if pid is None:
        print("A.C.E daemon is not running (no PID file found).")
        return
    try:
        if sys.platform == "win32":
            os.kill(pid, signal.SIGTERM)
        else:
            os.kill(pid, signal.SIGTERM)
        print(f"Sent stop signal to A.C.E daemon (PID {pid}).")
    except ProcessLookupError:
        print(f"PID {pid} not found -- daemon may have already exited.")
        clear_pid()


def install_task_scheduler() -> None:
    """Register A.C.E daemon as a Windows Task Scheduler task (auto-start at login)."""
    if sys.platform != "win32":
        print("Task Scheduler integration is Windows-only.")
        print("On Linux/macOS, add this line to your crontab instead:")
        print(f"    @reboot python {PROJECT_ROOT / 'daemon.py'} >> {DAEMON_LOG} 2>&1 &")
        return

    python_exe = sys.executable
    daemon_script = str(PROJECT_ROOT / "daemon.py")
    task_name = "ACE_Daemon"
    cmd = (
        f'schtasks /Create /SC ONLOGON /TN "{task_name}" '
        f'/TR "\\"{python_exe}\\" \\"{daemon_script}\\"" '
        f'/F /RL HIGHEST'
    )
    ret = os.system(cmd)
    if ret == 0:
        print(f"Task '{task_name}' registered. A.C.E will start automatically at next login.")
    else:
        print(f"schtasks returned exit code {ret}. Try running this PowerShell as Administrator:")
        print(f"  schtasks /Create /SC ONLOGON /TN \"{task_name}\" /TR \"\\\"{python_exe}\\\" \\\"{daemon_script}\\\"\" /F /RL HIGHEST")


def uninstall_task_scheduler() -> None:
    if sys.platform != "win32":
        print("Task Scheduler integration is Windows-only.")
        return
    task_name = "ACE_Daemon"
    ret = os.system(f'schtasks /Delete /TN "{task_name}" /F')
    if ret == 0:
        print(f"Task '{task_name}' removed.")
    else:
        print(f"Could not remove task (exit code {ret}). It may not have been registered.")


def run_daemon(config: ACEConfig) -> None:
    from main import register_agents
    from ace.core.ws_server import ACEWebSocketServer
    setup_logging(config)
    logger = logging.getLogger("ace.daemon")

    write_pid()
    logger.info("A.C.E daemon started (PID %s).", os.getpid())

    orchestrator = Orchestrator(config)
    register_agents(orchestrator, config)

    recovered = orchestrator.memory.project.reset_interrupted_steps()
    if recovered:
        logger.info("Recovered interrupted missions: %s", recovered)

    scheduler     = BackgroundScheduler(config, orchestrator.memory)
    mission_runner = MissionRunner(orchestrator)

    ws_server = None
    if config.websocket.enabled:
        ws_server = ACEWebSocketServer(config, orchestrator, mission_runner)
        ws_server.start()
        mission_runner.integrate_ws(ws_server)
        scheduler.integrate_ws(ws_server)
        logger.info("WebSocket server started on ws://%s:%d", config.websocket.host, config.websocket.port)

    scheduler.start()
    logger.info("Briefing scheduler and system monitor running.")

    def _handle_shutdown(signum, frame):
        logger.info("Shutdown signal received -- stopping A.C.E daemon.")
        scheduler.stop()
        orchestrator.memory.close()
        clear_pid()
        sys.exit(0)

    signal.signal(signal.SIGTERM, _handle_shutdown)
    if hasattr(signal, "SIGINT"):
        signal.signal(signal.SIGINT, _handle_shutdown)

    try:
        while True:
            time.sleep(5)
    except KeyboardInterrupt:
        _handle_shutdown(None, None)


def main() -> None:
    parser = argparse.ArgumentParser(description="A.C.E background daemon")
    parser.add_argument("--stop",      action="store_true", help="Stop the running daemon")
    parser.add_argument("--install",   action="store_true", help="Register as a Windows Task Scheduler task")
    parser.add_argument("--uninstall", action="store_true", help="Remove the Task Scheduler task")
    args = parser.parse_args()

    if args.stop:
        stop_daemon()
        return
    if args.install:
        install_task_scheduler()
        return
    if args.uninstall:
        uninstall_task_scheduler()
        return

    # Check if already running
    existing_pid = read_pid()
    if existing_pid is not None:
        try:
            os.kill(existing_pid, 0)  # signal 0 = existence check only
            print(f"A.C.E daemon is already running (PID {existing_pid}).")
            print("Run 'python daemon.py --stop' first if you want to restart it.")
            return
        except ProcessLookupError:
            clear_pid()  # stale PID file

    config = ACEConfig.load()
    run_daemon(config)


if __name__ == "__main__":
    main()
