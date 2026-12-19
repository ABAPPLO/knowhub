"""AC-6 / NFR-S1 / FR-9.4：RBAC 矩阵、全端点鉴权覆盖、Key 生命周期。"""

from __future__ import annotations

import pytest

from conftest import auth, upload

# 非白名单端点抽样（NFR-S1：全部必须鉴权；方法/最小角色无关，只断言 401）
SAMPLED_PROTECTED_ENDPOINTS = [
    ("GET", "/api/v1/documents"),
    ("POST", "/api/v1/search/rag"),
    ("POST", "/api/v1/search/processes"),
    ("GET", "/api/v1/ontology"),
    ("GET", "/api/v1/graph/entities"),
    ("POST", "/api/v1/graph/import"),
    ("GET", "/api/v1/tasks"),
    ("GET", "/api/v1/api-keys"),
    ("GET", "/metrics"),
    ("POST", "/mcp"),
]

WHITELIST = {("GET", "/healthz"), ("GET", "/readyz"), ("GET", "/openapi.json"), ("GET", "/docs")}


class TestRbac:
    def test_nfr_s1_no_key_401_everywhere(self, client):
        for method, path in SAMPLED_PROTECTED_ENDPOINTS:
            r = client.request(method, path, json={} if method == "POST" else None)
            assert r.status_code == 401, f"{method} {path} 无 Key 应 401，实际 {r.status_code}"

    def test_nfr_s1_whitelist_open(self, client):
        for method, path in WHITELIST:
            r = client.request(method, path)
            assert r.status_code == 200, f"{method} {path} 白名单应放行，实际 {r.status_code}"

    def test_ac6_matrix(self, client, keys):
        # 无 Key → 401
        r = client.post("/api/v1/search/rag", json={"query": "x"})
        assert r.status_code == 401
        assert r.json()["code"] == "AUTH_MISSING"
        # reader 上传 → 403
        r = upload(client, keys, filename="x.txt", content=b"abc", role="reader")
        assert r.status_code == 403
        assert r.json()["code"] == "AUTH_FORBIDDEN"
        # reader 检索 → 200
        r = client.post("/api/v1/search/rag", headers=auth(keys, "reader"), json={"query": "轴承"})
        assert r.status_code == 200
        # curator 上传 → 201（AC-6）
        r = upload(client, keys, filename="ok.txt", content="ac6 内容。".encode(), role="curator")
        assert r.status_code == 201
        # reader 创建 Key → 403；curator 亦 403（仅 admin）
        for role in ("reader", "curator"):
            r = client.post("/api/v1/api-keys", headers=auth(keys, role), json={"role": "reader"})
            assert r.status_code == 403
        # reader 访问文档管理面 → 403（AC-6：reader 只有检索面）
        r = client.get("/api/v1/documents", headers=auth(keys, "reader"))
        assert r.status_code == 403

    def test_invalid_key_401(self, client):
        r = client.get("/api/v1/documents", headers={"X-API-Key": "kh_" + "f" * 32})
        assert r.status_code == 401
        assert r.json()["code"] == "AUTH_INVALID"

    def test_fr94_key_lifecycle_no_plaintext_echo(self, client, stack):
        # 创建：完整 Key 仅一次回显
        r = client.post("/api/v1/api-keys", headers={"X-API-Key": stack["admin_key"]},
                        json={"role": "reader"})
        assert r.status_code == 201
        full_key = r.json()["api_key"]
        key_id = r.json()["key_id"]
        # 列表：只显 prefix+role+status+last_used_at，无完整 Key
        r = client.get("/api/v1/api-keys", headers={"X-API-Key": stack["admin_key"]})
        listed = [k for k in r.json()["items"] if k["id"] == key_id]
        assert listed and "api_key" not in listed[0] and listed[0]["prefix"] == full_key[:8]
        # 可用
        r = client.post("/api/v1/search/rag", headers={"X-API-Key": full_key}, json={"query": "x"})
        assert r.status_code == 200
        # 吊销后 → 401
        r = client.delete(f"/api/v1/api-keys/{key_id}", headers={"X-API-Key": stack["admin_key"]})
        assert r.status_code == 200
        r = client.post("/api/v1/search/rag", headers={"X-API-Key": full_key}, json={"query": "x"})
        assert r.status_code == 401

    def test_metrics_admin_only(self, client, keys):
        r = client.get("/metrics")
        assert r.status_code == 401
        r = client.get("/metrics", headers=auth(keys, "curator"))
        assert r.status_code == 403
        r = client.get("/metrics", headers=auth(keys, "admin"))
        assert r.status_code == 200
        body = r.text
        assert "knowhub_http_requests_total" in body
        assert "knowhub_http_request_duration_seconds" in body
        assert "knowhub_tasks_backlog" in body
