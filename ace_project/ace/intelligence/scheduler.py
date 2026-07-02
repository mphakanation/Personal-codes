"""
A.C.E Background Scheduler
Two loops in one background daemon thread:

  1. BRIEFING LOOP -- wakes up at the configured time (default 08:00)
     every day, generates and announces the morning briefing. Sleeps
     for ~30 seconds between checks so it never drifts more than half
     a minute past the scheduled time.

  2. MONITOR LOOP -- runs every `monitor.interval_seconds` (default 60)
     and checks system state. Announces any threshold alerts (low
     battery, high CPU, low disk) directly to the terminal, the same
     way the Mission Runner does it. Skips repeat alerts for the same
     condition until it clears and comes back -- so one low-battery
     event produces one alert, not one per minute.

Both loops share a single thread and a shared stop event so `stop()`
shuts them both down cleanly.
"""
import logging
import threading
import time
from datetime import datetime
from typing import TYPE_CHECKING, Optional, Set

from ace.config import ACEConfig
from ace.core import system_monitor
from ace.intelligence import briefing as briefing_mod

if TYPE_CHECKING:
    from ace.memory.memory_manager import MemoryManager

logger = logging.getLogger("ace.intelligence.scheduler")

_BRIEFING_CHECK_INTERVAL = 30   # seconds between "is it briefing time yet?" checks
_MONITOR_TICK = 1.0             # inner loop resolution in seconds; actual work runs every interval_seconds


class BackgroundScheduler:
    def __init__(self, config: ACEConfig, memory: "MemoryManager"):
        self._config  = config
        self._memory  = memory
        self._stop    = threading.Event()
        self._thread  = threading.Thread(target=self._run, daemon=True, name="ace-scheduler")
        self._last_briefing_date: Optional[str] = None
        self._active_alerts: Set[str] = set()
        self._ws_server = None   # set by integrate_ws()

    def integrate_ws(self, ws_server) -> None:
        """Wire in the WebSocket server so briefings and alerts reach the dashboard."""
        self._ws_server = ws_server

    def _push(self, text: str, event_type: str = "system") -> None:
        if self._ws_server:
            self._ws_server.broadcast_event_sync({
                "id":   str(__import__('time').time_ns()),
                "time": __import__('datetime').datetime.now().strftime("%H:%M"),
                "text": text,
                "type": event_type,
            })   # tracks which alerts are already announced

    def start(self) -> None:
        self._thread.start()
        logger.info("Background scheduler started.")

    def stop(self) -> None:
        self._stop.set()

    def _announce(self, text: str) -> None:
        """Print to terminal and push to dashboard."""
        print(f"\n{text}\nyou> ", end="", flush=True)
        self._push(text)

    def _run(self) -> None:
        monitor_elapsed = 0.0
        while not self._stop.is_set():
            self._stop.wait(timeout=_MONITOR_TICK)

            # --- Briefing ---
            if self._config.briefing.enabled:
                now = datetime.now()
                today = now.strftime("%Y-%m-%d")
                briefing_time = self._config.briefing.time  # "HH:MM"
                current_hhmm = now.strftime("%H:%M")
                if current_hhmm == briefing_time and self._last_briefing_date != today:
                    self._last_briefing_date = today
                    try:
                        text = briefing_mod.generate(self._config, self._memory)
                        self._announce(f"[A.C.E morning briefing]\n{text}")
                    except Exception:
                        logger.exception("Morning briefing generation failed.")

            # --- System monitor ---
            if self._config.monitor.enabled:
                monitor_elapsed += _MONITOR_TICK
                if monitor_elapsed >= self._config.monitor.interval_seconds:
                    monitor_elapsed = 0.0
                    self._check_system()

    def _check_system(self) -> None:
        try:
            snap = system_monitor.snapshot(disk_path=self._config.briefing.disk_path)
        except Exception as e:
            logger.warning("System monitor snapshot failed: %s", e)
            return

        current_alerts = set(snap.alerts())

        # New alerts: announce anything we haven't already announced
        new_alerts = current_alerts - self._active_alerts
        for alert in sorted(new_alerts):
            if (
                ("Battery" in alert and self._config.monitor.alert_on_low_battery) or
                ("CPU"     in alert and self._config.monitor.alert_on_high_cpu)    or
                ("disk"    in alert and self._config.monitor.alert_on_low_disk)
            ):
                self._announce(f"[A.C.E system alert] {alert}")

        # Clear resolved alerts so they can fire again if the condition returns
        resolved = self._active_alerts - current_alerts
        if resolved:
            logger.info("System alerts resolved: %s", resolved)

        self._active_alerts = current_alerts
