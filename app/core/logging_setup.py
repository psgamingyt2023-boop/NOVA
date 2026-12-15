"""Local rotating crash and diagnostic logging for NOVA."""
import logging
from logging.handlers import RotatingFileHandler

from app.core import secret_guard
import os
from pathlib import Path
import sys


def log_directory():
    """Where NOVA writes its rotating log, on every platform."""
    if sys.platform == "win32":
        base = Path(os.getenv("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
    else:
        base = Path.home() / ".local" / "share"
    return base / "NOVA" / "logs"


def configure_logging():
    log_dir = log_directory()
    try:
        log_dir.mkdir(parents=True, exist_ok=True)
        handler = RotatingFileHandler(
            log_dir / "nova.log", maxBytes=1_500_000, backupCount=3,
            encoding="utf-8",
        )
        logging.basicConfig(
            level=logging.INFO,
            format="%(asctime)s %(levelname)s %(name)s: %(message)s",
            handlers=[handler],
            force=True,
        )
    except OSError:
        logging.basicConfig(level=logging.WARNING)

    # A key must never reach a log line, including one formatted inside an
    # exception message. The filter rewrites records before any handler sees them.
    secret_guard.install_log_scrub()

    previous_hook = sys.excepthook

    def handle_uncaught(exc_type, exc_value, traceback):
        logging.getLogger("NOVA").critical(
            "Uncaught application exception",
            exc_info=(exc_type, exc_value, traceback),
        )
        # The log is the record. A packaged app has no console to print to, and
        # app.platform.crash_guard installs the user-facing dialog on top.
        if sys.stderr is not None and sys.stderr.isatty():
            previous_hook(exc_type, exc_value, traceback)

    sys.excepthook = handle_uncaught
    logging.getLogger("NOVA").info("NOVA process starting")
