"""Structured JSON logging with redaction.

Logs never contain credentials. Values for keys that look sensitive are
replaced, and free text passes through the research-module redactor.
"""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime

from .research import redact

SENSITIVE = ("password", "token", "secret", "cookie", "mfa", "sin", "account_number", "authorization")


class JsonRedactingFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "ts": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "msg": redact(record.getMessage()),
        }
        extra = getattr(record, "fields", None)
        if isinstance(extra, dict):
            payload["fields"] = {
                k: ("[REDACTED]" if any(s in k.lower() for s in SENSITIVE) else redact(str(v)))
                for k, v in extra.items()
            }
        return json.dumps(payload, sort_keys=True)


def configure(level: int = logging.INFO) -> None:
    h = logging.StreamHandler()
    h.setFormatter(JsonRedactingFormatter())
    root = logging.getLogger("invest_agent")
    root.handlers[:] = [h]
    root.setLevel(level)
    root.propagate = False
