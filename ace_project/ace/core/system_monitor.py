"""
A.C.E System Monitor
Real-time snapshot of machine health: CPU, RAM, battery, and disk.
Used by the morning briefing and by the continuous background monitor
to surface anything worth alerting on (low battery, high CPU, low disk).
psutil works cross-platform -- values are the same shape on Windows,
Linux, and macOS; only battery availability varies by hardware.
"""
import logging
from dataclasses import dataclass
from typing import Optional

import psutil

logger = logging.getLogger("ace.system_monitor")

# Thresholds for "worth mentioning" in a briefing or alert
CPU_WARN_PERCENT   = 85.0
RAM_WARN_PERCENT   = 85.0
DISK_WARN_PERCENT  = 90.0
BATTERY_WARN_PCT   = 20.0  # only relevant when not plugged in


@dataclass
class SystemSnapshot:
    cpu_percent: float
    ram_percent: float
    ram_used_gb: float
    ram_total_gb: float
    disk_percent: float
    disk_free_gb: float
    battery_percent: Optional[float]
    battery_plugged_in: Optional[bool]

    def alerts(self) -> list:
        """Return a list of plain-English alert strings for anything above threshold."""
        out = []
        if self.cpu_percent >= CPU_WARN_PERCENT:
            out.append(f"CPU usage is high ({self.cpu_percent:.0f}%)")
        if self.ram_percent >= RAM_WARN_PERCENT:
            out.append(f"RAM usage is high ({self.ram_percent:.0f}%)")
        if self.disk_percent >= DISK_WARN_PERCENT:
            out.append(f"Low disk space ({self.disk_free_gb:.1f} GB free)")
        if (
            self.battery_percent is not None
            and not self.battery_plugged_in
            and self.battery_percent <= BATTERY_WARN_PCT
        ):
            out.append(f"Battery low ({self.battery_percent:.0f}%) -- not charging")
        return out

    def summary(self) -> str:
        lines = [
            f"CPU: {self.cpu_percent:.0f}%  |  "
            f"RAM: {self.ram_used_gb:.1f}/{self.ram_total_gb:.1f} GB ({self.ram_percent:.0f}%)"
        ]
        lines.append(f"Disk: {self.disk_percent:.0f}% used  ({self.disk_free_gb:.1f} GB free)")
        if self.battery_percent is not None:
            status = "charging" if self.battery_plugged_in else "on battery"
            lines.append(f"Battery: {self.battery_percent:.0f}% ({status})")
        return "\n".join(lines)


def snapshot(disk_path: str = "/") -> SystemSnapshot:
    """Take a point-in-time system snapshot. disk_path should be 'C:\\'
    on Windows or '/' on Linux/macOS."""
    cpu  = psutil.cpu_percent(interval=0.5)
    ram  = psutil.virtual_memory()
    disk = psutil.disk_usage(disk_path)

    bat = psutil.sensors_battery()
    battery_pct    = bat.percent        if bat else None
    battery_plugin = bat.power_plugged  if bat else None

    return SystemSnapshot(
        cpu_percent      = cpu,
        ram_percent      = ram.percent,
        ram_used_gb      = ram.used  / 1e9,
        ram_total_gb     = ram.total / 1e9,
        disk_percent     = disk.percent,
        disk_free_gb     = disk.free / 1e9,
        battery_percent  = battery_pct,
        battery_plugged_in = battery_plugin,
    )
