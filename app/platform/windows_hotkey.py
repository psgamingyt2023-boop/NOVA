"""Low-overhead global shortcut for Windows.

Uses RegisterHotKey rather than a keyboard hook, so NOVA does not monitor or
record general keystrokes. Default shortcut: Ctrl+Alt+Space.
"""
import ctypes
import sys
import threading
from ctypes import wintypes

from PySide6.QtCore import QObject, Signal


class WindowsHotkey(QObject):
    activated = Signal()
    failed = Signal(str)

    HOTKEY_ID = 0x4E4F
    MOD_ALT = 0x0001
    MOD_CONTROL = 0x0002
    MOD_NOREPEAT = 0x4000
    VK_SPACE = 0x20
    WM_HOTKEY = 0x0312
    WM_QUIT = 0x0012

    def __init__(self, parent=None):
        super().__init__(parent)
        if sys.platform != "win32":
            raise RuntimeError("The NOVA global shortcut is available on Windows.")
        self._thread = None
        self._thread_id = None
        self._ready = threading.Event()
        self._stop_requested = threading.Event()

    def start(self):
        if self._thread and self._thread.is_alive():
            return
        self._ready.clear()
        self._stop_requested.clear()
        self._thread = threading.Thread(
            target=self._message_loop, name="NOVA-Hotkey", daemon=True
        )
        self._thread.start()
        self._ready.wait(timeout=3)

    def _message_loop(self):
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        self._thread_id = kernel32.GetCurrentThreadId()
        registered = user32.RegisterHotKey(
            None,
            self.HOTKEY_ID,
            self.MOD_CONTROL | self.MOD_ALT | self.MOD_NOREPEAT,
            self.VK_SPACE,
        )
        self._ready.set()
        if not registered:
            code = ctypes.get_last_error()
            self.failed.emit(
                f"Ctrl+Alt+Space could not be registered (Windows error {code}). "
                "Another app may already use it."
            )
            return

        message = wintypes.MSG()
        try:
            while not self._stop_requested.is_set():
                result = user32.GetMessageW(ctypes.byref(message), None, 0, 0)
                if result <= 0:
                    break
                if message.message == self.WM_HOTKEY and message.wParam == self.HOTKEY_ID:
                    self.activated.emit()
        finally:
            user32.UnregisterHotKey(None, self.HOTKEY_ID)

    def stop(self):
        self._stop_requested.set()
        if self._thread_id:
            user32 = ctypes.WinDLL("user32", use_last_error=True)
            user32.PostThreadMessageW(self._thread_id, self.WM_QUIT, 0, 0)
        if self._thread:
            self._thread.join(timeout=2)
        self._thread = None
        self._thread_id = None
