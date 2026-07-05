"""Logging configuration for the application."""

from __future__ import annotations

import logging

_LOG_FORMAT = "%(asctime)s %(levelname)s [%(name)s] %(message)s"
_VALID_LEVELS = {"CRITICAL", "ERROR", "WARNING", "INFO", "DEBUG", "NOTSET"}


def configure_logging(level: str | int = "INFO") -> None:
    """Configure process-wide logging with a compact console format."""

    if isinstance(level, str):
        normalized_level = level.upper()
        resolved_level = normalized_level if normalized_level in _VALID_LEVELS else "INFO"
    else:
        resolved_level = level

    logging.basicConfig(
        level=resolved_level,
        format=_LOG_FORMAT,
        force=True,
    )
