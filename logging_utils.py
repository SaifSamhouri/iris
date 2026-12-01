"""Logging configuration for Iris."""

from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path


_DEFAULT_FORMAT = "%(asctime)s | %(levelname)s | %(name)s | %(message)s"

# Third-party loggers that flood the terminal with routine HTTP and redaction noise
_QUIET_LOGGERS = ["httpx", "groq", "httpcore", "urllib3"]


def configure_logging(level: str | None = None) -> None:
    """Configure root logging once.

    Console: WARNING and above only (keeps the terminal readable).
    File:    INFO and above (full detail for debugging).
    """
    root = logging.getLogger()
    if root.handlers:
        return

    log_level = (level or os.getenv("IRIS_LOG_LEVEL", "INFO")).upper()
    log_dir = Path(os.getenv("IRIS_LOG_DIR", "logs"))
    log_dir.mkdir(parents=True, exist_ok=True)
    log_file = log_dir / "iris.log"
    max_bytes = int(os.getenv("IRIS_LOG_MAX_BYTES", str(5 * 1024 * 1024)))
    backup_count = int(os.getenv("IRIS_LOG_BACKUP_COUNT", "3"))

    formatter = logging.Formatter(_DEFAULT_FORMAT)

    # Console: WARNING+ only — errors and important warnings, nothing routine
    console_handler = logging.StreamHandler()
    console_handler.setLevel(logging.WARNING)
    console_handler.setFormatter(formatter)

    # File: full INFO detail for debugging
    file_handler = RotatingFileHandler(
        log_file,
        maxBytes=max_bytes,
        backupCount=backup_count,
    )
    file_handler.setLevel(log_level)
    file_handler.setFormatter(formatter)

    root.setLevel(logging.DEBUG)
    root.addHandler(console_handler)
    root.addHandler(file_handler)

    # Silence third-party loggers that produce routine noise
    for name in _QUIET_LOGGERS:
        logging.getLogger(name).setLevel(logging.WARNING)
