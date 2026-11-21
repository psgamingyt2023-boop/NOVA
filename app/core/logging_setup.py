"""Local rotating crash and diagnostic logging for NOVA."""
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import sys


def configure_logging():
    if sys.platform == "win32":
        base = Path(os.getenv("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
    else:
        base = Path.home() / ".local" / "share"
    log_dir = base / "NOVA" / "logs"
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

    previous_hook = sys.excepthook

    def handle_uncaught(exc_type, exc_value, traceback):
        logging.getLogger("NOVA").critical(
            "Uncaught application exception",
            exc_info=(exc_type, exc_value, traceback),
        )
        previous_hook(exc_type, exc_value, traceback)

    sys.excepthook = handle_uncaught
    logging.getLogger("NOVA").info("NOVA process starting")
