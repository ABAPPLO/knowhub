"""未匹配路径行为回归（评审 M1/M2 修复固化）。

- M2：未匹配/方法不匹配的 /api/v1 路径不得落入根挂载 MCP 返回纯文本 404，
  必须先过鉴权（NFR-S1）再返回统一错误 JSON {code, message, request_id}（FR-7.2）；
- M1：未匹配路径不得以原始路径注入 /metrics 标签（无界基数），应收敛为固定值 unmatched。
"""


class TestUnmatchedPaths:
    def test_m2_unmatched_api_path_no_key_401(self, client):
        """无 Key 访问未匹配 /api/v1 路径 → 401 统一 JSON（鉴权先于路由兜底）。"""
        r = client.get("/api/v1/nonexistent")
        assert r.status_code == 401, r.text
        assert r.headers["content-type"].startswith("application/json")
        body = r.json()
        assert body["code"] == "AUTH_MISSING"
        assert "request_id" in body

    def test_m2_unmatched_api_path_with_key_404_json(self, client, keys):
        """带 Key 访问未匹配路径 → 404 统一 JSON（非纯文本 "Not Found"）。"""
        r = client.get("/api/v1/nonexistent", headers={"X-API-Key": keys["admin"]})
        assert r.status_code == 404, r.text
        assert r.headers["content-type"].startswith("application/json")
        body = r.json()
        assert body["code"] == "NOT_FOUND"
        assert body["request_id"]

    def test_m2_method_mismatch_unified_json(self, client, keys):
        """方法不匹配（POST 一个仅注册 GET 的路径）→ 统一 JSON 错误，非 MCP 纯文本。"""
        r = client.post("/api/v1/tasks", headers={"X-API-Key": keys["curator"]})
        assert r.status_code == 404, r.text
        assert r.headers["content-type"].startswith("application/json")
        assert r.json()["code"] == "NOT_FOUND"
        # 无 Key 时同样先鉴权
        r2 = client.post("/api/v1/tasks")
        assert r2.status_code == 401
        assert r2.json()["code"] == "AUTH_MISSING"

    def test_m2_invalid_key_unified_401(self, client):
        """无效 Key 访问未匹配路径 → 401 AUTH_INVALID 统一 JSON。"""
        r = client.get("/api/v1/nonexistent", headers={"X-API-Key": "kh_ffffffffffffffffffffffffffffffff"})
        assert r.status_code == 401, r.text
        assert r.json()["code"] == "AUTH_INVALID"

    def test_m1_metrics_label_bounded(self, client, keys):
        """未匹配路径请求后 /metrics 不得出现原始路径标签，应收敛为固定 unmatched。"""
        for i in range(3):
            client.get(f"/cardinality-probe-{i}")  # 无 Key → 401，但观测中间件仍计数
        r = client.get("/metrics", headers={"X-API-Key": keys["admin"]})
        assert r.status_code == 200
        txt = r.text
        assert "cardinality-probe" not in txt, "未匹配路径以原始路径注入 metrics 标签（M1 回归）"
        assert 'path="unmatched"' in txt, "未匹配路径应收敛为固定标签 unmatched"

    def test_whitelist_paths_still_open(self, client):
        """白名单路径不受未匹配兜底影响。"""
        assert client.get("/healthz").status_code == 200
        assert client.get("/readyz").status_code == 200
        assert client.get("/openapi.json").status_code == 200

    def test_mcp_still_reachable_semantics(self, client):
        """/mcp 路径行为不变：无 Key → 401 统一 JSON（与 REST 同鉴权）。"""
        r = client.post("/mcp")
        assert r.status_code == 401, r.text
        assert r.headers["content-type"].startswith("application/json")
        assert r.json()["code"] == "AUTH_MISSING"
