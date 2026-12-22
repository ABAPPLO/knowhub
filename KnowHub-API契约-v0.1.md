# KnowHub API 契约 v0.1 · 偏焊排查

[打开离线回放](./KnowHub-偏焊排查回放.html)　[查看完整请求与响应](./examples/nc-wt-02/requests.json)　[对象映射](./KnowHub-NC-WT-02对象映射.yaml)　[本体设计](./KnowHub-Ontology-v0.1.md)　[评审决策清单](./KnowHub-NC-WT-02评审决策清单.md)　[平台决策 001](./KnowHub-平台决策-001.md)　[数据接入契约](./KnowHub-数据接入契约-v0.1.md)

**评审稿 · 2026 年 12 月 21 日**　以外部 troubleshoot Agent 为首个调用方。这里约定报文和预期行为，尚无可访问的 HTTP 服务。回放的第 1 条是查知识，第 10 条是查现场进度，第 17 条是规则冲突。第 4 条含完整图数据。

## 1　谁负责什么

| 来源 | 本版采用的边界 |
| --- | --- |
| 用户已明确 | KnowHub 保存知识、流程定义和实例状态，支持同步 API 和事件两种写入方式。Agent 在外部。Action 只提供知识相关的描述与校验，KnowHub 不执行。Agent 记忆只保留查询引用。 |
| Demo 原始资料 | 采用 [sop.yaml](./_troubleshoot_demo/troubleshoot-agent/sop_catalog/NC-WT-02/sop.yaml) 中的节点、连线、命中原因与显式规则引用。保留 [原图](./_troubleshoot_demo/troubleshoot-agent/sop_catalog/NC-WT-02/assets/pianhan_overview.jpg) 供核对。源状态 active 不等于集团已批准发布。 |
| 本轮平台定义 | 以流程版本和步骤 ID 共同定位步骤。两种入口共用事件记录、乐观锁与幂等判定。冲突时不给出处置结论。版本发布、撤回和权限变化约束所有查询。业务差异通过新版本、配置和权限策略表达。 |
| 演示假设 | 工厂、产线、设备、报警、观察结果、时刻、调用身份和实例均为测试数据。本次没有可核实的闭环案例。样例仅在隔离评审空间可用，不能据此返工或放行。 |

**知识消费**　工程师通过外部应用查询手册、证据、案例和进度。MES、QMS 开发人员可以核对结构化结果和重试行为。

**知识生产**　工艺、设备与质量专业人员检查现象、候选原因、规则适用性和原文，补充签审后的案例及适用范围。

**知识治理**　管理员管理版本、权限、来源与撤回，跟踪冲突处理。工艺判定和复产签审仍由业务责任方负责。

## 2　对象和证据

| 对象或关系 | NC-WT-02 样例 | 如何解释 |
| --- | --- | --- |
| 手册、版本、流程 | `NC-WT-02`、`NC-WT-02@1.0.0`、`flow-NC-WT-02` | 手册编号也出现在触发词里。真实报警码需单独映射，不能据此断言两者相同。 |
| 故障模式、现象 | 2 个分组暂映射为 FaultMode，6 条支路各有一个 Symptom | 分类属于建模建议。后续可替换为集团主数据 ID。 |
| 步骤和连接 | 21 个节点，28 条显式连线，13 个检查点 | 连线含 pass、miss、select。hit 产生候选原因和可选规则，存入 hit_bindings，不虚构下一节点。 |
| 原因和案例 | 13 个候选原因、0 个已核实案例 | 只抽取 on_hit.reason。历史案例的确认仅对该案例生效。当前事件的确认另需授权来源、责任人、时间和证据。 |
| 证据 | 55 个字段级引用和 1 张总览图 | locator 指向 YAML 字段，数组下标从 0 开始。content_hash 基于原字段 UTF-8 文本，文件和原图另存内容摘要。 |
| 外部查询 | A2_02 的两项 EAM / QMS 查询描述 | 保留原始 48 小时时窗供核对。设备从调用上下文绑定，禁止把 Demo 的固定设备号当作普遍适用范围。无外部调用和可执行指令。 |

对象与边的短 ID 在所属版本内解析。步骤唯一键为 `(process_id, version_id, step_id)`，显示码 A1-02 和标识 A1_02 分开。映射文件的 release 字段为本批次统一审核状态和可见范围，synthetic_example 是单独的模拟数据，不能导入正式知识。

**以 A1 为例**　个别随机偏焊 → 焊缝偏移 → 极柱表面缺陷导致视觉圆心拟合偏移（候选）→ 依据 A1_02。图谱能说明为什么返回这个候选。现场是否出现该缺陷，须由独立事件说明。

## 3　首条调用链

认证采用应用身份加可选委托用户身份。生产调用经集团 OAuth 2.0 / OIDC 网关验证，服务端从令牌上下文读取身份和授权范围，不信任请求体身份字段。详见 [平台决策记录 001](./KnowHub-平台决策-001.md)。

统一前缀 `/api/v1`。请求体和响应体用 JSON。回放报文省略认证头。生产建议用集团网关认证应用以及被代理的实际用户，按组织、来源、对象、版本和用途取权限交集，再按工厂、产线、设备和时间筛选适用内容。服务端从可信身份获取权限，请求体中的上下文只能缩小范围。

| 序号 | 方法和相对路径 | 输入与返回 |
| --- | --- | --- |
| 0 | POST /ingestion/alarms | 异常监控应用写入告警事实，按 source_system 和 source_event_id 幂等。只接收 Alarm，不自动创建排查实例。 |
| 0a | GET /alarms/{alarm_id} | 授权调用方读取已接收的告警。 |
| 1 | POST `/knowledge/query` | 必填 query、context、query_types。include_graph 可选。返回依据、版本、命中步骤、候选原因、案例状态及引用 ID。无实例副作用。 |
| 2 | GET `/agent-memory/query-references/{reference_id}` | 以原调用应用和用户为访问边界，按当前权限重检关联对象。 |
| 3 | GET `/knowledge/evidence/{evidence_id}` | 返回授权的原文、来源版本、字段位置与内容摘要。 |
| 4 | GET `/process-definitions/{process_id}/versions/{version_id}` | 返回 entry_step_id、nodes、edges 和 hit_bindings。前端按 ID 叠加当前步骤。 |
| 5 | POST `/process-instances` | 必填 process_id、process_version、context、idempotency_key。校验版本与适用性，201 返回实例，初始 state_version 为 1。 |
| 6–9 | POST `/process-instances/{instance_id}/transition` | 调用方显式提交分流选择或检查结果。200 返回已记录的状态。 |
| 10 | GET `/process-instances/{instance_id}` | 返回固定的流程版本、当前节点、实际路径、状态版本、更新时间和待输入规则。 |
| 11–17 | POST `/process-instances/{instance_id}/events` 或上述 transition | 两个入口共用一种报文。事件适配器可订阅外部消息并提交同样的事件，成功提交后再确认消费。 |
| 18 | GET `/process-instances/{instance_id}/timeline` | 按 state_version 回放创建后的已接受事件，分开保留 event_time 与 received_at。 |
| 19 | GET `/agent-memory/query-references/{reference_id}` | 模拟已撤权，返回 403，正文只包含错误码。 |

监控事件与流程实例分开管理。外部 Agent 在决定开始排查后，才创建流程实例，并在 context 中传入 alarm_event_id。接入字段、去重、主数据同步和身份规则见[数据接入契约](./KnowHub-数据接入契约-v0.1.md)。

### 3.1　手册命中与现场进度

```json
{
  "query": "个别随机偏焊，极柱表面要检查什么？",
  "context": {
    "factory_id": "F-DEMO", "line_id": "L-DEMO", "equipment_id": "eq-demo-01",
    "alarm_event_id": "alarm-demo-01", "alarm_code": "WELD-DEMO",
    "occurred_at": "2026-12-21T02:00:00Z"
  },
  "query_types": ["procedure", "root_cause", "case"],
  "include_graph": true
}
```

第 1 条返回 `matched_step_id=A1_02`，证据位于 `/nodes/A1_02/description`。手册能回答检查内容，故 result_status 为 answered。没有可用案例，故 case_status 为 insufficient_evidence，cases 和 confirmed_causes 均为空。证据不足时不可把手册候选填入已确认字段。

第 5 条创建实例后，`current_step_id=ENTRY`。外部调用方依次提交 pass、select + opt_group_A、select + opt_A1、pass，第 10 条读取结果如下。

```json
{
  "instance_id": "pi-demo-01", "process_id": "flow-NC-WT-02",
  "process_version": "NC-WT-02@1.0.0", "state_version": 5,
  "current_step_id": "A1_02", "status": "in_progress",
  "visited_path": ["ENTRY", "DECISION_ROOT", "SELECT_GROUP_A", "A1_GATE", "A1_02"],
  "updated_at": "2026-12-21T02:01:04.500Z", "pending_rule_id": null
}
```

updated_at 仅表示最后一次入库时间。侧问、查询原文、查看其他支路或重放界面都不能改变实例。新版本发布不自动迁移旧实例。原版本被紧急撤回后，停止返回受限知识、暂停推进，由授权人员评估迁移。

### 3.2　记录观察与测量

第 12 条先写 uncertain，仍停留 A1_02，版本变为 6。第 13 条回传结构化观察结果。

```json
{
  "event_id": "evt-demo-6", "source_system": "troubleshoot-agent",
  "event_time": "2026-12-21T02:01:06Z", "expected_state_version": 6,
  "idempotency_key": "demo-6", "step_id": "A1_02",
  "payload": {"outcome": "hit", "observation_code": "surface_oxidation"}
}
```

实例路径给出 instance_id。上述字段必填，expected_state_version 为正整数，时间带时区。source_system 必须与受信身份一致。操作者和 received_at 由服务端写入，可选 evidence_ids 需逐项鉴权。语音、图片或自然语言的解读在外部完成。

| outcome | 约束 | 写入效果 |
| --- | --- | --- |
| pass / select / miss | 符合当前节点和版本中的连线，select 必带 option_id | 记录目标节点与路径。末端升级有争议时按第 5 节处理。 |
| uncertain | 当前检查点尚未得出结果 | 保留步骤，置 awaiting_input。 |
| hit | 当前检查点存在 on_hit | 记录候选原因。有规则则等待测量，没有绑定规则时不自动套用其他分支的规则。 |
| measurement | 当前存在 pending_rule_id。gap_mm 为非负十进制字符串，unit 必须为 mm | 按精确十进制比较。多条或零条命中时保留证据并转待复核，不输出处置。单条命中也只能返回已获准引用的知识。 |

第 17 条以版本 7 提交 `{"outcome":"measurement","gap_mm":"0.50","unit":"mm"}`。结果为状态版本 8、awaiting_human_review、blocked_reason 为 rule_conflict、suggested_actions 为空。HTTP 200 表示观察事实已入库，不能解释成工艺批准。

## 4　写入一致性与异常

1. 鉴权后校验结构。按组织、来源、实例与幂等键去重，创建请求以流程和来源代替实例。两个写入口共享判定，路径和接收时间不参与业务内容比较。来源加 event_id 也需唯一。
2. 已接受的相同请求返回原回执，不再推进。相同键或事件标识对应不同内容返回 409。原回执可能早于当前状态，必要时另读实例。
3. 新事件要求当前版本和节点一致。并发写入时只有一条能提交。旧版本、未来版本均拒绝覆盖，事件适配器保留待对账记录并重读实例，禁止静默改写版本后重投。
4. 在同一事务追加事件、写步骤记录、更新快照和幂等回执。每次接受加一。拒绝与重复留在审计日志，业务时间线不重复。按接收版本还原，现场时间用于追溯。
5. 查询引用建议由查询自动生成。只保存受限身份、最小上下文、对象与证据 ID、版本和结果状态。默认不存完整问题、对话或答案。撤权后重新校验，跨应用共享默认关闭。保存期限与合法审计范围待集团确定。

| 状态 | 行为 |
| --- | --- |
| 200 + candidates / insufficient_evidence / conflict | 请求成功，知识只能提供候选、依据不足或冲突。禁止自动补全确定结论。 |
| 401 / 403 | 缺身份或不获授权。禁止返回被过滤的名称、数量、正文和关系。 |
| 409 + state_conflict / idempotency_conflict | 前者重读实例并对账，后者检查事件原文。 |
| 422 + invalid_transition | 节点、选项、结果类型或单位不合法。修正后再提交。 |
| 429 / 503 / 超时 | 有限退避重试，保留原键与事件 ID。有 Retry-After 时优先遵循。具体超时和配额待压测。 |

## 5　平台默认规则

| 原始证据 | KnowHub 默认行为 | 可覆盖方式 |
| --- | --- | --- |
| gap_rework 的两个区间在 0.5 mm 重叠。[Demo 规则代码](./_troubleshoot_demo/troubleshoot-agent/backend/app/agent/rule_engine.py) 会提示冲突并选一个分支。 | 默认使用小于 0.5 与大于等于 0.5。精度不足时返回 awaiting_human_review，不返回处置建议。 | 流程版本配置 |
| 规则描述称覆盖全部支路，节点仅 A 组 10 处绑定，B 组 3 处无绑定。 | 只有显式声明 rule_id 的步骤才能触发规则。 | 流程版本配置 |
| 六个末端 miss 直连 ESCALATE_ME，[Demo 运行代码](./_troubleshoot_demo/troubleshoot-agent/backend/app/agent/sop_runner.py) 允许继续选择。 | 先记录 lane_exhausted。confirmed_escalation 需要独立事件，单支路未命中不会自动升级。 | 流程版本配置 |
| 没有真实案例签审数据、设备适用清单与集团保留规则。 | 候选原因、事件根因和知识库根因分层保存。查询返回状态，不编造确认结果。 | 权限与审核策略 |

平台默认的完整清单见 [NC-WT-02 评审决策清单](./KnowHub-NC-WT-02评审决策清单.md)。

## 6　如何复核本稿

在项目根目录、安装了 PyYAML 的 Python 环境中运行 `python -B examples/nc-wt-02/build.py --check`。去掉 --check 会用源 SOP 和模板重新生成映射、报文和回放页。生成文件不宜直接编辑。

脚本核对节点可达性、引用与原文、边界值 0.49 / 0.50 / 0.51、A1 示例路径、版本及重试。查询与撤权使用固定报文，未实现真实 RAG、鉴权、消息订阅、持久化或通用流程引擎。独立图查询、知识反馈、Action 校验及查询引用的显式创建接口仍在本体草案中，未进入这组回放。
