"""AC-2 / AC-3 / AC-4 / AC-19：RAG 检索、元数据过滤、删除一致性、能力不可用语义。"""

from __future__ import annotations

import httpx

from conftest import auth, upload, wait_status

DOC_A = ("空压机巡检规范：设备编号:IT-EQ-A 部件:主轴电机A。"
         "轴承温度上限六十五摄氏度，每日记录排气压力并检查油位，异常停机检修。") * 12
DOC_B = ("培训教材：安全操作守则与应急处置流程，包含逃生路线图与灭火器使用说明。") * 12


class TestRagSearch:
    def test_ac2_semantic_hit_with_provenance(self, client, keys):
        r = upload(client, keys, filename="ac2.txt", content=DOC_A.encode(), title="AC2 文档",
                   department="ac2-dept")
        doc_id = r.json()["document_id"]
        assert wait_status(client, doc_id, keys).get("status") == "ready"
        r = client.post("/api/v1/search/rag", headers=auth(keys, "reader"),
                        json={"query": "轴承温度上限", "top_k": 5})
        assert r.status_code == 200
        items = r.json()["items"]
        hits = [i for i in items if i["document_id"] == doc_id]
        assert hits, f"top-5 应命中目标文档：{items}"
        hit = hits[0]
        assert {"text", "score", "document_id", "char_start", "char_end"} <= set(hit)
        assert hit["document"]["title"] == "AC2 文档"
        # 出处可回溯：char 区间确属原文
        assert 0 <= hit["char_start"] < hit["char_end"]

    def test_ac3_department_filter(self, client, keys):
        for name, dept, content in (("a", "dept-x", DOC_A), ("b", "dept-y", DOC_B)):
            r = upload(client, keys, filename=f"ac3-{name}.txt", content=content.encode(),
                       department=dept)
            assert wait_status(client, r.json()["document_id"], keys).get("status") == "ready"
        r = client.post("/api/v1/search/rag", headers=auth(keys, "reader"),
                        json={"query": "轴承温度", "filters": {"department": "dept-x"}})
        assert r.status_code == 200
        items = r.json()["items"]
        assert items, "过滤范围内应可命中"
        assert all(i["document"]["department"] == "dept-x" for i in items)
        # 范围外文档不得命中
        assert all("培训教材" not in i["text"] for i in items)

    def test_ac3_tags_filter(self, client, keys):
        r = upload(client, keys, filename="tags.txt", content=DOC_A.encode(), tags=["机密", "设备"])
        doc_id = r.json()["document_id"]
        assert wait_status(client, doc_id, keys).get("status") == "ready"
        r = client.post("/api/v1/search/rag", headers=auth(keys, "reader"),
                        json={"query": "轴承温度", "filters": {"tags": ["机密"]}})
        assert r.status_code == 200
        assert any(i["document_id"] == doc_id for i in r.json()["items"])
        r = client.post("/api/v1/search/rag", headers=auth(keys, "reader"),
                        json={"query": "轴承温度", "filters": {"tags": ["不存在的标签"]}})
        assert r.status_code == 200 and r.json()["items"] == []

    def test_ac4_delete_cascade_zero_window(self, client, keys):
        r = upload(client, keys, filename="del.txt", content=DOC_A.encode(), title="将被删除")
        doc_id = r.json()["document_id"]
        assert wait_status(client, doc_id, keys).get("status") == "ready"
        # 删除
        r = client.delete(f"/api/v1/documents/{doc_id}", headers=auth(keys))
        assert r.status_code == 204
        # 立即（零窗口）：详情 404 + 检索不命中（NFR-R3 ≤ 60s 的强化形态）
        r = client.get(f"/api/v1/documents/{doc_id}", headers=auth(keys))
        assert r.status_code == 404
        r = client.post("/api/v1/search/rag", headers=auth(keys, "reader"),
                        json={"query": "轴承温度上限"})
        assert all(i["document_id"] != doc_id for i in r.json().get("items", []))

    def test_top_k_bounds(self, client, keys):
        r = client.post("/api/v1/search/rag", headers=auth(keys, "reader"),
                        json={"query": "测试", "top_k": 51})
        assert r.status_code == 422

    def test_ac19_unreachable_embedding_and_not_configured(self, client, keys):
        """AC-19：端点不可达/未配置 → 明确 503，健康检查不受影响。

        起第二个 app 实例（无 embedding / 指向无效端口），不影响主实例断言。
        """
        import os

        from conftest import ADMIN_KEY, _reset_database, _start_uvicorn, _stop_uvicorn

        _reset_database("knowhub_it_ac19")

        def reader_key_on(base: str) -> str:
            r = httpx.post(base + "/api/v1/api-keys", headers={"X-API-Key": ADMIN_KEY},
                           json={"role": "reader"}, timeout=30)
            assert r.status_code == 201, r.text
            return r.json()["api_key"]

        # a) 未配置
        base_a, server_a = _start_uvicorn(
            "postgresql+asyncpg://knowhub@127.0.0.1:5433/knowhub_it_ac19",
            embedding_url=None, extraction_url=None)
        try:
            rk = reader_key_on(base_a)
            r = httpx.post(base_a + "/api/v1/search/rag", headers={"X-API-Key": rk},
                           json={"query": "x"}, timeout=60)
            assert r.status_code == 503 and r.json()["code"] == "EMBEDDING_NOT_CONFIGURED"
            assert httpx.get(base_a + "/healthz").status_code == 200
            assert httpx.get(base_a + "/readyz").status_code == 200
        finally:
            _stop_uvicorn(server_a)
        # b) 配置但不可达
        base_b, server_b = _start_uvicorn(
            "postgresql+asyncpg://knowhub@127.0.0.1:5433/knowhub_it_ac19",
            embedding_url="http://127.0.0.1:1", extraction_url=None)
        try:
            rk = reader_key_on(base_b)
            r = httpx.post(base_b + "/api/v1/search/rag", headers={"X-API-Key": rk},
                           json={"query": "x"}, timeout=60)
            assert r.status_code == 503 and r.json()["code"] == "EMBEDDING_UNAVAILABLE"
            assert httpx.get(base_b + "/healthz").status_code == 200
        finally:
            _stop_uvicorn(server_b)
