"""图谱合并语义（AC-10 逻辑锚点）与本体校验（FR-4.4 语义）。"""

from __future__ import annotations

from knowhub.services.graph import merge_aliases, merge_attributes, merge_source_refs


class TestMergeSemantics:
    def test_aliases_union_preserves_order_and_dedupes(self):
        assert merge_aliases(["a", "b"], ["b", "c", ""]) == ["a", "b", "c"]
        assert merge_aliases([], ["x"]) == ["x"]
        assert merge_aliases(["x"], []) == ["x"]

    def test_attributes_key_level_union_existing_not_overwritten(self):
        existing = {"model": "旧型号", "code": "E-01"}
        incoming = {"model": "新型号", "weight": "10kg"}
        merged = merge_attributes(existing, incoming)
        assert merged == {"model": "旧型号", "code": "E-01", "weight": "10kg"}  # 已有键不覆盖
        assert existing == {"model": "旧型号", "code": "E-01"}  # 原字典不被改写

    def test_source_refs_dedupe_by_document_chunk(self):
        existing = [{"document_id": "d1", "chunk_id": "c1"}, {"document_id": "d2", "chunk_id": None}]
        incoming = [{"document_id": "d1", "chunk_id": "c1"}, {"document_id": "d1", "chunk_id": "c2"}]
        merged = merge_source_refs(existing, incoming)
        assert len(merged) == 3
        assert {"document_id": "d1", "chunk_id": "c2"} in merged

    def test_merging_twice_is_idempotent(self):
        """AC-10：二次合并节点数不增、结果稳定。"""
        base_attrs = {"code": "E-01"}
        src = [{"document_id": "d1", "chunk_id": "c1"}]
        once = merge_source_refs(src, src)
        twice = merge_source_refs(once, src)
        assert once == twice
        assert merge_attributes(merge_attributes(base_attrs, {"code": "X"}), {"code": "X"}) == {"code": "E-01"}


class TestOntologySeedContent:
    def test_builtin_ontology_complete_and_consistent(self):
        """内置本体（FR-3.4）：六实体类型 + 六关系类型，头尾类型都在实体类型集合内。"""
        from knowhub.services.ontology import BUILTIN_ENTITY_TYPES, BUILTIN_RELATION_TYPES

        names = {t["name"] for t in BUILTIN_ENTITY_TYPES}
        assert {"Equipment", "Component", "Fault", "ProcessParameter", "Operation", "Document"} <= names
        for rt in BUILTIN_RELATION_TYPES:
            assert rt["head_type"] in names, rt
            assert rt["tail_type"] in names, rt
        assert len(BUILTIN_RELATION_TYPES) == 6

    def test_relation_pair_is_chainable_for_traversal(self):
        """验收用链路能力自检：Equipment→Component→Fault 可构成 A—r→B—r→C。"""
        from knowhub.services.ontology import BUILTIN_RELATION_TYPES as R

        has_component = next(r for r in R if r["name"] == "has_component")
        has_fault = next(r for r in R if r["name"] == "has_fault")
        assert has_component["tail_type"] == has_fault["head_type"]
