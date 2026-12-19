"""集成测试夹具（design.md §12.1）。

两种运行形态（自动选择）：
1. KNOWHUB_TEST_BASE_URL 已设 → 对已运行的 compose.test.yaml 栈跑（CI 路径）；
2. 否则自举：本地 PG（KNOWHUB_TEST_DATABASE_URL，缺省 127.0.0.1:5433/knowhub）
   + 独立 DB schema（每测试会话重建）+ 进程内 uvicorn app + 本地假 embedding/LLM sidecar。

无论哪种形态，断言对象都是 AC-1..AC-19 的真实链路（假端点仅替代外部模型服务，§11.4）。
"""

from __future__ import annotations

import asyncio
import os
import socket
import subprocess
import threading
import time
from pathlib import Path

import httpx
import pytest

ADMIN_KEY = "kh_0123456789abcdef0123456789abcdef"

BASE_URL_ENV = "KNOWHUB_TEST_BASE_URL"
DB_URL_ENV = "KNOWHUB_TEST_DATABASE_URL"
DEFAULT_DB_URL = "postgresql+asyncpg://knowhub@127.0.0.1:5433/knowhub"


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


# --------------------------------------------------------------------------
# 假 sidecar：与 docker/fake_sidecar.py 同协议（确定性），以线程进程内承载
# --------------------------------------------------------------------------
import hashlib
import json
import math
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

FAKE_DIM = 256


def fake_vector(text: str) -> list[float]:
    vec = [0.0] * FAKE_DIM
    t = text.lower()
    for n in (1, 2, 3):
        for i in range(max(0, len(t) - n + 1)):
            gram = t[i : i + n]
            bucket = int.from_bytes(hashlib.blake2b(gram.encode(), digest_size=8).digest(), "big") % FAKE_DIM
            vec[bucket] += 1.0
    norm = math.sqrt(sum(x * x for x in vec)) or 1.0
    return [x / norm for x in vec]


def fake_candidates(prompt: str) -> dict:
    eq = re.search(r"设备编号[:：]\s*(\S+)", prompt)
    part = re.search(r"部件[:：]\s*(\S+)", prompt)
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
    return {"entities": entities, "relations": relations}


class _FakeHandler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        payload = json.loads(self.rfile.read(length) or b"{}")
        if self.path == "/v1/embeddings":
            inputs = payload.get("input", [])
            if isinstance(inputs, str):
                inputs = [inputs]
            out = {
                "object": "list",
                "data": [{"object": "embedding", "index": i, "embedding": fake_vector(t)}
                         for i, t in enumerate(inputs)],
            }
        elif self.path == "/v1/chat/completions":
            content = payload.get("messages", [{}])[0].get("content", "")
            out = {"choices": [{"index": 0, "message": {"content": json.dumps(
                fake_candidates(content), ensure_ascii=False)}}]}
        else:
            out = {"error": "not found"}
        body = json.dumps(out, ensure_ascii=False).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def _start_fake_sidecar() -> tuple[str, ThreadingHTTPServer]:
    port = _free_port()
    server = ThreadingHTTPServer(("127.0.0.1", port), _FakeHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{port}", server


# --------------------------------------------------------------------------
# 本地自举形态：独立 DB + 进程内 uvicorn app
# --------------------------------------------------------------------------
def _database_url(database: str) -> str:
    base = os.environ.get(DB_URL_ENV, DEFAULT_DB_URL)
    return base.rsplit("/", 1)[0] + "/" + database


def _reset_database(database: str) -> None:
    """drop & create 独立测试库（幂等）。"""
    base = os.environ.get(DB_URL_ENV, DEFAULT_DB_URL)
    url_base, db_default = base.rsplit("/", 1)
    import subprocess as sp

    env = {**os.environ, "LD_LIBRARY_PATH": "/tmp/pgroot/usr/lib/x86_64-linux-gnu",
           "LD_PRELOAD": "/tmp/fakeuid.so"}
    psql = "/tmp/pgroot/usr/lib/postgresql/16/bin/psql"
    if not Path(psql).exists():
        pytest.skip(f"本地 PostgreSQL 工具不可用（{psql}），且未设置 {BASE_URL_ENV}——"
                    "请用 docker compose -f compose.test.yaml up -d 后设 "
                    f"{BASE_URL_ENV}=http://localhost:8000 运行集成测试")
    args = [psl for psl in [psql]] + ["-h", "127.0.0.1", "-p", "5433", "-U", "knowhub",
                                      "-d", db_default, "-v", "ON_ERROR_STOP=0", "-c"]
    for stmt in (f'DROP DATABASE IF EXISTS "{database}"', f'CREATE DATABASE "{database}"'):
        sp.run(args + [stmt], env=env, check=True, capture_output=True)


def _start_uvicorn(db_url: str, embedding_url: str | None, extraction_url: str | None,
                   extra_env: dict | None = None) -> tuple[str, object]:
    import uvicorn

    port = _free_port()
    env = {
        "KNOWHUB_DATABASE_URL": db_url,
        "KNOWHUB_FILES_DIR": str(Path("/tmp/kh-test-files") / f"p{port}"),
        "KNOWHUB_ADMIN_API_KEY": ADMIN_KEY,
        "KNOWHUB_PORT": str(port),
        "EMBEDDING_DIMENSION": str(FAKE_DIM),
        "KNOWHUB_LOG_LEVEL": "WARNING",
    }
    # 显式覆盖（含置空），避免上一个实例的端点环境变量泄漏
    env["EMBEDDING_BASE_URL"] = embedding_url or ""
    if extraction_url:
        env["EXTRACTION_BASE_URL"] = extraction_url
        env["EXTRACTION_MODEL"] = "fake-extractor"
    else:
        env["EXTRACTION_BASE_URL"] = ""
        env["EXTRACTION_MODEL"] = ""
    env.update(extra_env or {})
    os.environ.update(env)  # Settings 读环境变量
    # 同进程内多 app 实例：清掉 Settings 的 lru_cache，使各实例读到各自的端点配置
    from knowhub.app.config import get_settings

    get_settings.cache_clear()

    config = uvicorn.Config("knowhub.app.main:create_app", factory=True,
                            host="127.0.0.1", port=port, log_level="warning")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{port}"
    deadline = time.time() + 60
    while time.time() < deadline:
        try:
            r = httpx.get(base + "/readyz", timeout=2)
            if r.status_code == 200:
                return base, server
        except httpx.HTTPError:
            pass
        time.sleep(0.3)
    raise RuntimeError("uvicorn app 未在 60s 内就绪")


def _stop_uvicorn(server) -> None:
    server.should_exit = True
    time.sleep(1.0)


# --------------------------------------------------------------------------
# 会话级夹具
# --------------------------------------------------------------------------
@pytest.fixture(scope="session")
def stack():
    """返回 (base_url, admin_key)；按环境自动选择 compose 栈或本地自举。"""
    if os.environ.get(BASE_URL_ENV):
        yield {"base_url": os.environ[BASE_URL_ENV].rstrip("/"), "admin_key":
               os.environ.get("KNOWHUB_TEST_ADMIN_KEY", ADMIN_KEY)}
        return

    fake_url, fake_server = _start_fake_sidecar()
    _reset_database("knowhub_it")
    base, server = _start_uvicorn(_database_url("knowhub_it"), fake_url, fake_url)
    yield {"base_url": base, "admin_key": ADMIN_KEY}
    _stop_uvicorn(server)
    fake_server.shutdown()


@pytest.fixture(scope="session")
def client(stack) -> httpx.Client:
    with httpx.Client(base_url=stack["base_url"], timeout=30) as c:
        yield c


@pytest.fixture(scope="session")
def keys(stack, client) -> dict:
    """三角色 Key（经 admin API 创建）。"""
    out = {"admin": stack["admin_key"]}
    for role in ("curator", "reader"):
        r = client.post("/api/v1/api-keys", headers={"X-API-Key": stack["admin_key"]},
                        json={"role": role})
        assert r.status_code == 201, r.text
        out[role] = r.json()["api_key"]
    return out


def auth(keys: dict, role: str = "curator") -> dict:
    return {"X-API-Key": keys[role]}


def wait_status(client, doc_id: str, keys, target: str | None = "ready", timeout: int = 120) -> dict:
    deadline = time.time() + timeout
    last = {}
    while time.time() < deadline:
        r = client.get(f"/api/v1/documents/{doc_id}", headers=auth(keys))
        if r.status_code == 200:
            last = r.json()
            if target is None or last.get("status") == target:
                return last
            if last.get("status") == "failed":
                return last
        time.sleep(0.5)
    return last or {"status": "timeout"}


def upload(client, keys, *, filename: str, content: bytes | str, title: str = "",
           department: str | None = None, tags: list[str] | None = None,
           business_type: str | None = None, role: str = "curator",
           idempotency_key: str | None = None) -> httpx.Response:
    if isinstance(content, str):
        content = content.encode("utf-8")
    boundary = "----khit"
    parts = [f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{filename}"\r\n'
             f"Content-Type: application/octet-stream\r\n\r\n".encode() + content + b"\r\n"]
    for name, value in (("title", title), ("department", department), ("business_type", business_type)):
        if value:
            parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode())
    for tag in tags or []:
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="tags"\r\n\r\n{tag}\r\n'.encode())
    parts.append(f"--{boundary}--\r\n".encode())
    headers = {**auth(keys, role), "Content-Type": f"multipart/form-data; boundary={boundary}"}
    if idempotency_key:
        headers["Idempotency-Key"] = idempotency_key
    return client.post("/api/v1/documents", content=b"".join(parts), headers=headers)
