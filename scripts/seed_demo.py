#!/usr/bin/env python3
"""灌入制造领域演示数据（零依赖，纯标准库）：3 份样例文档 → 管道 → 抽取确认 → 1 个流程。

用法（服务器上，compose.cloud.yaml 栈起来后）：
  python3 scripts/seed_demo.py --base-url http://localhost:8000 --admin-key kh_xxx

可重复执行：文档按 checksum 去重（相同内容不会重复入库）；流程幂等。
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.request
import uuid

DOCS = [
    (
        "compressor.txt",
        "动力部空压机操作手册（节选）\n\n"
        "设备编号: KH-AC-100\n部件: 主轴轴承\n"
        "该型空压机主轴轴承运行温度上限为 75 摄氏度，超过上限应立即降载并检查润滑系统。\n"
        "每日巡检需记录主轴轴承温度、油压与振动值；振动速度有效值超过 4.5 mm/s 时停机检修。\n\n"
        "设备编号: KH-AC-100\n部件: 冷却器\n"
        "冷却器进水温度不得超过 32 摄氏度；水侧压差超过 0.08 MPa 时应化学清洗冷却器管束。\n\n"
        "设备编号: KH-AC-200\n部件: 联轴器\n"
        "联轴器找正偏差径向不大于 0.05 mm，角向不大于 0.05/1000。每 8000 小时更换弹性元件。\n",
        "compressor 样例",
        "动力部",
    ),
    (
        "pump.txt",
        "动力部离心泵维护规程（节选）\n\n"
        "设备编号: KH-CP-300\n部件: 机械密封\n"
        "机械密封泄漏量超过 10 滴/分钟时必须更换密封组件；更换后需静置 30 分钟再启动。\n\n"
        "设备编号: KH-CP-300\n部件: 叶轮\n"
        "叶轮口环间隙超过 0.45 mm 时应更换口环衬套，避免容积效率下降导致出口压力波动。\n\n"
        "设备编号: KH-CP-300\n部件: 滑动轴承\n"
        "滑动轴承温度报警值 65 摄氏度，联锁停机值 78 摄氏度。\n",
        "pump 样例",
        "动力部",
    ),
    (
        "cnc.txt",
        "装备部数控加工中心点检标准（节选）\n\n"
        "设备编号: KH-CN-500\n部件: 主轴拉刀机构\n"
        "拉刀力低于额定值 90% 时禁止加工，需检查碟形弹簧组并补充氮气。\n\n"
        "设备编号: KH-CN-500\n部件: 丝杠\n"
        "X 轴滚珠丝杠反向间隙超过 0.02 mm 时进行间隙补偿；丝杠预拉伸力按维护手册第 4 章执行。\n",
        "cnc 样例",
        "装备部",
    ),
]

PROCESS = {
    "code": "PRC-AC-MAINT",
    "name": "空压机主轴轴承检修流程",
    "description": "KH-AC-100 主轴轴承温度异常时的标准处置流程",
    "steps": [
        {"seq": 1, "name": "降载观察", "description": "主轴轴承温度超过 70 摄氏度时降载运行并记录温升趋势"},
        {"seq": 2, "name": "停机检查", "description": "温度继续上升超过 75 摄氏度上限，停机并检查润滑系统"},
        {"seq": 3, "name": "更换轴承", "description": "确认轴承损伤后更换备件，记录更换台账", "params": {"备件号": "AC-BR-100"}},
        {"seq": 4, "name": "试车验收", "description": "空载试车 30 分钟，振动速度有效值应低于 4.5 mm/s"},
    ],
}


def req(base, key, method, path, body=None, raw=None, content_type=None):
    data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
    r = urllib.request.Request(base + path, data=data, method=method)
    r.add_header("X-API-Key", key)
    if content_type:
        r.add_header("Content-Type", content_type)
    elif data is not None and raw is None:
        r.add_header("Content-Type", "application/json")
    with urllib.request.urlopen(r, timeout=30) as resp:
        raw_resp = resp.read()
        return json.loads(raw_resp) if raw_resp else None


def wait(predicate, timeout=120, every=2.0, desc=""):
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            if predicate():
                return True
        except Exception:
            pass
        time.sleep(every)
    print(f"等待超时：{desc}", file=sys.stderr)
    return False


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base-url", default="http://localhost:8000")
    ap.add_argument("--admin-key", required=True)
    args = ap.parse_args()
    base, key = args.base_url.rstrip("/"), args.admin_key

    if not wait(lambda: req(base, key, "GET", "/readyz")["status"] == "ready", desc="readyz"):
        return 1
    print("backend ready")

    # 1. 上传（multipart，纯标准库）；按标题幂等：已存在（且未删除）的同名文档跳过
    existing_titles = {
        d["title"]
        for d in req(base, key, "GET", "/api/v1/documents?size=100")["items"]
        if d["status"] != "deleted"
    }
    doc_ids = []
    for fname, text, title, dept in DOCS:
        if title in existing_titles:
            print(f"skip {fname} (title already exists)")
            continue
        boundary = uuid.uuid4().hex
        parts = []
        for name, value in (("title", title), ("department", dept), ("tags", "样例")):
            parts.append(
                f"--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"\r\n\r\n{value}\r\n".encode()
            )
        parts.append(
            (
                f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"{fname}\"\r\n"
                "Content-Type: text/plain\r\n\r\n"
            ).encode()
            + text.encode()
            + b"\r\n"
        )
        parts.append(f"--{boundary}--\r\n".encode())
        raw = b"".join(parts)
        created = req(base, key, "POST", "/api/v1/documents", raw=raw, content_type=f"multipart/form-data; boundary={boundary}")
        doc_ids.append(created["document_id"])
        print(f"uploaded {fname} -> {created['document_id']} ({created['status']})")

    # 2. 等管道 ready（仅新上传的文档）
    if doc_ids:

        def all_ready():
            items = req(base, key, "GET", "/api/v1/documents?size=50")["items"]
            by_id = {d["id"]: d["status"] for d in items}
            return all(by_id.get(i) == "ready" for i in doc_ids)

        if not wait(all_ready, desc="documents ready"):
            return 1
        print("documents ready")

        # 3. 抽取 + 确认（先实体后关系）
        task_ids = []
        for i in doc_ids:
            t = req(base, key, "POST", f"/api/v1/documents/{i}/extraction", body={})
            task_ids.append(t["task_id"])

        def all_extracted():
            tasks = req(base, key, "GET", "/api/v1/tasks?type=extract&size=50")["items"]
            done = {t["id"] for t in tasks if t["status"] == "done"}
            return set(task_ids).issubset(done)

        if not wait(all_extracted, desc="extraction done"):
            return 1
        print("extraction done")

        for round_name, kind in (("entity", "entity"), ("relation", "relation")):
            confirmed = 0
            for t in task_ids:
                cands = req(base, key, "GET", f"/api/v1/extractions/{t}/candidates?size=100")["items"]
                for c in cands:
                    if c["kind"] == kind and c["status"] == "pending":
                        req(base, key, "POST", f"/api/v1/extractions/candidates/{c['id']}/confirm", body={})
                        confirmed += 1
            print(f"confirmed {round_name} candidates: {confirmed}")
    else:
        print("nothing new to seed (documents already present)")

    # 4. 流程
    try:
        req(base, key, "POST", "/api/v1/processes", body=PROCESS)
        print("process PRC-AC-MAINT created")
    except urllib.error.HTTPError as exc:
        if exc.code == 409:
            print("process PRC-AC-MAINT already exists")
        else:
            raise

    ents = req(base, key, "GET", "/api/v1/graph/entities?size=1")
    print(f"seed done. graph entities total: {ents.get('total')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
