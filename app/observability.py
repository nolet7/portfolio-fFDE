"""Structured JSON logging, a separate audit trail, and request IDs."""

from __future__ import annotations

import json
import logging
import re
import sys
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._-]{8,64}$")
LOGGERS = ("northstar", "uvicorn", "uvicorn.error")


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "event": record.getMessage(),
        }
        fields = getattr(record, "fields", None)
        if isinstance(fields, dict):
            payload.update(fields)
        if record.exc_info:
            payload["exc_type"] = record.exc_info[0].__name__ if record.exc_info[0] else None
        return json.dumps(payload, default=str, separators=(",", ":"))


def configure_logging(level: str, audit_path: Path | None) -> None:
    formatter = JsonFormatter()
    stream = logging.StreamHandler(sys.stdout)
    stream.setFormatter(formatter)
    for name in LOGGERS:
        logger = logging.getLogger(name)
        logger.handlers = [stream]
        logger.setLevel(level)
        logger.propagate = False
    audit = logging.getLogger("northstar.audit")
    audit.propagate = False
    audit.setLevel(logging.INFO)
    if audit_path is not None:
        audit_path.parent.mkdir(parents=True, exist_ok=True)
        handler: logging.Handler = logging.FileHandler(audit_path, encoding="utf-8")
    else:
        handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(formatter)
    audit.handlers = [handler]


def request_id(header_value: str | None) -> str:
    if header_value and REQUEST_ID_RE.fullmatch(header_value):
        return header_value
    return uuid.uuid4().hex


def log(logger: logging.Logger, event: str, /, severity: int = logging.INFO, **fields: Any) -> None:
    logger.log(severity, event, extra={"fields": fields})
