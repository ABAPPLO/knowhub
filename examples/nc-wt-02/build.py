"""Generate the review mapping and API examples from the attached SOP. No Agent imports."""
from pathlib import Path
import hashlib
import json
import sys

import yaml

ROOT = Path(__file__).resolve().parents[2]
DEMO = ROOT / "_troubleshoot_demo/troubleshoot-agent"
SOURCE = DEMO / "sop_catalog/NC-WT-02/sop.yaml"
MAPPING = ROOT / "KnowHub-NC-WT-02对象映射.yaml"
EXAMPLES = Path(__file__).with_name("requests.json")
SOP = yaml.safe_load(SOURCE.read_bytes())
ID = SOP["sop_id"]
VER = f"{ID}@{SOP['version']}"
FLOW = f"flow-{ID}"
PI = "pi-demo-01"
EQ = "eq-demo-01"
ALARM = "alarm-demo-01"
EV = f"ev-{VER}-"


def digest(data):
    return "sha256:" + hashlib.sha256(data).hexdigest()


def mapping():
    evidence, steps, edges, causes, relations, actions = [], [], [], [], [], []

    def cite(key, locator, text):
        evidence.append(dict(evidence_id=EV + key, source_id=VER, locator=locator,
                             excerpt=text, content_hash=digest(text.encode())))
        return EV + key

    def link(a, rel, b, ev):
        relations.append(dict(source=a, relation=rel, target=b, source_evidence_ids=[ev]))

    source_ev = cite("summary", "/summary", SOP["summary"])
    link(ID, "HAS_VERSION", VER, source_ev)
    link(VER, "DEFINES", FLOW, source_ev)
    modes = []
    symptoms = []
    for i, group in enumerate(SOP["groups"]):
        g = group["id"]
        ev = cite(g, f"/groups/{i}/description", group["description"])
        modes.append(dict(id="fm-" + g, name=group["name"], lane_ids=group["lane_ids"],
                          evidence_ids=[ev]))
    for i, lane in enumerate(SOP["lanes"]):
        key = lane["id"]
        ev = cite(key, f"/lanes/{i}/phenomenon", lane["phenomenon"])
        symptoms.append(dict(id="sym-" + key, name=lane["name"], description=lane["phenomenon"],
                             evidence_ids=[ev]))
        link("sym-" + key, "ASSOCIATED_WITH", "fm-" + lane["group_id"], ev)
    rules = []
    for rid, rule in SOP["shared_rules"].items():
        evs = [cite(f"{rid}-{i}", f"/shared_rules/{rid}/branches/{i}/label", b["label"])
               for i, b in enumerate(rule["branches"])]
        rules.append(dict(rule_id=rid, rule_version=VER, name=rule["name"],
                          input_key=rule["input_key"], unit=rule["unit"],
                          source_branches=rule["branches"], evidence_ids=evs,
                          review_status="conflict", execution_mode="description_only"))
    for key, n in SOP["nodes"].items():
        ev = cite(key, f"/nodes/{key}/description", n["description"])
        step = {k: n[k] for k in ("code", "title", "description", "department", "group_id",
                                  "lane_id", "check_methods", "note", "escalation_checklist",
                                  "requires_human_signoff", "signoff_note") if n.get(k)}
        step.update(step_id=key, step_type=n["type"], evidence_ids=[ev])
        steps.append(step)
        link(FLOW, "HAS_STEP", key, ev)
        for field in ("on_pass", "on_miss"):
            if field in n:
                edges.append(dict(source=key, target=n[field], outcome=field[3:],
                                  locator=f"/nodes/{key}/{field}"))
        for i, opt in enumerate(n["options"]):
            edges.append(dict(source=key, target=opt["next_node_id"], outcome="select",
                              option_id=opt["id"], label=opt["label"],
                              locator=f"/nodes/{key}/options/{i}"))
        hit = n.get("on_hit")
        if hit:
            reason_ev = cite(key + "-reason", f"/nodes/{key}/on_hit/reason", hit["reason"])
            rc = "rc-" + key
            causes.append(dict(id=rc, name=hit["reason"], confirmation_status="candidate",
                               evidence_ids=[reason_ev]))
            link("fm-" + n["group_id"], "MAY_HAVE_ROOT_CAUSE", rc, reason_ev)
            link(rc, "SUPPORTED_BY", key, reason_ev)
            step["on_hit"] = dict(candidate_id=rc, source_locator=f"/nodes/{key}/on_hit",
                                  rule_id=hit.get("rework_rule_id"))
            if hit.get("rework_rule_id"):
                rule_ev = cite(key + "-rule", f"/nodes/{key}/on_hit/rework_rule_id", hit["rework_rule_id"])
                link(key, "USES_RULE", hit["rework_rule_id"], rule_ev)
        for i, tool in enumerate(n["auto_tools"]):
            actions.append(dict(action_type=tool["tool_name"], label=tool["label"],
                                target_system=tool["label"].split()[0], step_id=key,
                                execution_mode="description_only",
                                source_locator=f"/nodes/{key}/auto_tools/{i}",
                                input_schema={"equipment_id": "string", "occurred_at": "timestamp",
                                              "lookback_hours": "integer"},
                                source_lookback_hours=tool["params"]["lookback_hours"],
                                preconditions=["verify_equipment_scope"], required_permissions=["external_read"],
                                evidence_requirements=["alarm_event"], audit_policy="reference_only"))
    media = SOURCE.parent / SOP["overview_media"]
    return dict(
        release=dict(schema_version="0.1", visibility_scope="sandbox", publication_status="draft",
                     review_status="pending", valid_time=None, production_eligible=False),
        provenance=dict(source=SOURCE.relative_to(ROOT).as_posix(), source_hash=digest(SOURCE.read_bytes()),
                        source_status=SOP["status"], source_note=SOP["source_info"],
                        pending_items=SOP["pending_items"]),
        Procedure=dict(procedure_id=ID, title=SOP["title"], process=SOP["process"],
                       department=SOP["department"], triggers=SOP["triggers"]),
        ProcedureVersion=dict(version_id=VER, procedure_id=ID, version=SOP["version"],
                              publication_status="draft"),
        ProcessDefinition=dict(process_id=FLOW, version_id=VER, entry_step_id=SOP["entry_node_id"],
                               escalate_step_id=SOP["escalate_node_id"], media_id="overview"),
        MediaAsset=dict(media_id="overview", uri=media.relative_to(ROOT).as_posix(),
                        content_hash=digest(media.read_bytes())),
        FaultMode=modes, Symptom=symptoms, ProcedureBranch=SOP["lanes"],
        ProcessStep=steps, TRANSITIONS_TO=edges, RootCause=causes, DecisionRule=rules,
        ActionDescriptor=actions, relations=relations, Evidence=evidence,
        synthetic_example=dict(
            origin="synthetic", Equipment={"id": EQ, "factory_id": "F-DEMO", "line_id": "L-DEMO"},
            Alarm={"id": ALARM, "alarm_code": "WELD-DEMO", "occurred_at": "2026-12-21T02:00:00Z"},
            ProcessInstance={"instance_id": PI, "process_id": FLOW, "process_version": VER,
                             "state_version": 5, "current_step_id": "A1_02", "status": "in_progress"},
            relations=[[ALARM, "OBSERVED_ON", EQ], [ALARM, "INDICATES", "sym-A1"],
                       [VER, "APPLIES_TO", EQ], [PI, "TRIGGERED_BY", ALARM],
                       [PI, "REALIZES", FLOW], [PI, "CURRENT_STEP", "A1_02"]],
            Case=[]))


def export(path, body, check):
    if check:
        if path.read_text(encoding="utf-8") != body:
            raise ValueError(f"Stale fixture: {path}")
    else:
        path.write_text(body, encoding="utf-8", newline="\n")


if __name__ == "__main__":
    from replay import simulate
    data = mapping()
    examples = simulate(data)
    check = "--check" in sys.argv
    export(MAPPING, yaml.safe_dump(data, allow_unicode=True, sort_keys=False, width=110), check)
    export(EXAMPLES, json.dumps(examples, indent=2, ensure_ascii=False) + "\n", check)
    template = Path(__file__).with_name("review.template.html").read_text(encoding="utf-8")
    review = {key: data[key] for key in ("ProcessStep", "ProcedureBranch", "RootCause", "ActionDescriptor")}
    review["calls"] = examples["calls"]
    body = json.dumps(review, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    export(ROOT / "KnowHub-偏焊排查回放.html", template.replace("/*FIXTURE*/null", body), check)
    print("Checked" if check else "Generated", len(data["ProcessStep"]), "steps,",
          len(data["TRANSITIONS_TO"]), "edges,", len(data["Evidence"]), "evidence records,",
          len(examples["calls"]), "API pairs")
