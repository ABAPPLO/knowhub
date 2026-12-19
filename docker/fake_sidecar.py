"""确定性假端点（compose.test.yaml sidecar，design.md §11.4）。

- embedding：字符 n-gram（1~3）频次 → 定维度向量 + L2 归一。
  子串 query 与包含它的 chunk 共享 n-gram → 余弦相似度高（AC-2 可确定性断言）。
- llm：对包含 fixture 标记（"设备编号:" / "部件:" / "故障:"）的 chunk 返回固定候选，
  否则返回空结果（AC-8 确定性）。

用法：python docker/fake_sidecar.py [embedding|llm]（默认端口 8080，FAKE_PORT 可改）
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

DIM = int(os.environ.get("FAKE_DIMENSION", "256"))
PORT = int(os.environ.get("FAKE_PORT", "8080"))


def _bucket(gram: str) -> int:
    return int.from_bytes(hashlib.blake2b(gram.encode("utf-8"), digest_size=8).digest(), "big") % DIM


def fake_vector(text: str) -> list[float]:
    vec = [0.0] * DIM
    t = text.lower()
    for n in (1, 2, 3):
        for i in range(max(0, len(t) - n + 1)):
            vec[_bucket(t[i : i + n])] += 1.0
    norm = math.sqrt(sum(x * x for x in vec))
    if norm == 0:
        vec[_bucket("<empty>")] = 1.0
        return vec
    return [x / norm for x in vec]


_EQ_RE = re.compile(r"设备编号[:：]\s*(\S+)")
_PART_RE = re.compile(r"部件[:：]\s*(\S+)")
_FAULT_RE = re.compile(r"故障[:：]\s*(\S+)")


def fake_candidates(prompt: str) -> dict:
    eq = re.search(r"设备编号[:：]\s*(\S+)", prompt)
    part = re.search(r"部件[:：]\s*(\S+)", prompt)
    fault = re.search(r"故障[:：]\s*(\S+)", prompt)
    if not (eq and part):
        return {"entities": [], "relations": []}
    entities = [
        {"type": "Equipment", "name": eq.group(1), "attributes": {"model": "KH-100"}},
        {"type": "Component", "name": part.group(1), "attributes": {}},
    ]
    relations = [
        {
            "relation_type": "has_component",
            "head": {"type": "Equipment", "name": eq.group(1)},
            "tail": {"type": "Component", "name": part.group(1)},
        }
    ]
    if fault:
        entities.append({"type": "Fault", "name": fault.group(1), "attributes": {}})
        relations.append(
            {
                "relation_type": "has_fault",
                "head": {"type": "Component", "name": part.group(1)},
                "tail": {"type": "Fault", "name": fault.group(1)},
            }
        )
    return {"entities": entities, "relations": relations}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):  # 静默
        pass

    def _json(self, payload: dict, status: int = 200) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self) -> None:  # noqa: N802（http.server 命名约定）
        length = int(self.headers.get("Content-Length", 0))
        try:
            payload = json.loads(self.rfile.read(length) or b"{}")
        except json.JSONDecodeError:
            return self._json({"error": "bad json"}, 400)
        if self.path == "/v1/embeddings":
            inputs = payload.get("input", [])
            if isinstance(inputs, str):
                inputs = [inputs]
            return self._json(
                {
                    "object": "list",
                    "model": payload.get("model", "fake-bge"),
                    "data": [
                        {"object": "embedding", "index": i, "embedding": fake_vector(t)}
                        for i, t in enumerate(inputs)
                    ],
                }
            )
        if self.path == "/v1/chat/completions":
            content = json.dumps(
                fake_candidates(payload.get("messages", [{}])[0].get("content", "")),
                ensure_ascii=False,
            )
            return self._json(
                {
                    "id": "fake-chat",
                    "choices": [
                        {"index": 0, "message": {"role": "assistant", "content": content}}
                    ],
                }
            )
        return self._json({"error": "not found"}, 404)


def main() -> None:
    mode = sys.argv[1] if len(sys.argv) > 1 else "embedding"
    # ThreadingHTTPServer 的 handler 是同步的；两个服务各自独立进程，模式仅影响日志
    print(f"fake sidecar [{mode}] listening on :{PORT} (dimension={DIM})")
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()


if __name__ == "__main__":
    main()
