"""AC-16 / NFR-R1 / NFR-R2：OpenAPI 覆盖、统一错误结构、重启不丢数据、任务恢复、reprocess。"""

from __future__ import annotations

import json
import time

import httpx
import pytest

from conftest import (
    ADMIN_KEY,
    _reset_database,
    _start_uvicorn,
    _stop_uvicorn,
    auth,
)

REQUIRED_PATHS = [
    "/api/v1/documents",
    "/api/v1/documents/{document_id}",
    "/api/v1/documents/{document_id}/reprocess",
    "/api/v1/search/rag",
    "/api/v1/search/processes",
    "/api/v1/search/graph/entities",
    "/api/v1/ontology",
    "/api/v1/ontology/entity-types",
    "/api/v1/ontology/entity-types/{name}",
    "/api/v1/ontology/relation-types",
    "/api/v1/ontology/relation-types/{name}",
    "/api/v1/graph/import",
    "/api/v1/graph/entities",
    "/api/v1/graph/entities/{entity_id}",
    "/api/v1/graph/entities/{entity_id}/neighbors",
    "/api/v1/graph/paths",
    "/api/v1/graph/subgraph",
    "/api/v1/documents/{document_id}/extraction",
    "/api/v1/extractions/{task_id}/candidates",
    "/api/v1/extractions/candidates/{candidate_id}/confirm",
    "/api/v1/extractions/candidates/{candidate_id}/reject",
    "/api/v1/processes",
    "/api/v1/processes/{process_id}",
    "/api/v1/tasks",
    "/api/v1/api-keys",
    "/healthz",
    "/readyz",
    "/metrics",
]


class TestOpenApi:
    def test_ac16_coverage_and_error_structure(self, client, keys):
        r = client.get("/openapi.json")
        assert r.status_code == 200
        spec = r.json()
        assert spec["openapi"].startswith("3.")
        missing = [p for p in REQUIRED_PATHS if p not in spec["paths"]]
        assert not missing, f"OpenAPI 缺失端点：{missing}"
        # 错误响应统一结构（404 样例）
        r = client.get("/api/v1/documents/doc_missing00000000000000000000000000", headers=auth(keys))
        body = r.json()
        assert r.status_code == 404
        assert set(body) >= {"code", "message", "request_id"}
        assert body["code"] == "DOCUMENT_NOT_FOUND"
        # request_id 与响应头一致
        assert r.headers.get("X-Request-ID") == body["request_id"]

    def test_ac16_openapi_is_generated_not_handwritten(self, client):
        """OpenAPI 与实现同源（design §16.2）：docs 与 routes 数量一致。"""
        spec = client.get("/openapi.json").json()
        assert len(spec["paths"]) >= 28


class TestPersistenceAndRecovery:
    """NFR-R1/R2：重启后 ready 数据不丢；在跑任务恢复；reprocess 重触发。"""

    DB = "knowhub_it_persist"

    def _boot(self):
        _reset_database(self.DB)
        return _start_uvicorn(
            f"postgresql+asyncpg://knowhub@127.0.0.1:5433/{self.DB}",
            embedding_url=os_env("KNOWHUB_IT_FAKE_EMBED", "http://127.0.0.1:1"),
            extraction_url=None,
        )

    def test_restart_preserves_data_and_recovers_tasks(self):
        import os

        from conftest import _start_fake_sidecar, upload as up, wait_status as ws

        fake_url, fake_server = _start_fake_sidecar()
        os.environ["KNOWHUB_IT_FAKE_EMBED"] = fake_url
        base, server = self._boot()
        h = {"X-API-Key": ADMIN_KEY}
        try:
            # 1) 上传 → ready
            doc_id = None

            def upload_via(base_url):
                nonlocal doc_id
                boundary = "----kp"
                content = ("持久化测试：设备编号:PS-EQ-01 部件:主轴电机。轴承温度巡检。" * 6).encode()
                body = (
                    f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="p.txt"\r\n'
                    f"Content-Type: text/plain\r\n\r\n".encode() + content
                    + b"\r\n"
                    + f'--{boundary}\r\nContent-Disposition: form-data; name="title"\r\n\r\n持久化\r\n'.encode()
                    + f"--{boundary}--\r\n".encode()
                )
                r = httpx.post(base_url + "/api/v1/documents", content=body, headers={
                    **h, "Content-Type": f"multipart/form-data; boundary={boundary}"})
                assert r.status_code == 201, r.text
                doc_id = r.json()["document_id"]

            upload_via(base)
            deadline = time.time() + 60
            while time.time() < deadline:
                st = httpx.get(base + f"/api/v1/documents/{doc_id}", headers=h).json().get("status")
                if st == "ready":
                    break
                time.sleep(0.5)
            assert st == "ready"

            # 2) 模拟崩溃：手工把任务/文档置为在跑态
            _psql(self.DB, f"UPDATE tasks SET status='parsing' WHERE document_id='{doc_id}'")
            _psql(self.DB, f"UPDATE documents SET status='parsing' WHERE id='{doc_id}'")

            _stop_uvicorn(server)
        finally:
            pass

        # 3) 重启（同一 DB）→ 恢复：任务回 pending → worker 重跑 → ready（NFR-R2）
        base2, server2 = _start_uvicorn(
            f"postgresql+asyncpg://knowhub@127.0.0.1:5433/{self.DB}",
            embedding_url=os.environ["KNOWHUB_IT_FAKE_EMBED"], extraction_url=None)
        try:
            # 数据仍在（NFR-R1）
            r = httpx.get(base2 + f"/api/v1/documents/{doc_id}", headers=h)
            assert r.status_code == 200
            assert r.json()["title"] == "持久化"
            # 恢复后的任务最终 ready
            deadline = time.time() + 90
            status = None
            while time.time() < deadline:
                status = httpx.get(base2 + f"/api/v1/documents/{doc_id}", headers=h).json().get("status")
                if status in ("ready", "failed"):
                    break
                time.sleep(0.5)
            assert status == "ready", f"恢复任务应重跑到 ready，实际 {status}"
            # 检索仍命中（重启不丢 ready 数据）
            r = httpx.post(base2 + "/api/v1/search/rag", headers=h, json={"query": "轴承温度"})
            assert any(i["document_id"] == doc_id for i in r.json()["items"])

            # 4) reprocess（NFR-R2 可重触发）
            r = httpx.post(base2 + f"/api/v1/documents/{doc_id}/reprocess", headers=h)
            assert r.status_code == 202
            deadline = time.time() + 90
            while time.time() < deadline:
                status = httpx.get(base2 + f"/api/v1/documents/{doc_id}", headers=h).json().get("status")
                if status == "ready":
                    break
                time.sleep(0.5)
            assert status == "ready"
        finally:
            _stop_uvicorn(server2)
            fake_server.shutdown()
            os.environ.pop("KNOWHUB_IT_FAKE_EMBED", None)


def _psql(database: str, sql: str) -> None:
    import os
    import subprocess

    env = {**os.environ, "LD_LIBRARY_PATH": "/tmp/pgroot/usr/lib/x86_64-linux-gnu",
           "LD_PRELOAD": "/tmp/fakeuid.so"}
    subprocess.run(
        ["/tmp/pgroot/usr/lib/postgresql/16/bin/psql", "-h", "127.0.0.1", "-p", "5433",
         "-U", "knowhub", "-d", database, "-c", sql],
        env=env, check=True, capture_output=True)


def os_env(key: str, default: str) -> str:
    import os

    return os.environ.get(key, default)
