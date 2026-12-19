"""AC-7 / AC-9 / AC-11 / AC-12：本体导入导出等价、本体校验、图遍历、被引用类型删除。"""

from __future__ import annotations

import pytest

from conftest import auth


def _make_ontology(client, headers: dict, prefix: str) -> None:
    for name in (f"{prefix}A", f"{prefix}B"):
        r = client.post("/api/v1/ontology/entity-types", headers=headers,
                        json={"name": name, "display_name": name, "attributes": [
                            {"name": "code", "type": "string", "required": True}]})
        assert r.status_code in (201, 422), r.text  # 422=已存在（重复运行）
    r = client.post("/api/v1/ontology/relation-types", headers=headers,
                    json={"name": f"{prefix}_r", "head_type": f"{prefix}A", "tail_type": f"{prefix}B"})
    assert r.status_code in (201, 422)


def canonical(payload):
    """规范化比较：忽略时间戳与 builtin 标记，列表排序。"""

    def canon(obj):
        if isinstance(obj, list):
            return sorted((canon(x) for x in obj), key=json_dumps)
        if isinstance(obj, dict):
            return {k: canon(v) for k, v in sorted(obj.items())
                    if k not in ("created_at", "updated_at", "builtin")}
        return obj

    return canon(payload)


class TestOntology:
    def test_ac7_export_import_equivalence_clean_instance(self, client, keys):
        """AC-7 严格语义：干净实例上 导出 → 导入（全量替换）→ 再导出 等价。"""
        import httpx

        from conftest import ADMIN_KEY, _reset_database, _start_uvicorn, _stop_uvicorn

        _reset_database("knowhub_it_ac7")
        base, server = _start_uvicorn(
            "postgresql+asyncpg://knowhub@127.0.0.1:5433/knowhub_it_ac7",
            embedding_url=None, extraction_url=None)
        h = {"X-API-Key": ADMIN_KEY}
        try:
            _make_ontology(httpx.Client(base_url=base, timeout=30), h, "Eq")
            exported = httpx.get(base + "/api/v1/ontology", headers=h).json()

            r = httpx.put(base + "/api/v1/ontology", headers=h, json={
                "entity_types": [
                    {"name": et["name"], "display_name": et["display_name"],
                     "attributes": et["attributes"]}
                    for et in exported["entity_types"]
                ],
                "relation_types": [
                    {"name": rt["name"], "display_name": rt["display_name"],
                     "head_type": rt["head_type"], "tail_type": rt["tail_type"]}
                    for rt in exported["relation_types"]
                ],
            })
            assert r.status_code == 200, r.text
            re_exported = httpx.get(base + "/api/v1/ontology", headers=h).json()
            assert canonical(exported) == canonical(re_exported), "导出 → 导入 → 再导出应等价"
        finally:
            _stop_uvicorn(server)

    def test_ac7_import_rejected_when_graph_nonempty(self, client, keys):
        r = client.post("/api/v1/graph/import", headers=auth(keys), json={
            "entities": [{"type": "Equipment", "name": "IMP-GUARD-EQ"}],
            "relations": [],
        })
        assert r.status_code == 201
        r = client.put("/api/v1/ontology", headers=auth(keys), json={
            "entity_types": [{"name": "X", "attributes": []}], "relation_types": []})
        assert r.status_code == 409
        assert r.json()["code"] == "ONTOLOGY_IMPORT_NOT_EMPTY"

    def test_ac12_delete_referenced_type_rejected(self, client, keys):
        r = client.post("/api/v1/graph/import", headers=auth(keys), json={
            "entities": [{"type": "Equipment", "name": "DEL-GUARD-EQ"}], "relations": []})
        assert r.status_code == 201
        r = client.delete("/api/v1/ontology/entity-types/Equipment", headers=auth(keys))
        assert r.status_code == 409
        body = r.json()
        assert body["code"] == "ONTOLOGY_TYPE_IN_USE"
        ref = body["details"]["referenced_by"]
        assert ref["graph_entities"]["count"] >= 1
        assert ref["graph_entities"]["sample_ids"]
        # 未被引用的自定义类型可删除
        r = client.post("/api/v1/ontology/entity-types", headers=auth(keys),
                        json={"name": "FreeType", "attributes": []})
        assert r.status_code in (201, 422)
        r = client.delete("/api/v1/ontology/entity-types/FreeType", headers=auth(keys))
        assert r.status_code == 200

    def test_builtin_ontology_seeded(self, client, keys):
        exported = client.get("/api/v1/ontology", headers=auth(keys)).json()
        names = {et["name"] for et in exported["entity_types"]}
        assert {"Equipment", "Component", "Fault", "ProcessParameter", "Operation", "Document"} <= names


class TestGraphWriteValidation:
    def test_ac9_unknown_entity_type_422_with_details(self, client, keys):
        r = client.post("/api/v1/graph/import", headers=auth(keys), json={
            "entities": [{"type": "NoSuchType", "name": "x"}], "relations": []})
        assert r.status_code == 422
        body = r.json()
        assert body["code"] == "ONTOLOGY_VIOLATION"
        assert body["details"]["violations"][0]["field"] == "type"

    def test_ac9_head_tail_constraint_422(self, client, keys):
        # has_component 头类型必须 Equipment；用 Document 违反
        r = client.post("/api/v1/graph/import", headers=auth(keys), json={
            "entities": [{"type": "Document", "name": "BAD-DOC"}],
            "relations": [
                {"relation_type": "has_component",
                 "head": {"type": "Document", "name": "BAD-DOC"},
                 "tail": {"type": "Document", "name": "BAD-DOC"}}],
        })
        assert r.status_code == 422
        body = r.json()
        assert body["code"] == "ONTOLOGY_VIOLATION"
        fields = {v["field"] for v in body["details"]["violations"]}
        assert fields == {"head_type", "tail_type"}

    def test_unknown_relation_type_422(self, client, keys):
        r = client.post("/api/v1/graph/import", headers=auth(keys), json={
            "entities": [{"type": "Equipment", "name": "REL-EQ"}],
            "relations": [
                {"relation_type": "no_such_rel",
                 "head": {"type": "Equipment", "name": "REL-EQ"},
                 "tail": {"type": "Equipment", "name": "REL-EQ"}}]})
        assert r.status_code == 422
        assert r.json()["details"]["violations"][0]["field"] == "relation_type"

    def test_single_transaction_all_or_nothing(self, client, keys):
        """FR-4.5 整体单事务：第二条违规 → 第一条也不落库。"""
        r = client.post("/api/v1/graph/import", headers=auth(keys), json={
            "entities": [
                {"type": "Equipment", "name": "TX-OK-EQ"},
                {"type": "BadType", "name": "TX-BAD"},
            ],
            "relations": []})
        assert r.status_code == 422
        r = client.get("/api/v1/graph/entities?type=Equipment&name=TX-OK-EQ", headers=auth(keys))
        assert all(e["name"] != "TX-OK-EQ" for e in r.json()["items"])


class TestGraphTraversal:
    def _build_chain(self, client, keys) -> tuple[str, str]:
        """A —has_component→ B —has_fault→ C（builtin 本体）。"""
        names = {"eq": "TRAV-EQ", "part": "TRAV-PART", "fault": "TRAV-FAULT"}
        r = client.post("/api/v1/graph/import", headers=auth(keys), json={
            "entities": [
                {"type": "Equipment", "name": names["eq"]},
                {"type": "Component", "name": names["part"]},
                {"type": "Fault", "name": names["fault"]},
            ],
            "relations": [
                {"relation_type": "has_component",
                 "head": {"type": "Equipment", "name": names["eq"]},
                 "tail": {"type": "Component", "name": names["part"]}},
                {"relation_type": "has_fault",
                 "head": {"type": "Component", "name": names["part"]},
                 "tail": {"type": "Fault", "name": names["fault"]}},
            ]})
        assert r.status_code == 201, r.text
        ids = {}
        for t, n in names.items():
            r = client.get(f"/api/v1/graph/entities?type={'Equipment' if t=='eq' else 'Component' if t=='part' else 'Fault'}",
                           headers=auth(keys, "reader"))
            ids[t] = next(e["id"] for e in r.json()["items"] if e["name"] == n)
        return ids["eq"], ids["fault"]

    def test_ac11_two_hop_neighbors_and_path(self, client, keys):
        a_id, c_id = self._build_chain(client, keys)
        # 2 跳邻居含 C
        r = client.get(f"/api/v1/graph/entities/{a_id}/neighbors?depth=2", headers=auth(keys, "reader"))
        assert r.status_code == 200
        body = r.json()
        node_ids = [n["id"] for n in body["nodes"]]
        assert c_id in node_ids
        # FR-5.3：节点带 type、边带 relation_type
        assert all("type" in n for n in body["nodes"])
        assert all("relation_type" in e for e in body["edges"])
        rel_types = {e["relation_type"] for e in body["edges"]}
        assert {"has_component", "has_fault"} <= rel_types
        # 1 跳不含 C（深度正确性）
        r = client.get(f"/api/v1/graph/entities/{a_id}/neighbors?depth=1", headers=auth(keys, "reader"))
        assert c_id not in [n["id"] for n in r.json()["nodes"]]
        # 关系类型过滤
        r = client.get(f"/api/v1/graph/entities/{a_id}/neighbors?depth=2&relation_types=has_component",
                       headers=auth(keys, "reader"))
        assert c_id not in [n["id"] for n in r.json()["nodes"]]
        # 两点路径
        r = client.get(f"/api/v1/graph/paths?from_id={a_id}&to_id={c_id}", headers=auth(keys, "reader"))
        assert r.status_code == 200
        body = r.json()
        assert body["found"] is True and body["hops"] == 2
        assert [n["id"] for n in body["nodes"]][0] == a_id and body["nodes"][-1]["id"] == c_id
        assert len(body["edges"]) == 2 and all("relation_type" in e for e in body["edges"])
        # 局部子图
        r = client.get(f"/api/v1/graph/subgraph?root_id={a_id}&depth=2&max_nodes=10",
                       headers=auth(keys, "reader"))
        assert r.status_code == 200
        assert c_id in [n["id"] for n in r.json()["nodes"]]

    def test_path_not_found(self, client, keys):
        a_id, c_id = self._build_chain(client, keys)
        r = client.get(f"/api/v1/graph/paths?from_id={c_id}&to_id={a_id}", headers=auth(keys, "reader"))
        assert r.status_code == 200 and r.json()["found"] is False

    def test_fr51_entity_search_fuzzy(self, client, keys):
        self._build_chain(client, keys)
        r = client.post("/api/v1/search/graph/entities", headers=auth(keys, "reader"),
                        json={"query": "TRAV", "top_k": 10})
        assert r.status_code == 200
        items = r.json()["items"]
        assert items, "模糊检索应命中"
        first = items[0]
        assert {"id", "type", "name", "source_count"} <= set(first)

    def test_entity_delete_with_edges_409_force_cascade(self, client, keys):
        a_id, c_id = self._build_chain(client, keys)
        r = client.delete(f"/api/v1/graph/entities/{a_id}", headers=auth(keys))
        assert r.status_code == 409  # 带边拒绝
        r = client.delete(f"/api/v1/graph/entities/{a_id}?force=true", headers=auth(keys))
        assert r.status_code == 200
        r = client.get(f"/api/v1/graph/entities/{a_id}", headers=auth(keys))
        assert r.status_code == 404


def json_dumps(x) -> str:
    import json

    return json.dumps(x, ensure_ascii=False, sort_keys=True, default=str)
