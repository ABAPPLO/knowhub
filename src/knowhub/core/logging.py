"""结构化 JSON 日志 → stdout（design.md D-日志与 metrics 载体）。

- 每行一个 JSON 对象：ts / level / logger / msg / request_id / method / path / status / duration_ms / task_id …
- NFR-S2 脱敏：DB 连接串口令、X-API-Key 明文绝不入日志。
"""

from __future__ import annotations

import json
import logging
import re
import sys
from datetime import datetime, timezone
from typing import Any

_SENSITIVE_DB_URL = re.compile(r"(postgresql(?:\+asyncpg)?://[^:/@\s]+:)[^@/\s]+(@)")
_SECRET_ASSIGN = re.compile(r"(api[_-]?key|authorization|password|token)=([^&\s,;\"]+)", re.IGNORECASE)


def redact(text: str) -> str:
    """口令/Key 脱敏：用于日志与错误 detail。"""
    if not text:
        return text
    text = _SENSITIVE_DB_URL.sub(r"\1***\2", text)
    text = _SECRET_ASSIGN.sub(r"\1=***", text)
    return text


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
        }
        for key in ("request_id", "method", "path", "status", "duration_ms", "task_id", "document_id"):
            value = record.__dict__.get(key)
            if value is not None:
                payload[key] = value
        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False, default=str)


def setup_logging(level: str = "INFO") -> None:
    root = logging.getLogger()
    root.setLevel(level.upper())
    for handler in list(root.handlers):
        root.removeHandler(handler)
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    root.addHandler(handler)
    # 第三方库降噪
    for noisy in ("uvicorn.access", "uvicorn.error", "sqlalchemy.engine", "httpx", "httpcore", "asyncpg"):
        logging.getLogger(noisy).setLevel("WARNING")
