from __future__ import annotations

import json
import logging
import os
from logging.handlers import RotatingFileHandler
from pathlib import Path
from collections.abc import Mapping
from typing import Any


SENSITIVE_KEY_PARTS = (
    "authorization",
    "api_key",
    "apikey",
    "cookie",
    "password",
    "secret",
    "set-cookie",
    "token",
)
MAX_LOG_STRING_LENGTH = 500
PROJECT_ROOT = Path(__file__).resolve().parents[3]
ERROR_FILE_HANDLER_NAME = "herocraft_error_file"


def configure_logging() -> None:
    level_name = os.getenv("HEROCRAFT_LOG_LEVEL", "INFO").upper()
    level = getattr(logging, level_name, logging.INFO)
    logging.basicConfig(
        level=level,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    error_log_path = Path(os.getenv("HEROCRAFT_ERROR_LOG_PATH", str(PROJECT_ROOT / ".logs" / "backend-errors.log")))
    error_log_path.parent.mkdir(parents=True, exist_ok=True)
    root_logger = logging.getLogger()
    if not any(getattr(handler, "name", None) == ERROR_FILE_HANDLER_NAME for handler in root_logger.handlers):
        max_bytes = int(os.getenv("HEROCRAFT_ERROR_LOG_MAX_BYTES", "10485760"))
        backup_count = int(os.getenv("HEROCRAFT_ERROR_LOG_BACKUP_COUNT", "5"))
        handler = RotatingFileHandler(error_log_path, maxBytes=max_bytes, backupCount=backup_count, encoding="utf-8")
        handler.name = ERROR_FILE_HANDLER_NAME
        handler.setLevel(logging.ERROR)
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
        root_logger.addHandler(handler)


def _is_sensitive_key(key: str) -> bool:
    lowered = key.lower()
    return any(part in lowered for part in SENSITIVE_KEY_PARTS)


def sanitize_for_log(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {
            str(key): "[redacted]" if _is_sensitive_key(str(key)) else sanitize_for_log(item)
            for key, item in value.items()
        }
    if isinstance(value, (list, tuple, set)):
        return [sanitize_for_log(item) for item in value]
    if isinstance(value, str):
        if len(value) > MAX_LOG_STRING_LENGTH:
            return f"{value[:MAX_LOG_STRING_LENGTH]}..."
        return value
    return value


def _exc_info(exc: BaseException) -> tuple[type[BaseException], BaseException, object]:
    return (type(exc), exc, exc.__traceback__)


def log_event(level: int, event: str, *, exc_info: BaseException | None = None, **fields: Any) -> None:
    payload = {"event": event, **sanitize_for_log(fields)}
    kwargs: dict[str, Any] = {}
    if exc_info is not None:
        kwargs["exc_info"] = _exc_info(exc_info)
    logging.getLogger("herocraft").log(level, json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str), **kwargs)


def log_exception_event(event: str, exc: BaseException, **fields: Any) -> None:
    log_event(
        logging.ERROR,
        event,
        exc_info=exc,
        error_type=type(exc).__name__,
        failure_reason=str(exc),
        **fields,
    )
