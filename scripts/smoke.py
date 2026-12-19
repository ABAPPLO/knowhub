#!/usr/bin/env python3
"""A3 冒烟脚本：对运行中的 knowhub 栈跑核心路径断言，逐项输出 PASS/FAIL（交付证据）。

用法：
  python scripts/smoke.py --base-url http://localhost:8000 --admin-key kh_xxx

覆盖：AC-1/2/3/4/6/11/13/15/16 核心路径 + 统一错误结构。
性能项（AC-20/NFR-P*）不在本脚本断言范围 —— 一律由 scripts/bench.py 在真实端点环境实测。
"""

from __future__ import annotations

import argparse
import io
import json
import sys
import time
import urllib.error
import urllib.request

REQUIRED_OPENAPI_PATHS = [
    "/api/v1/documents",
    "/api/v1/documents/{document_id}",
    "/api/v1/search/rag",
    "/api/v1/search/processes",
    "/api/v1/ontology",
    "/api/v1/ontology/entity-types",
    "/api/v1/ontology/relation-types",
    "/api/v1/graph/import",
    "/api/v1/graph/entities",
    "/api/v1/graph/entities/{entity_id}",
    "/api/v1/graph/entities/{entity_id}/neighbors",
    "/api/v1/graph/paths",
    "/api/v1/graph/subgraph",
    "/api/v1/search/graph/entities",
    "/api/v1/documents/{document_id}/extraction",
    "/api/v1/extractions/{task_id}/candidates",
    "/api/v1/extractions/candidates/{candidate_id}/confirm",
    "/api/v1/extractions/candidates/{candidate_id}/reject",
    "/api/v1/processes",
    "/api/v1/tasks",
    "/api/v1/api-keys",
    "/healthz",
    "/readyz",
    "/metrics",
]


class Smoke:
    def __init__(self, base_url: str, admin_key: str) -> None:
        self.base = base_url.rstrip("/")
        self.admin_key = admin_key
        self.results: list[tuple[bool, str, str]] = []

    # ---------------- 基础 HTTP ----------------
    def request(self, method: str, path: str, *, api_key: str | None = None, body: dict | None = None,
                raw: bytes | None = None, content_type: str = "application/json",
                headers: dict | None = None) -> tuple[int, dict | bytes]:
        url = self.base + path
        data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
        req = urllib.request.Request(url, data=data, method=method)
        req.add_header("Content-Type", content_type)
        if api_key:
            req.add_header("X-API-Key", api_key)
        for k, v in (headers or {}).items():
            req.add_header(k, v)
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                payload = resp.read()
                try:
                    return resp.status, json.loads(payload or b"{}")
                except json.JSONDecodeError:
                    return resp.status, payload
        except urllib.error.HTTPError as exc:
            payload = exc.read()
            try:
                return exc.code, json.loads(payload or b"{}")
            except json.JSONDecodeError:
                return exc.code, payload

    def check(self, name: str, ok: bool, detail: str = "") -> bool:
        self.results.append((ok, name, detail))
        print(f"{'PASS' if ok else 'FAIL'}  {name}" + (f"  —— {detail}" if detail and not ok else ""))
        return ok

    # ---------------- 冒烟步骤 ----------------
    def run(self) -> int:
        t0 = time.time()
        # 健康与就绪
        status, body = self.request("GET", "/healthz")
        self.check("healthz 200", status == 200, f"status={status}")
        status, body = self.request("GET", "/readyz")
        self.check("readyz 200（自举完成）", status == 200, f"status={status} body={body}")

        # AC-16 OpenAPI 覆盖
        status, spec = self.request("GET", "/openapi.json")
        if status != 200:
            self.check("AC-16 openapi.json 可获取", False, f"status={status}")
        else:
            missing = [p for p in REQUIRED_OPENAPI_PATHS if p not in spec.get("paths", {})]
            self.check("AC-16 OpenAPI 覆盖 P0/P1 端点", not missing, f"missing={missing}")

        # 统一错误结构
        status, body = self.request("GET", "/api/v1/documents/doc_nonexistent", api_key=self.admin_key)
        ok = status == 404 and isinstance(body, dict) and body.get("code") == "DOCUMENT_NOT_FOUND" and "request_id" in body
        self.check("统一错误结构 {code,message,request_id}", ok, f"status={status} body={body}")

        # AC-6 RBAC
        status, _ = self.request("POST", "/api/v1/search/rag", body={"query": "x"})
        self.check("AC-6 无 Key → 401", status == 401, f"status={status}")
        status, body = self.request("POST", "/api/v1/api-keys", api_key=self.admin_key, body={"role": "reader"})
        reader_key = body.get("api_key", "") if status == 201 else ""
        self.check("admin 创建 reader Key（完整 Key 仅一次回显）", status == 201 and reader_key.startswith("kh_"), f"status={status}")
        status, body = self.request("POST", "/api/v1/api-keys", api_key=self.admin_key, body={"role": "curator"})
        curator_key = body.get("api_key", "") if status == 201 else ""
        self.check("admin 创建 curator Key", status == 201 and curator_key.startswith("kh_"), f"status={status}")

        # AC-1 上传（txt）+ 不支持格式
        boundary = "----khsmoke"
        txt = "空压机巡检规范：设备编号:SMOKE-EQ-01 部件:主轴电机。每日检查轴承温度与油位，异常时停机检修。".encode()
        form = (
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"smoke.txt\"\r\n"
            f"Content-Type: text/plain\r\n\r\n".encode()
            + txt
            + f"\r\n--{boundary}\r\nContent-Disposition: form-data; name=\"title\"\r\n\r\n冒烟文档\r\n".encode()
            + f"--{boundary}\r\nContent-Disposition: form-data; name=\"department\"\r\n\r\nsmoke-dept\r\n".encode()
            + f"--{boundary}--\r\n".encode()
        )
        status, body = self.request(
            "POST", "/api/v1/documents", api_key=curator_key, raw=form,
            content_type=f"multipart/form-data; boundary={boundary}",
        )
        doc_id = body.get("document_id", "")
        self.check("AC-1 curator 上传 txt → 201", status == 201 and doc_id.startswith("doc_"), f"status={status} body={body}")

        bad = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"bad.xyz\"\r\n"
               f"Content-Type: application/octet-stream\r\n\r\nx\r\n--{boundary}--\r\n").encode()
        assert isinstance(bad, bytes)
        status, body = self.request(
            "POST", "/api/v1/documents", api_key=curator_key, raw=bad,
            content_type=f"multipart/form-data; boundary={boundary}",
        )
        self.check("AC-1 不支持扩展名 → 415 UNSUPPORTED_FILE_TYPE",
                   status == 415 and body.get("code") == "UNSUPPORTED_FILE_TYPE", f"status={status} body={body}")

        # 等待 ready（worker 异步）
        ready = False
        for _ in range(60):
            status, body = self.request("GET", f"/api/v1/documents/{doc_id}", api_key=curator_key)
            if status == 200 and body.get("status") == "ready":
                ready = True
                break
            if status == 200 and body.get("status") == "failed":
                break
            time.sleep(1)
        self.check("AC-1 文档异步管道 → ready", ready, f"status={body.get('status') if status == 200 else status}")

        # AC-2 检索命中 + 出处
        status, body = self.request("POST", "/api/v1/search/rag", api_key=reader_key,
                                    body={"query": "轴承温度巡检", "top_k": 5})
        items = body.get("items", [])
        hit = [i for i in items if i.get("document_id") == doc_id]
        ok = status == 200 and hit and all(k in hit[0] for k in ("document_id", "char_start", "char_end"))
        self.check("AC-2 检索命中含出处（char_start/end）", ok, f"status={status} items={len(items)}")

        # AC-3 部门过滤
        status, body = self.request("POST", "/api/v1/search/rag", api_key=reader_key,
                                    body={"query": "巡检", "filters": {"department": "no-such-dept"}})
        self.check("AC-3 部门过滤 → 空结果", status == 200 and body.get("items") == [], f"status={status}")

        # AC-11 图遍历
        self.request("POST", "/api/v1/ontology/entity-types", api_key=curator_key,
                     body={"name": "SmokeA", "display_name": "A"})
        self.request("POST", "/api/v1/ontology/entity-types", api_key=curator_key,
                     body={"name": "SmokeB", "display_name": "B"})
        self.request("POST", "/api/v1/ontology/entity-types", api_key=curator_key,
                     body={"name": "SmokeC", "display_name": "C"})
        self.request("POST", "/api/v1/ontology/relation-types", api_key=curator_key,
                     body={"name": "smoke_link", "head_type": "SmokeA", "tail_type": "SmokeB"})
        status, body = self.request("POST", "/api/v1/graph/import", api_key=curator_key, body={
            "entities": [{"type": "SmokeA", "name": "a1"}, {"type": "SmokeB", "name": "b1"},
                         {"type": "SmokeC", "name": "c1"}],
            "relations": [{"relation_type": "smoke_link", "head": {"type": "SmokeA", "name": "a1"},
                           "tail": {"type": "SmokeB", "name": "b1"}}],
        })
        imported = status == 201
        # a1 → b1（smoke_link）；b1→c1 需要 smoke_link2
        self.request("POST", "/api/v1/ontology/relation-types", api_key=curator_key,
                     body={"name": "smoke_link2", "head_type": "SmokeB", "tail_type": "SmokeC"})
        status, body = self.request("POST", "/api/v1/graph/import", api_key=curator_key, body={
            "entities": [],
            "relations": [{"relation_type": "smoke_link2", "head": {"type": "SmokeB", "name": "b1"},
                           "tail": {"type": "SmokeC", "name": "c1"}}],
        })
        status, body = self.request("GET", "/api/v1/graph/entities?type=SmokeA", api_key=reader_key)
        a1 = body.get("items", [{}])[0].get("id", "") if status == 200 and body.get("items") else ""
        status, body = self.request("GET", f"/api/v1/graph/entities?type=SmokeC", api_key=reader_key)
        c1 = body.get("items", [{}])[0].get("id", "") if status == 200 and body.get("items") else ""
        status, body = self.request("GET", f"/api/v1/graph/entities/{a1}/neighbors?depth=2", api_key=reader_key)
        ids = [n.get("id") for n in body.get("nodes", [])]
        edges_have_type = all("relation_type" in e for e in body.get("edges", []))
        self.check("AC-11 2 跳邻居含 C 且边带 relation_type", c1 in ids and edges_have_type,
                   f"nodes={ids}")
        status, body = self.request("GET", f"/api/v1/graph/paths?from_id={a1}&to_id={c1}", api_key=reader_key)
        self.check("AC-11 两点路径返回", status == 200 and body.get("found") is True, f"body={body}")

        # AC-13/15 流程（code 加时戳，重复运行不冲突）
        flow_code = f"SMOKE-FLOW-{int(time.time())}"
        status, body = self.request("POST", "/api/v1/processes", api_key=curator_key, body={
            "code": flow_code, "name": "冒烟流程", "version": 1,
            "steps": [{"seq": 1, "name": "准备", "document_ids": [doc_id] if ready else [], "entity_ids": []},
                      {"seq": 2, "name": "执行巡检"}, {"seq": 3, "name": "复位"}],
        })
        v1_ok = status == 201
        status, body = self.request("POST", "/api/v1/processes", api_key=curator_key, body={
            "code": flow_code, "name": "冒烟流程v2", "steps": [{"seq": 1, "name": "准备v2"},
                                                           {"seq": 2, "name": "执行巡检v2"}, {"seq": 3, "name": "复位"}],
        })
        v2_ok = status == 201
        status, body = self.request("POST", "/api/v1/search/processes", api_key=reader_key,
                                    body={"query": "执行巡检v2", "code": flow_code})
        items = body.get("items", [])
        ok = v1_ok and v2_ok and items and items[0].get("version") == 2 and items[0].get("latest") is True \
             and items[0].get("matched_steps")
        self.check("AC-13/15 流程版本并存 + 步骤命中定位", ok, f"v1={v1_ok} v2={v2_ok} items={items[:1]}")

        # AC-4 删除 → 不命中 + 404
        status, _ = self.request("DELETE", f"/api/v1/documents/{doc_id}", api_key=curator_key)
        status, body = self.request("GET", f"/api/v1/documents/{doc_id}", api_key=curator_key)
        deleted_404 = status == 404
        status, body = self.request("POST", "/api/v1/search/rag", api_key=reader_key,
                                    body={"query": "轴承温度巡检"})
        no_hit = all(i.get("document_id") != doc_id for i in body.get("items", []))
        self.check("AC-4 删除后详情 404 + 检索即刻不命中", deleted_404 and no_hit,
                   f"404={deleted_404} no_hit={no_hit}")

        # MCP 端点鉴权（详细工具调用断言在集成测试）
        status, body = self.request("POST", "/mcp", api_key=None, body={},
                                    headers={"Accept": "application/json, text/event-stream"})
        self.check("MCP /mcp 无 Key → 401（与 REST 同鉴权）", status == 401, f"status={status}")

        passed = sum(1 for ok, _, _ in self.results if ok)
        total = len(self.results)
        print(f"\n=== smoke: {passed}/{total} passed, {time.time() - t0:.1f}s ===")
        return 0 if passed == total else 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://localhost:8000")
    parser.add_argument("--admin-key", required=True, help="admin 角色的 X-API-Key")
    args = parser.parse_args()
    return Smoke(args.base_url, args.admin_key).run()


if __name__ == "__main__":
    sys.exit(main())
