"""Structured logging configuration."""

import logging
import sys

from pydantic_settings import BaseSettings, SettingsConfigDict

try:
    from python_json_logger import JsonFormatter
except ImportError:
    JsonFormatter = None


class LoggingSettings(BaseSettings):
    """Logging settings."""

    model_config = SettingsConfigDict(
        env_prefix="LOG_",
        case_sensitive=False,
        extra="ignore",
    )

    level: str = "INFO"
    fmt: str = "json"  # json | console


def setup_logging(settings: LoggingSettings) -> None:
    """Configure structured logging."""
    log_level = getattr(logging, settings.level.upper(), logging.INFO)

    if settings.fmt == "json":
        if JsonFormatter is not None:
            formatter = JsonFormatter()
        else:
            formatter = logging.Formatter(
                "%(levelname)s:%(name)s:%(message)s",
                datefmt="%Y-%m-%dT%H:%M:%S%z",
            )
    else:
        formatter = logging.Formatter(
            "[%(asctime)s] %(levelname)s in %(module)s: %(message)s",
            datefmt="%Y-%m-%dT%H:%M:%S%z",
        )

    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(formatter)

    root = logging.getLogger("app")
    root.setLevel(log_level)
    root.addHandler(handler)

    # Reduce noise from third-party libraries
    logging.getLogger("sqlalchemy").setLevel(logging.WARNING)
    logging.getLogger("uvicorn.access").setLevel(logging.WARNING)
