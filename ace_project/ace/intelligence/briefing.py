"""
A.C.E Morning Briefing
Assembles and delivers the daily morning briefing exactly as specified:
weather, active missions, stored tasks, system alerts. Runs from the
background scheduler at the configured time (default 08:00).
"""
import logging
from datetime import datetime
from typing import TYPE_CHECKING, Optional

from ace.config import ACEConfig
from ace.core.system_monitor import snapshot as system_snapshot
from ace.core.weather_client import WeatherClient, WeatherError

if TYPE_CHECKING:
    from ace.memory.memory_manager import MemoryManager

logger = logging.getLogger("ace.intelligence.briefing")


def _greeting() -> str:
    hour = datetime.now().hour
    if hour < 12:
        return "Good morning"
    if hour < 17:
        return "Good afternoon"
    return "Good evening"


def generate(config: ACEConfig, memory: "MemoryManager") -> str:
    """Build and return the full briefing text. Called by the scheduler
    at briefing time; also callable directly via the 'briefing' CLI command."""
    lines = [f"{_greeting()}.\n"]

    # --- Weather ---
    if config.weather.enabled:
        try:
            client = WeatherClient(city=config.weather.city, timeout=config.weather.timeout_seconds)
            report = client.fetch()
            lines.append(f"Weather ({report.city}): {report.summary()}")
        except WeatherError as e:
            lines.append(f"Weather: unavailable ({e})")
        except Exception as e:
            logger.exception("Unexpected weather error")
            lines.append(f"Weather: unavailable (unexpected error: {e})")
    else:
        lines.append("Weather: disabled in config.")

    # --- Active & pending missions ---
    missions = memory.project.list_missions()
    active   = [m for m in missions if m["status"] == "in_progress"]
    pending  = [m for m in missions if m["status"] == "pending"]
    done     = [m for m in missions if m["status"] == "completed"]

    lines.append("")
    if active:
        lines.append("Active missions:")
        for m in active[:5]:
            lines.append(f"  - [{m['id']}] {m['title']} ({m['progress']}%)")
    if pending:
        lines.append("Pending missions:")
        for m in pending[:5]:
            lines.append(f"  - [{m['id']}] {m['title']}")
    if not active and not pending:
        lines.append("No active or pending missions.")
    if done:
        lines.append(f"Completed recently: {len(done)} mission(s).")

    # --- Long-term preferences worth surfacing ---
    prefs = memory.long_term.all()
    notable_keys = ("goal", "deadline", "reminder", "note", "priority")
    notable = {k: v for k, v in prefs.items() if any(tag in k.lower() for tag in notable_keys)}
    if notable:
        lines.append("")
        lines.append("Reminders:")
        for k, v in list(notable.items())[:5]:
            lines.append(f"  - {v}")

    # --- System health ---
    try:
        snap = system_snapshot(disk_path=config.briefing.disk_path)
        alerts = snap.alerts()
        lines.append("")
        lines.append(f"System: {snap.summary()}")
        if alerts:
            lines.append("Alerts:")
            for a in alerts:
                lines.append(f"  [!] {a}")
    except Exception as e:
        logger.warning("System monitor failed during briefing: %s", e)

    return "\n".join(lines)
