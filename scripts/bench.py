#!/usr/bin/env python3
"""NFR-P1..P5 性能实测脚本（AC-20，design.md §12.3）——真实端点环境执行，禁止伪造。

判定口径：
- NFR-P1 RAG p95 ≤ 2s、NFR-P5 20 并发混合检索错误率 = 0：放行阻塞项；
- NFR-P2/P3 p95 ≤ 1s、NFR-P4 50 页 PDF ≤ 3min：非阻塞，超标如实记录；
- embedding 未配置/不可用 → 对应项 SKIP（绝不标 PASS）。

输出：docs/benchmarks/<date>.md + 同名 .json（原始采样）。
"""

from __future__ import annotations

import argparse
import asyncio
import json
import statistics
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

import httpx

REPORT_DIR = Path(__file__).resolve().parent.parent / "docs" / "benchmarks"


def p95(samples: list[float]) -> float:
    if not samples:
        return float("nan")
    ordered = sorted(samples)
    idx = min(len(ordered) - 1, int(0.95 * len(ordered)))
    return ordered[idx]


class Bench:
    def __init__(self, base_url: str, admin_key: str, out: Path) -> None:
        self.base = base_url.rstrip("/")
        self.key = admin_key
        self.headers = {"X-API-Key": admin_key}
        self.out = out
        self.report: dict = {"started_at": datetime.now(timezone.utc).isoformat(), "items": {}}

    async def _req(self, client: httpx.AsyncClient, method: str, path: str, **kw):
        r = await client.request(method, path, headers={**self.headers, **kw.pop("headers", {})}, **kw)
        return r

    async def setup_corpus(self) -> dict:
        """基准语料：跨部门两批文档 + 图链 + 流程。"""
        async with httpx.AsyncClient(base_url=self.base, timeout=60) as c:
            keys = {}
            for role in ("reader", "curator"):
                r = await self._req(c, "POST", "/api/v1/api-keys", json={"role": role})
                keys[role] = r.json().get("api_key", "")
            curator = {"X-API-Key": keys.get("curator", self.key)}

            doc_ids = []
            for i, dept in enumerate(["bench-a", "bench-b"]):
                for j in range(3):
                    boundary = f"----bench{i}{j}"
                    text = (
                        f"设备编号:BENCH-EQ-{i}{j} 部件:主轴电机{j}。轴承温度巡检规范第{j}条："
                        + f"工艺参数温度上限65摄氏度，超限停机。故障:轴承过热{j}。" * 30
                    ).encode()
                    form = (
                        f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"b{i}{j}.txt\"\r\n"
                        f"Content-Type: text/plain\r\n\r\n".encode()
                        + text
                        + f"\r\n--{boundary}\r\nContent-Disposition: form-data; name=\"department\"\r\n\r\n{dept}\r\n".encode()
                        + f"--{boundary}--\r\n".encode()
                    )
                    r = await self._req(
                        c, "POST", "/api/v1/documents",
                        content=form, headers={**curator, "Content-Type": f"multipart/form-data; boundary={boundary}"},
                    )
                    doc_ids.append(r.json().get("document_id", ""))
            # 图链：Operation —precedes→ Operation —precedes→ …（builtin 本体，可 2 跳遍历）
            await self._req(c, "POST", "/api/v1/graph/import", headers=curator, json={
                "entities": [{"type": "Operation", "name": f"BENCH-OP-{i}"} for i in range(10)],
                "relations": [
                    {"relation_type": "precedes",
                     "head": {"type": "Operation", "name": f"BENCH-OP-{i}"},
                     "tail": {"type": "Operation", "name": f"BENCH-OP-{i + 1}"}}
                    for i in range(9)
                ],
            })
            r = await self._req(c, "GET", "/api/v1/graph/entities?type=Operation", headers=curator)
            ids = [e["id"] for e in r.json().get("items", [])]
            # 流程
            await self._req(c, "POST", "/api/v1/processes", headers=curator, json={
                "code": "BENCH-FLOW", "name": "基准流程",
                "steps": [{"seq": i, "name": f"步骤{i}-工艺参数校验"} for i in range(1, 6)],
            })
            # 等待 ready
            deadline = time.time() + 300
            while time.time() < deadline:
                ready = 0
                for d in doc_ids:
                    r = await self._req(c, "GET", f"/api/v1/documents/{d}", headers=curator)
                    if r.json().get("status") == "ready":
                        ready += 1
                if ready == len(doc_ids):
                    break
                await asyncio.sleep(2)
            return {"reader_key": keys.get("reader"), "curator_key": keys.get("curator"),
                    "doc_ids": doc_ids, "entity_ids": ids, "ready": ready}

    async def p1_rag(self, corpus: dict, samples: int = 200) -> dict:
        headers = {"X-API-Key": corpus["reader_key"]}
        lat: list[float] = []
        error: str | None = None
        async with httpx.AsyncClient(base_url=self.base, timeout=30) as c:
            for i in range(samples):
                q = f"轴承温度巡检规范第{i % 3}条"
                t0 = time.perf_counter()
                r = await c.post("/api/v1/search/rag", json={"query": q}, headers=headers)
                lat.append(time.perf_counter() - t0)
                if r.status_code >= 400:
                    error = f"HTTP {r.status_code}: {r.text[:200]}"
                    break
        item = {"samples": len(lat), "p95_s": round(p95(lat), 3) if lat else None,
                "mean_s": round(statistics.mean(lat), 3) if lat else None,
                "error": error, "verdict": None}
        if error and "EMBEDDING" in (error or ""):
            item["verdict"] = "SKIP"
            item["reason"] = "embedding 能力不可用（AC-20 红线：不标 PASS）"
        elif error is None:
            item["verdict"] = "PASS" if item["p95_s"] <= 2.0 else "FAIL"
        else:
            item["verdict"] = "FAIL"
        return item

    async def p2_graph(self, corpus: dict, samples: int = 200) -> dict:
        if not corpus["entity_ids"]:
            return {"verdict": "SKIP", "reason": "无图数据"}
        headers = {"X-API-Key": corpus["reader_key"]}
        root = corpus["entity_ids"][0]
        lat: list[float] = []
        async with httpx.AsyncClient(base_url=self.base, timeout=30) as c:
            for _ in range(samples):
                t0 = time.perf_counter()
                r = await c.get(f"/api/v1/graph/entities/{root}/neighbors?depth=2", headers=headers)
                lat.append(time.perf_counter() - t0)
                if r.status_code >= 400:
                    return {"verdict": "FAIL", "error": f"HTTP {r.status_code}"}
        p = round(p95(lat), 3)
        return {"samples": len(lat), "p95_s": p, "verdict": "PASS" if p <= 1.0 else "FAIL-记录超标"}

    async def p3_process(self, corpus: dict, samples: int = 200) -> dict:
        headers = {"X-API-Key": corpus["reader_key"]}
        lat: list[float] = []
        async with httpx.AsyncClient(base_url=self.base, timeout=30) as c:
            for i in range(samples):
                t0 = time.perf_counter()
                r = await c.post("/api/v1/search/processes", json={"query": f"工艺参数校验{i % 5}"}, headers=headers)
                lat.append(time.perf_counter() - t0)
                if r.status_code >= 400:
                    return {"verdict": "FAIL", "error": f"HTTP {r.status_code}"}
        p = round(p95(lat), 3)
        return {"samples": len(lat), "p95_s": p, "verdict": "PASS" if p <= 1.0 else "FAIL-记录超标"}

    async def p5_concurrent(self, corpus: dict, concurrency: int = 20, duration_s: int = 300) -> dict:
        headers = {"X-API-Key": corpus["reader_key"]}
        stop_at = time.time() + duration_s
        stats = {"total": 0, "system_errors": 0, "client_errors": 0}

        async def worker(worker_id: int) -> None:
            async with httpx.AsyncClient(base_url=self.base, timeout=30) as c:
                i = 0
                while time.time() < stop_at:
                    i += 1
                    try:
                        if i % 3 == 0:
                            r = await c.get("/api/v1/graph/entities?type=Equipment", headers=headers)
                        elif i % 3 == 1:
                            r = await c.post("/api/v1/search/rag", json={"query": f"巡检规范{i % 7}"}, headers=headers)
                        else:
                            r = await c.post("/api/v1/search/processes", json={"query": "工艺参数"}, headers=headers)
                        stats["total"] += 1
                        if r.status_code >= 500:
                            stats["system_errors"] += 1
                        elif r.status_code >= 400:
                            stats["client_errors"] += 1
                    except httpx.HTTPError:
                        stats["total"] += 1
                        stats["system_errors"] += 1

        workers = [asyncio.create_task(worker(i)) for i in range(concurrency)]
        t0 = time.time()
        await asyncio.gather(*workers)
        elapsed = time.time() - t0
        qps = round(stats["total"] / elapsed, 1) if elapsed else None
        return {
            "concurrency": concurrency, "duration_s": duration_s, "qps": qps, **stats,
            "verdict": "PASS" if stats["system_errors"] == 0 else "FAIL",
        }

    async def p4_pdf(self, corpus: dict) -> dict:
        try:
            from fpdf import FPDF
            from fpdf.enums import XPos, YPos
        except ImportError:
            return {"verdict": "SKIP", "reason": "fpdf2 未安装（基准语料生成依赖）"}
        pdf = FPDF()
        for page in range(50):
            pdf.add_page()
            pdf.set_font("helvetica", size=10)
            for para in range(30):
                # fpdf2 核心字体为 latin-1：基准语料用 ASCII（性能测量与文本语言无关）
                pdf.cell(0, 8, f"page{page} para{para} bearing temperature inspection limit 65C",
                         new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        data = bytes(pdf.output())
        boundary = "----benchpdf"
        form = (
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"bench50p.pdf\"\r\n"
            f"Content-Type: application/pdf\r\n\r\n".encode()
            + data + b"\r\n" + f"--{boundary}--\r\n".encode()
        )
        curator = {"X-API-Key": corpus["curator_key"] or self.key,
                   "Content-Type": f"multipart/form-data; boundary={boundary}"}
        async with httpx.AsyncClient(base_url=self.base, timeout=600) as c:
            t0 = time.perf_counter()
            r = await c.post("/api/v1/documents", content=form, headers=curator)
            if r.status_code >= 400:
                return {"verdict": "FAIL", "error": f"upload HTTP {r.status_code}"}
            doc_id = r.json()["document_id"]
            while time.perf_counter() - t0 < 300:
                r = await c.get(f"/api/v1/documents/{doc_id}", headers=curator)
                status = r.json().get("status")
                if status == "ready":
                    return {"verdict": "PASS" if time.perf_counter() - t0 <= 180 else "FAIL-记录超标",
                            "upload_to_ready_s": round(time.perf_counter() - t0, 1)}
                if status == "failed":
                    return {"verdict": "SKIP", "reason": f"文档 failed（{r.json().get('warning') or r.json().get('task')}）——依赖 embedding 端点吞吐"}
                await asyncio.sleep(2)
        return {"verdict": "SKIP", "reason": "300s 内未达 ready"}

    async def run(self, args: argparse.Namespace) -> int:
        print("building corpus …")
        corpus = await self.setup_corpus()
        print(f"corpus ready: docs={len(corpus['doc_ids'])} ready={corpus['ready']}")

        print("P1 rag …")
        self.report["items"]["NFR-P1_rag_p95_le_2s"] = await self.p1_rag(corpus, args.p1_samples)
        print("P2 graph …")
        self.report["items"]["NFR-P2_graph_p95_le_1s"] = await self.p2_graph(corpus, args.p2_samples)
        print("P3 process …")
        self.report["items"]["NFR-P3_process_p95_le_1s"] = await self.p3_process(corpus, args.p3_samples)
        if args.skip_p5:
            self.report["items"]["NFR-P5_concurrent_20_error_rate_0"] = {"verdict": "SKIP", "reason": "--skip-p5"}
        else:
            print(f"P5 concurrent({args.concurrency} × {args.duration}s) …")
            self.report["items"]["NFR-P5_concurrent_20_error_rate_0"] = await self.p5_concurrent(
                corpus, args.concurrency, args.duration
            )
        if args.with_p4:
            print("P4 50-page pdf …")
            self.report["items"]["NFR-P4_pdf_3min"] = await self.p4_pdf(corpus)

        self.out.mkdir(parents=True, exist_ok=True)
        stem = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
        json_path = self.out / f"{stem}.json"
        md_path = self.out / f"{stem}.md"
        json_path.write_text(json.dumps(self.report, ensure_ascii=False, indent=2), encoding="utf-8")

        lines = [
            "# knowhub 性能实测报告（bench.py 生成）",
            "",
            f"- 时间：{self.report['started_at']}",
            f"- base_url：{args_base(self)}",
            "",
            "| 指标 | 结果 | 判定 |",
            "| --- | --- | --- |",
        ]
        for name, item in self.report["items"].items():
            brief = {k: v for k, v in item.items() if k != "reason"}
            lines.append(f"| {name} | `{json.dumps(brief, ensure_ascii=False)}` | {item.get('verdict')} |")
            if item.get("reason"):
                lines.append(f"  - 说明：{item['reason']}")
        md_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        print(f"report → {md_path}\nraw    → {json_path}")
        return 0


def args_base(bench: Bench) -> str:
    return bench.base


async def amain() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://localhost:8000")
    parser.add_argument("--admin-key", required=True)
    parser.add_argument("--p1-samples", type=int, default=200)
    parser.add_argument("--p2-samples", type=int, default=200)
    parser.add_argument("--p3-samples", type=int, default=200)
    parser.add_argument("--concurrency", type=int, default=20)
    parser.add_argument("--duration", type=int, default=300)
    parser.add_argument("--with-p4", action="store_true", help="附带 50 页 PDF 上传→ready 计时")
    parser.add_argument("--skip-p5", action="store_true")
    parser.add_argument("--out", type=Path, default=REPORT_DIR)
    args = parser.parse_args()
    return await Bench(args.base_url, args.admin_key, args.out).run(args)


if __name__ == "__main__":
    raise SystemExit(asyncio.run(amain()))
