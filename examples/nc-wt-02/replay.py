"""Offline contract illustration. The write path only models the A1 example."""
from copy import deepcopy
from decimal import Decimal
import operator
from build import ID, VER, PI, FLOW, ALARM, EQ, EV, SOP, digest


def simulate(data):
    steps = {n["step_id"]: n for n in data["ProcessStep"]}
    edges = data["TRANSITIONS_TO"]
    ev = {e["evidence_id"]: e for e in data["Evidence"]}
    rule = data["DecisionRule"][0]
    assert len(steps) == len(SOP["nodes"]) == 21
    assert len(edges) == 28
    assert len(ev) == len(data["Evidence"])
    for item in ev.values():
        value = SOP
        for key in item["locator"].strip("/").split("/"):
            value = value[int(key)] if isinstance(value, list) else value[key]
        assert value == item["excerpt"] and digest(value.encode()) == item["content_hash"]
    nodes = {ID, VER, FLOW, rule["rule_id"], *steps}
    for kind in ("FaultMode", "Symptom", "RootCause"):
        nodes.update(obj["id"] for obj in data[kind])
    for rel in data["relations"]:
        assert {rel["source"], rel["target"]} <= nodes
        assert set(rel["source_evidence_ids"]) <= ev.keys()
    reachable = {"ENTRY"}
    for _ in steps:
        reachable.update(e["target"] for e in edges if e["source"] in reachable)
    assert reachable == set(steps)
    assert all(e["source"] in steps and e["target"] in steps for e in edges)
    assert len(data["RootCause"]) == 13
    assert all(r["confirmation_status"] == "candidate" for r in data["RootCause"])
    assert all(a["execution_mode"] == "description_only" for a in data["ActionDescriptor"])
    for lane in data["ProcedureBranch"]:
        checks = [s for s in steps.values() if s.get("lane_id") == lane["id"] and "on_hit" in s]
        assert len(checks) == lane["step_count"]
        assert all(s["on_hit"]["rule_id"] == ("gap_rework" if lane["group_id"] == "A" else None)
                   for s in checks)
    def matches(value):
        compare = {"<=": operator.le, ">=": operator.ge}
        return [i for i, b in enumerate(rule["source_branches"])
                if compare[b["operator"]](Decimal(value), Decimal(str(b["threshold"])))]
    assert [matches(x) for x in ("0.49", "0.50", "0.51")] == [[0], [0, 1], [1]]

    calls = []
    base = "/process-instances/" + PI
    def pair(label, method, path, request, code, response):
        calls.append(deepcopy(dict(label=label, method=method, path="/api/v1" + path,
                                   request=request, http_status=code, response=response)))

    context = dict(factory_id="F-DEMO", line_id="L-DEMO", equipment_id=EQ, alarm_event_id=ALARM,
                   alarm_code="WELD-DEMO", occurred_at="2026-12-21T02:00:00Z")
    query = dict(query="个别随机偏焊，极柱表面要检查什么？", context=context,
                 query_types=["procedure", "root_cause", "case"], include_graph=True)
    hit = steps["A1_02"]
    cause = next(c for c in data["RootCause"] if c["id"] == hit["on_hit"]["candidate_id"])
    ids = [EV + k for k in ("A1", "A1_02", "A1_02-reason")]
    graph = [r for r in data["relations"] if r["source"] in ("sym-A1", cause["id"])
             or r["target"] == cause["id"]]
    ref = dict(reference_id="qr-demo-01", result_status="answered", version_id=VER,
               object_ids=["sym-A1", "fm-A", cause["id"], "A1_02"], evidence_ids=ids,
               context={"alarm_event_id": ALARM, "equipment_id": EQ})
    pair("检索手册与候选原因", "POST", "/knowledge/query", query, 200,
         dict(result_status="answered", answer=hit["description"], procedure_id=ID, version_id=VER,
              process_id=FLOW, matched_step_id="A1_02", candidate_causes=[cause],
              confirmed_causes=[], cases=[], case_status="insufficient_evidence",
              relations=graph, evidence=[ev[x] for x in ids], suggested_actions=[],
              query_reference_id=ref["reference_id"]))
    pair("读取查询引用", "GET", "/agent-memory/query-references/qr-demo-01", None, 200, ref)
    pair("定位证据", "GET", "/knowledge/evidence/" + ids[1], None, 200, ev[ids[1]])
    pair("读取版本化流程图", "GET", f"/process-definitions/{FLOW}/versions/{VER}", None, 200,
         dict(process_id=FLOW, version_id=VER, entry_step_id="ENTRY",
              nodes=[{k: s[k] for k in ("step_id", "step_type", "title", "evidence_ids")}
                     for s in steps.values()], edges=edges,
              hit_bindings={k: s["on_hit"] for k, s in steps.items() if "on_hit" in s}))
    state = dict(instance_id=PI, process_id=FLOW, process_version=VER, state_version=1,
                 current_step_id="ENTRY", status="in_progress", visited_path=["ENTRY"],
                 updated_at="2026-12-21T02:01:00Z", pending_rule_id=None)
    pair("创建实例", "POST", "/process-instances",
         dict(process_id=FLOW, process_version=VER, context=context, idempotency_key="demo-start"), 201, state)
    ledger = {}
    timeline = []

    def write(label, route, request, expected_code):
        key = request["idempotency_key"]
        step = state["current_step_id"]
        payload = request["payload"]
        outcome = payload["outcome"]
        if key in ledger:
            old, original = ledger[key]
            if old == request:
                code, response = 200, original
            else:
                code, response = 409, {"error": "idempotency_conflict"}
        elif request["expected_state_version"] != state["state_version"] or request["step_id"] != step:
            code, response = 409, dict(error="state_conflict", current_state_version=state["state_version"])
        else:
            targets = [e["target"] for e in edges if e["source"] == step and e["outcome"] == outcome
                       and e.get("option_id") == payload.get("option_id")]
            if len(targets) == 1 and state["pending_rule_id"] is None:
                state["current_step_id"] = targets[0]
                state["visited_path"].append(targets[0])
                state["status"] = "in_progress"
            elif step == "A1_02" and outcome == "uncertain" and not state["pending_rule_id"]:
                state["status"] = "awaiting_input"
            elif step == "A1_02" and outcome == "hit" and not state["pending_rule_id"]:
                state.update(status="awaiting_input", pending_rule_id=hit["on_hit"]["rule_id"],
                             candidate_cause_ids=[cause["id"]])
            elif outcome == "measurement" and state["pending_rule_id"] == rule["rule_id"]:
                assert payload["unit"] == rule["unit"] and len(matches(payload["gap_mm"])) == 2
                state.update(status="awaiting_human_review", blocked_reason="rule_conflict",
                             evidence_ids=rule["evidence_ids"], suggested_actions=[])
            else:
                assert expected_code == 422
                pair(label, "POST", base + route, request, 422, {"error": "invalid_transition"})
                return
            state["state_version"] += 1
            state["updated_at"] = request["event_time"].replace("Z", ".500Z")
            timeline.append(dict(event_id=request["event_id"], source_system=request["source_system"],
                                 event_time=request["event_time"], received_at=state["updated_at"],
                                 step_id=step, outcome=outcome, current_step_id=state["current_step_id"],
                                 status=state["status"], state_version=state["state_version"]))
            code, response = 200, deepcopy(state)
            ledger[key] = (deepcopy(request), response)
        assert code == expected_code
        pair(label, "POST", base + route, request, code, response)

    def event(i, step, outcome, **values):
        return dict(event_id=f"evt-demo-{i}", source_system="troubleshoot-agent",
                    event_time=f"2026-12-21T02:01:{i:02d}Z", expected_state_version=i,
                    idempotency_key=f"demo-{i}", step_id=step, payload=dict(outcome=outcome, **values))

    for i, (step, outcome, option) in enumerate([
            ("ENTRY", "pass", None), ("DECISION_ROOT", "select", "opt_group_A"),
            ("SELECT_GROUP_A", "select", "opt_A1"), ("A1_GATE", "pass", None)], 1):
        write(step, "/transition", event(i, step, outcome, **({"option_id": option} if option else {})), 200)
    pair("读取现场进度", "GET", base, None, 200, state)
    assert data["synthetic_example"]["ProcessInstance"].items() <= state.items()
    write("无效选项", "/transition", dict(event(5, "A1_02", "select", option_id="opt_B1"),
                                   event_id="bad", idempotency_key="bad"), 422)
    write("不确定时原地等待", "/transition", event(5, "A1_02", "uncertain"), 200)
    observed = event(6, "A1_02", "hit", observation_code="surface_oxidation")
    write("接收现场观察", "/events", observed, 200)
    write("跨入口重试", "/transition", observed, 200)
    write("同键异文", "/events", dict(observed, payload={"outcome": "miss"}), 409)
    write("迟到事件", "/events", dict(event(5, "A1_02", "miss"),
                                  idempotency_key="late", event_id="late"), 409)
    write("边界重叠，等待复核", "/events", event(7, "A1_02", "measurement", gap_mm="0.50", unit="mm"), 200)
    assert len(timeline) == 7 and state["state_version"] == 8 and not state["suggested_actions"]
    pair("回看已接受的事件", "GET", base + "/timeline", None, 200, dict(instance_id=PI, events=timeline))
    pair("场景切换至撤权后，重新读取引用", "GET", "/agent-memory/query-references/qr-demo-01",
         None, 403, {"error": "not_authorized"})
    return dict(scope="sandbox", synthetic_context=True, production_eligible=False, calls=calls)
