"""User-activity gate and cooperative cancellation for long-running NOVA tasks.

The gate is checked before each automation step. It never installs a global
keyboard hook and does not capture the user's keystrokes.
"""
import ctypes
import sys
import threading
import time


def get_idle_seconds():
    """Return seconds since last keyboard/mouse input on Windows."""
    if sys.platform != "win32":
        raise OSError("Windows idle-time detection is only available on Windows.")
    class LASTINPUTINFO(ctypes.Structure):
        _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]
    info = LASTINPUTINFO()
    info.cbSize = ctypes.sizeof(LASTINPUTINFO)
    if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(info)):
        raise ctypes.WinError()
    tick = ctypes.windll.kernel32.GetTickCount()
    elapsed_ms = (tick - info.dwTime) & 0xFFFFFFFF
    return elapsed_ms / 1000.0


class TaskSupervisor:
    """A shared stop/pause gate for a future multi-step agent executor."""

    def __init__(self, idle_seconds=2.0, poll_seconds=0.25, idle_probe=None,
                 max_seconds=0.0, clock=time.monotonic):
        self.idle_seconds = max(0.0, float(idle_seconds))
        self.poll_seconds = max(0.05, float(poll_seconds))
        self._idle_probe = idle_probe or get_idle_seconds
        self._stop = threading.Event()
        self._pause = threading.Event()
        # A wall-clock ceiling for a whole plan. A step that never returns cannot
        # be interrupted from Python, but the next step never starts and the user
        # gets an honest answer instead of a window that looks busy forever.
        self.max_seconds = max(0.0, float(max_seconds))
        self._clock = clock
        self._started_at = None
        self.expired = False

    def start_clock(self):
        self._started_at = self._clock()

    def _check_deadline(self):
        if self.max_seconds and self._started_at is not None:
            if self._clock() - self._started_at >= self.max_seconds:
                self.expired = True
                self._stop.set()

    @property
    def stopped(self):
        self._check_deadline()
        return self._stop.is_set()

    @property
    def paused(self):
        return self._pause.is_set()

    def stop(self):
        self._stop.set()
        self._pause.clear()

    def pause(self):
        self._pause.set()

    def resume(self):
        self._pause.clear()

    def wait_for_permission(self):
        """Wait for stop to be clear and the user to be idle before next action."""
        while not self._stop.is_set():
            self._check_deadline()
            if self._stop.is_set():
                return False
            if self._pause.is_set():
                self._stop.wait(self.poll_seconds)
                continue
            try:
                idle = self._idle_probe()
            except Exception:
                # Fail closed: do not perform unattended input if idle state
                # cannot be determined.
                self._stop.wait(self.poll_seconds)
                continue
            if idle >= self.idle_seconds:
                return True
            self._stop.wait(self.poll_seconds)
        return False
