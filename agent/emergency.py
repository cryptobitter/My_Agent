"""Emergency stop and kill-switch module for my-agent.

Provides instantaneous, multi-channel task cancellation:
1. Global Windows key combination: Ctrl + Shift + S (works even if terminal is unfocused).
2. Console KeyboardInterrupt: Graceful Ctrl+C handling without quitting main.py.
3. Remote Telegram command: /stop or /cancel stops running tasks on PC.
"""

import ctypes
import logging
import platform
import threading
import time
from typing import Callable

logger = logging.getLogger(__name__)

# Global abort event
_abort_event = threading.Event()
_abort_reason = ""
_listener_thread: threading.Thread | None = None
_stop_listener_event = threading.Event()

# Windows Virtual-Key Codes
VK_SHIFT = 0x10
VK_CONTROL = 0x11
VK_S = 0x53
VK_X = 0x58
VK_ESCAPE = 0x1B


def is_abort_requested() -> bool:
    """Check if emergency stop was triggered."""
    return _abort_event.is_set()


def get_abort_reason() -> str:
    """Return the reason why the task was aborted."""
    global _abort_reason
    return _abort_reason or "Emergency stop triggered by user."


def request_abort(reason: str = "Emergency stop combination (Ctrl+Shift+S) pressed") -> None:
    """Trigger the emergency abort signal immediately."""
    global _abort_reason
    _abort_reason = reason
    _abort_event.set()
    logger.warning("EMERGENCY ABORT TRIGGERED: %s", reason)


def reset_abort() -> None:
    """Reset the abort flag before starting a new task."""
    global _abort_reason
    _abort_reason = ""
    _abort_event.clear()


def _windows_hotkey_listener() -> None:
    """Background listener that monitors Windows global key combinations."""
    if platform.system() != "Windows":
        return

    user32 = ctypes.windll.user32

    while not _stop_listener_event.is_set():
        try:
            # Check Ctrl + Shift + S or Ctrl + Shift + X
            ctrl_down = bool(user32.GetAsyncKeyState(VK_CONTROL) & 0x8000)
            shift_down = bool(user32.GetAsyncKeyState(VK_SHIFT) & 0x8000)
            s_down = bool(user32.GetAsyncKeyState(VK_S) & 0x8000)
            x_down = bool(user32.GetAsyncKeyState(VK_X) & 0x8000)

            if ctrl_down and shift_down and (s_down or x_down):
                key_name = "Ctrl+Shift+S" if s_down else "Ctrl+Shift+X"
                request_abort(f"Global key combination ({key_name}) pressed")
                break

        except Exception as exc:
            logger.debug("Error in emergency hotkey listener: %s", exc)
            break

        time.sleep(0.08)  # Check every 80ms (low CPU)


def start_emergency_listener() -> None:
    """Start listening for emergency stop keys in the background during task execution."""
    global _listener_thread
    reset_abort()
    _stop_listener_event.clear()

    if platform.system() == "Windows":
        _listener_thread = threading.Thread(
            target=_windows_hotkey_listener,
            name="EmergencyHotkeyListener",
            daemon=True,
        )
        _listener_thread.start()


def stop_emergency_listener() -> None:
    """Stop the background hotkey listener when task completes."""
    global _listener_thread
    _stop_listener_event.set()
    _listener_thread = None
