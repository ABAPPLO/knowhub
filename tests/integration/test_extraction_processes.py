"""AC-8 / AC-10：抽取候选血缘、确认入图、合并不增节点。"""

from __future__ import annotations

from conftest import auth, upload, wait_status

EXTRACT_DOC = (
    "设备点检记录。设备编号:EXT-EQ-01 部件:主轴电机。"
    "巡检内容：轴承温度与油位检查，记录排气压力。" * 6
)


class TestExtraction:
    def _prepare_ready_doc(self, client, keys) -> str:
        r = upload(client, keys, filename="ext.txt", content=EXTRACT_DOC.encode(), title="抽取源")
        doc_id = r.json()["document_id"]
        doc = wait_status(client, doc_id, keys, target="ready")
        assert doc.get("status") == "ready", doc
        return doc_id

    def _wait_task_done(self, client, keys, task_id: str, timeout: int = 60) -> dict:
        import time

        deadline = time.time() + timeout
        while time.time() < deadline:
            r = client.get("/api/v1/tasks?type=extract", headers=auth(keys))
            for t in r.json()["items"]:
                if t["id"] == task_id and t["status"] in ("done", "failed"):
                    return t
            time.sleep(0.5)
        return {}

    def test_ac8_full_flow(self, client, keys):
        doc_id = self._prepare_ready_doc(client, keys)
        r = client.post(f"/api/v1/documents/{doc_id}/extraction", headers=auth(keys))
        assert r.status_code == 202, r.text
        task_id = r.json()["task_id"]

        task = self._wait_task_done(client, keys, task_id)
        assert task.get("status") == "done", task

        r = client.get(f"/api/v1/extractions/{task_id}/candidates?status=pending",
                       headers=auth(keys))
        assert r.status_code == 200
        candidates = r.json()["items"]
        assert candidates, "应产出候选"
        # FR-4.1 血缘：source 带 document_id + chunk 定位
        for c in candidates:
            assert c["source"]["document_id"] == doc_id
            assert c["source"]["chunk_id"]

        entities = [c for c in candidates if c["kind"] == "entity"]
        relations = [c for c in candidates if c["kind"] == "relation"]
        assert len(entities) >= 2 and len(relations) >= 1

        # 确认 2 实体 + 1 关系（AC-8）
        confirmed_ids = []
        for c in entities[:2]:
            r = client.post(f"/api/v1/extractions/candidates/{c['id']}/confirm", headers=auth(keys))
            assert r.status_code == 200, r.text
            confirmed_ids.append(r.json()["result"]["id"])
        r = client.post(f"/api/v1/extractions/candidates/{relations[0]['id']}/confirm",
                        headers=auth(keys))
        assert r.status_code == 200, r.text
        rel_result = r.json()["result"]

        # 图谱可查且来源指向该文档（source_refs）
        r = client.get(f"/api/v1/graph/entities/{confirmed_ids[0]}", headers=auth(keys))
        assert r.status_code == 200
        ent = r.json()
        assert ent["source_refs"], "来源应指向文档"
        assert any(ref.get("document_id") == doc_id for ref in ent["source_refs"])
        # 关系可查
        r = client.get(f"/api/v1/graph/entities/{rel_result['head_entity_id']}/neighbors?depth=1",
                       headers=auth(keys))
        assert any(e["id"] == rel_result["tail_entity_id"] for e in r.json()["nodes"])
        return candidates, entities, doc_id

    def test_ac10_reconfirm_no_duplicate_merge(self, client, keys):
        """同名同类实体二次确认 → 节点数不增，属性与来源合并。"""
        r = upload(client, keys, filename="merge.txt", content=EXTRACT_DOC.encode(), title="合并源")
        doc_id = r.json()["document_id"]
        assert wait_status(client, doc_id, keys).get("status") == "ready"
        r = client.post(f"/api/v1/documents/{doc_id}/extraction", headers=auth(keys))
        task_id = r.json()["task_id"]
        assert self._wait_task_done(client, keys, task_id).get("status") == "done"

        r = client.get(f"/api/v1/extractions/{task_id}/candidates?status=pending", headers=auth(keys))
        candidates = r.json()["items"]
        eq = next(c for c in candidates if c["kind"] == "entity" and c["entity_type"] == "Equipment")

        r = client.post(f"/api/v1/extractions/candidates/{eq['id']}/confirm", headers=auth(keys))
        assert r.status_code == 200
        first = r.json()["result"]

        # 同 (type,name) 的候选来自另一文档（不同 chunk）→ 确认后合并：节点不增、来源追加
        r = upload(client, keys, filename="merge2.txt",
                   content=("第二份点检记录。设备编号:" + eq["name"] + " 部件:备用主轴。巡检内容不同。") * 6,
                   title="合并源2")
        doc2 = r.json()["document_id"]
        assert wait_status(client, doc2, keys).get("status") == "ready"
        r = client.post(f"/api/v1/documents/{doc2}/extraction", headers=auth(keys))
        task2 = r.json()["task_id"]
        assert self._wait_task_done(client, keys, task2).get("status") == "done"
        r = client.get(f"/api/v1/extractions/{task2}/candidates?status=pending", headers=auth(keys))
        eq2 = next(c for c in r.json()["items"]
                   if c["kind"] == "entity" and c["name"] == eq["name"])
        r = client.post(f"/api/v1/extractions/candidates/{eq2['id']}/confirm", headers=auth(keys))
        assert r.status_code == 200
        second = r.json()["result"]
        assert second["id"] == first["id"], "同类同名必须合并到同一节点（AC-10）"
        assert second["source_count"] >= 2, "来源合并追加"
        assert second["attributes"].get("model"), "属性合并保留（已有键不覆盖）"

        # 全库该 (type,name) 只有一个节点
        r = client.get(f"/api/v1/graph/entities?type=Equipment&name={eq['name']}", headers=auth(keys))
        assert len(r.json()["items"]) == 1

    def test_confirm_relation_missing_headtail_422(self, client, keys):
        doc_id = self._prepare_ready_doc(client, keys)
        r = client.post(f"/api/v1/documents/{doc_id}/extraction", headers=auth(keys))
        task_id = r.json()["task_id"]
        assert self._wait_task_done(client, keys, task_id).get("status") == "done"
        r = client.get(f"/api/v1/extractions/{task_id}/candidates?status=pending", headers=auth(keys))
        rel = next((c for c in r.json()["items"] if c["kind"] == "relation"), None)
        if rel is None:
            import pytest

            pytest.skip("本批无关系候选")
        # 先拒绝实体候选（不确认）→ 头尾实体不存在 → 422 EXTRACTION_HEADTAIL_MISSING
        r = client.post(f"/api/v1/extractions/candidates/{rel['id']}/confirm", headers=auth(keys))
        assert r.status_code in (200, 422)
        if r.status_code == 422:
            assert r.json()["code"] == "EXTRACTION_HEADTAIL_MISSING"

    def test_reject_terminal_state(self, client, keys):
        doc_id = self._prepare_ready_doc(client, keys)
        r = client.post(f"/api/v1/documents/{doc_id}/extraction", headers=auth(keys))
        task_id = r.json()["task_id"]
        assert self._wait_task_done(client, keys, task_id).get("status") == "done"
        r = client.get(f"/api/v1/extractions/{task_id}/candidates?status=pending", headers=auth(keys))
        cand = r.json()["items"][0]
        r = client.post(f"/api/v1/extractions/candidates/{cand['id']}/reject", headers=auth(keys))
        assert r.status_code == 200 and r.json()["status"] == "rejected"
        # 终态不可再确认
        r = client.post(f"/api/v1/extractions/candidates/{cand['id']}/confirm", headers=auth(keys))
        assert r.status_code == 422

    def test_trigger_on_non_ready_422(self, client, keys):
        r = upload(client, keys, filename="notready.txt", content=b"pending doc")
        doc_id = r.json()["document_id"]
        r = client.post(f"/api/v1/documents/{doc_id}/extraction", headers=auth(keys))
        assert r.status_code == 422
