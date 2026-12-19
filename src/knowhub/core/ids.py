"""D-ID：`<前缀>_<uuid4().hex>`（32 位小写十六进制），生成后不变。"""

from __future__ import annotations

import uuid

PREFIXES = {
    "document": "doc_",
    "chunk": "chunk_",
    "entity": "ent_",
    "relation": "rel_",
    "process": "prc_",
    "task": "tsk_",
    "candidate": "cnd_",
    "api_key": "key_",
    "request": "req_",
}


def new_id(kind: str) -> str:
    prefix = PREFIXES[kind]
    return f"{prefix}{uuid.uuid4().hex}"


def new_request_id() -> str:
    return new_id("request")
