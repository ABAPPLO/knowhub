"""AC-13 / AC-14 / AC-15：流程版本并存、引用校验、步骤级命中。"""

from __future__ import annotations

from conftest import auth, upload, wait_status

CODE = "IT-FLOW"


def _steps_v1(doc_id: str | None, entity_id: str | None) -> list[dict]:
    steps = [
        {"seq": 1, "name": "开机准备", "description": "检查油位与电源"},
        {"seq": 2, "name": "运行巡检", "description": "记录排气压力"},
        {"seq": 3, "name": "停机复位", "description": "关闭阀门归档记录"},
    ]
    if doc_id:
        steps[0]["document_ids"] = [doc_id]
    if entity_id:
        steps[1]["entity_ids"] = [entity_id]
    return steps


class TestProcesses:
    def _refs(self, client, keys) -> tuple[str, str]:
        r = upload(client, keys, filename="proc-ref.txt", content="流程引用文档。".encode())
        doc_id = r.json()["document_id"]
        wait_status(client, doc_id, keys)
        r = client.post("/api/v1/graph/import", headers=auth(keys), json={
            "entities": [{"type": "Equipment", "name": "PROC-REF-EQ"}], "relations": []})
        assert r.status_code == 201
        r = client.get("/api/v1/graph/entities?type=Equipment&name=PROC-REF-EQ", headers=auth(keys))
        entity_id = r.json()["items"][0]["id"]
        return doc_id, entity_id

    def test_ac13_versions_coexist_and_default_latest(self, client, keys):
        doc_id, entity_id = self._refs(client, keys)
        r = client.post("/api/v1/processes", headers=auth(keys), json={
            "code": CODE, "name": "巡检流程", "version": 1, "steps": _steps_v1(doc_id, entity_id)})
        assert r.status_code == 201, r.text
        v1 = r.json()
        assert v1["version"] == 1 and v1["latest"] is True

        r = client.post("/api/v1/processes", headers=auth(keys), json={
            "code": CODE, "name": "巡检流程", "steps": [
                {"seq": 1, "name": "开机准备V2", "description": "升级版准备"},
                {"seq": 2, "name": "运行巡检V2", "description": "升级版巡检"},
                {"seq": 3, "name": "停机复位V2", "description": "升级版复位"},
            ]})
        assert r.status_code == 201, r.text
        v2 = r.json()
        assert v2["version"] == 2, "不传 version 时自动 max+1（D-流程版本号）"

        # 两版本并存可查
        r = client.get(f"/api/v1/processes?code={CODE}", headers=auth(keys, "reader"))
        items = r.json()["items"]
        assert {p["version"] for p in items} == {1, 2}
        latest_flags = {p["version"]: p["latest"] for p in items}
        assert latest_flags[2] is True and latest_flags[1] is False

        # 指定 version 取回 v1
        r = client.post("/api/v1/search/processes", headers=auth(keys, "reader"),
                        json={"query": "开机准备", "code": CODE, "version": 1})
        assert r.status_code == 200
        items = r.json()["items"]
        assert items and items[0]["version"] == 1

    def test_ac14_validation(self, client, keys):
        # 引用不存在 document_id → 422
        r = client.post("/api/v1/processes", headers=auth(keys), json={
            "code": "BAD-1", "name": "x", "steps": [
                {"seq": 1, "name": "a", "document_ids": ["doc_nonexistent0000000000000000"]}]})
        assert r.status_code == 422
        body = r.json()
        assert body["code"] == "PROCESS_INVALID_REFERENCE"
        assert "doc_nonexistent" in str(body["details"])
        # 引用不存在 entity_id → 422
        r = client.post("/api/v1/processes", headers=auth(keys), json={
            "code": "BAD-2", "name": "x", "steps": [
                {"seq": 1, "name": "a", "entity_ids": ["ent_nonexistent000000000000000"]}]})
        assert r.status_code == 422
        # seq 重复 → 422 DUPLICATE_STEP_ORDER
        r = client.post("/api/v1/processes", headers=auth(keys), json={
            "code": "BAD-3", "name": "x", "steps": [
                {"seq": 1, "name": "a"}, {"seq": 1, "name": "b"}]})
        assert r.status_code == 422
        assert r.json()["code"] == "DUPLICATE_STEP_ORDER"
        # 显式版本冲突 → 409
        r = client.post("/api/v1/processes", headers=auth(keys), json={
            "code": CODE, "name": "x", "version": 1, "steps": [{"seq": 1, "name": "a"}]})
        assert r.status_code == 409
        assert r.json()["code"] == "PROCESS_VERSION_CONFLICT"

    def test_ac15_step_keyword_search(self, client, keys):
        doc_id, entity_id = self._refs(client, keys)
        r = client.post("/api/v1/processes", headers=auth(keys), json={
            "code": "AC15-FLOW", "name": "流程甲", "steps": _steps_v1(doc_id, entity_id)})
        assert r.status_code == 201
        # 按步骤内容关键字（description 中的词）检索 → 返回流程 + matched_steps 定位
        r = client.post("/api/v1/search/processes", headers=auth(keys, "reader"),
                        json={"query": "排气压力"})
        assert r.status_code == 200
        items = r.json()["items"]
        hit = next(p for p in items if p["code"] == "AC15-FLOW")
        assert hit["matched_steps"], "命中步骤定位"
        assert hit["matched_steps"][0]["seq"] == 2
        # 按流程名检索也命中
        r = client.post("/api/v1/search/processes", headers=auth(keys, "reader"),
                        json={"query": "流程甲"})
        assert any(p["code"] == "AC15-FLOW" for p in r.json()["items"])
