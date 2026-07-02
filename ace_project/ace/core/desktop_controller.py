"""
A.C.E Desktop Controller
Low-level keyboard/mouse/window control. Wraps pyautogui + pygetwindow.
The import is guarded: pyautogui can raise *at import time* on a headless
machine (no display, no active desktop session -- which includes this
build's own test sandbox, and any Windows box running over SSH/RDP without
a real session). If that happens, A.C.E still starts normally; only this
one capability becomes unavailable, reported clearly when something tries
to use it, instead of crashing on startup.

SAFETY: pyautogui.FAILSAFE stays on. Slamming the mouse to any screen
corner immediately aborts whatever is running. Never disable this.
"""
import logging
import os
import subprocess
import sys
import time
from typing import List, Optional

logger = logging.getLogger("ace.core.desktop_controller")

try:
    import pyautogui

    pyautogui.FAILSAFE = True  # corner-of-screen abort -- never turn this off
    pyautogui.PAUSE = 0.15  # small delay between actions for stability
    _PYAUTOGUI_AVAILABLE = True
    _IMPORT_ERROR: Optional[Exception] = None
except Exception as e:  # ImportError, or an Xlib/display failure raised on import
    pyautogui = None
    _PYAUTOGUI_AVAILABLE = False
    _IMPORT_ERROR = e
    logger.info("pyautogui unavailable (%s) -- desktop control will report errors when used.", e)

try:
    import pygetwindow as gw

    _PYGETWINDOW_AVAILABLE = True
except Exception:
    gw = None
    _PYGETWINDOW_AVAILABLE = False


class DesktopControlError(Exception):
    """Raised when desktop control isn't available, or an action fails."""


def is_available() -> bool:
    return _PYAUTOGUI_AVAILABLE


def _require_pyautogui() -> None:
    if not _PYAUTOGUI_AVAILABLE:
        raise DesktopControlError(
            "Desktop control unavailable -- no display detected. This requires a real "
            f"Windows desktop session, not a headless/remote-without-session environment. "
            f"(underlying error: {_IMPORT_ERROR})"
        )


def list_windows() -> List[str]:
    if not _PYGETWINDOW_AVAILABLE:
        raise DesktopControlError("Window listing unavailable -- pygetwindow not available on this platform.")
    return [w.title for w in gw.getAllWindows() if w.title.strip()]


def focus_window(title_substring: str) -> bool:
    if not _PYGETWINDOW_AVAILABLE:
        raise DesktopControlError("Window control unavailable -- pygetwindow not available on this platform.")
    matches = [w for w in gw.getAllWindows() if title_substring.lower() in w.title.lower()]
    if not matches:
        return False
    try:
        matches[0].activate()
    except Exception:
        pass  # some platforms throw on activate() even when it actually succeeded
    return True


def open_application(target: str) -> None:
    """Launch an application by name or path. Windows-first: os.startfile resolves
    anything in PATH or a full .exe path the way double-clicking it would."""
    try:
        if sys.platform == "win32":
            os.startfile(target)  # noqa -- Windows-only API, by design
        else:
            subprocess.Popen([target], shell=False)
    except Exception as e:
        raise DesktopControlError(f"Could not open '{target}': {e}") from e


def type_text(text: str) -> None:
    _require_pyautogui()
    pyautogui.typewrite(text, interval=0.02)


def press_key(key: str) -> None:
    _require_pyautogui()
    pyautogui.press(key)


def hotkey(*keys: str) -> None:
    _require_pyautogui()
    pyautogui.hotkey(*keys)


def click(x: int, y: int, button: str = "left") -> None:
    _require_pyautogui()
    pyautogui.click(x=x, y=y, button=button)


def move_mouse(x: int, y: int, duration: float = 0.2) -> None:
    _require_pyautogui()
    pyautogui.moveTo(x, y, duration=duration)


def wait(seconds: float) -> None:
    time.sleep(max(0.0, min(seconds, 30.0)))  # hard cap -- a runaway 'wait 99999' can't hang a step forever
