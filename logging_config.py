"""
Centralized logging configuration for the Software Architect Agent.
Must be imported and called BEFORE any other module that logs.
"""
import logging
import logging.handlers
import os
from pathlib import Path

_LOG_DIR = Path(__file__).parent / "logs"
_LOG_FILE = _LOG_DIR / "agent.log"

_CONSOLE_FORMAT = "%(asctime)s [%(levelname)s] %(name)s: %(message)s"
_FILE_FORMAT = "%(asctime)s [%(levelname)s] %(name)s (%(filename)s:%(lineno)d): %(message)s"
_DATE_FORMAT = "%Y-%m-%d %H:%M:%S"

_configured = False


def setup_logging(name: str) -> logging.Logger:
    """
    Configure root logging once (idempotent) and return a named logger.

    Console handler → INFO
    Rotating file handler → DEBUG at logs/agent.log (max 5 MB × 3 backups)
    """
    global _configured
    if not _configured:
        _LOG_DIR.mkdir(parents=True, exist_ok=True)

        root = logging.getLogger()
        root.setLevel(logging.DEBUG)

        # ── Console handler (INFO) ──────────────────────────────────────────
        console = logging.StreamHandler()
        console.setLevel(logging.INFO)
        console.setFormatter(logging.Formatter(_CONSOLE_FORMAT, datefmt=_DATE_FORMAT))
        root.addHandler(console)

        # ── File handler (DEBUG, rotating) ─────────────────────────────────
        file_handler = logging.handlers.RotatingFileHandler(
            _LOG_FILE,
            maxBytes=5 * 1024 * 1024,  # 5 MB
            backupCount=3,
            encoding="utf-8",
        )
        file_handler.setLevel(logging.DEBUG)
        file_handler.setFormatter(logging.Formatter(_FILE_FORMAT, datefmt=_DATE_FORMAT))
        root.addHandler(file_handler)

        # Silence noisy third-party loggers
        for noisy in ("httpx", "httpcore", "asyncio", "urllib3"):
            logging.getLogger(noisy).setLevel(logging.WARNING)

        _configured = True

    return logging.getLogger(name)


def get_logger(module: str) -> logging.Logger:
    """Convenience wrapper: returns logger named 'architect.<module>'."""
    return setup_logging(f"architect.{module}")
