# KnowHub Ontology v0.1

**样本流程**　`NC-WT-02` 偏焊异常排查与返修流程  
**目标**　把排查手册、制造业务对象、流程实例、证据和查询引用组织成可由外部 Agent 调用的知识语义层。  
**边界**　KnowHub 负责知识、流程状态、权限、证据和 Action 校验。它不负责 Agent 对话编排，也不执行 MES、QMS、设备控制或质量放行动作。

## 1. v0.1 的建模原则

1. **对象是稳定的业务语义入口。** Agent 不应依赖某份 Markdown 或 YAML 的内部路径来理解设备、报警、故障和步骤。
2. **事实必须带来源。** 每个对象属性和关系都可以回到文档、流程节点、事件或人工确认记录。
3. **状态与知识分开。** `ProcessDefinition` 描述应该怎样做，`ProcessInstance` 描述某次异常实际走到哪里。
4. **适用范围与访问权限分开。** 有权限看到一份手册，不代表这份手册适用于当前设备或产线。
5. **候选知识不冒充正式事实。** 自动抽取、相似案例和模型推断必须有明确状态。
6. **Action 是受治理的契约。** KnowHub 可以验证和记录 Action。外部业务系统负责执行业务动作。

## 2. 对象类型

### 2.1 核心制造对象

| Object type | 业务含义 | 关键属性 | 首期来源 |
| --- | --- | --- | --- |
| `Factory` | 工厂或基地 | `factory_id`, `name`, `timezone`, `status` | 主数据系统 |
| `ProductionLine` | 产线或生产区域 | `line_id`, `factory_id`, `name`, `process_scope` | MES / 主数据 |
| `Equipment` | 机台、设备或工站 | `equipment_id`, `line_id`, `model`, `vendor`, `status` | MES / EAM |
| `Component` | 设备部件或工件 | `component_id`, `equipment_id`, `part_no`, `lot_no` | MES / EAM |
| `Product` | 产品、模组或型号 | `product_id`, `model`, `revision` | MES |
| `Alarm` | 一次报警定义或报警事件 | `alarm_code`, `severity`, `occurred_at`, `event_id` | 异常监控 |
| `Symptom` | 现场观察到的异常现象 | `name`, `description`, `measurement`, `unit` | Agent / 现场记录 |
| `FaultMode` | 故障模式或缺陷模式 | `code`, `name`, `description`, `confidence_status` | 领域知识 |
| `RootCause` | 已确认或候选根因 | `code`, `name`, `confirmation_status`, `confirmed_at` | 领域知识 / 案例 |
| `QualityIssue` | 质量问题或异常问题单 | `issue_id`, `source_system`, `status`, `created_at` | QMS / MES |
| `WorkOrder` | 生产、维修或质量工单 | `work_order_id`, `source_system`, `status`, `product_id` | MES / EAM / QMS |

### 2.2 知识与流程对象

| Object type | 业务含义 | 关键属性 |
| --- | --- | --- |
| `Procedure` | 排查手册、作业指导书或标准流程资产 | `procedure_id`, `title`, `procedure_type`, `status`, `owner` |
| `ProcedureVersion` | 某份手册的具体版本 | `version_id`, `procedure_id`, `version`, `effective_from`, `effective_to`, `publication_status` |
| `ProcessDefinition` | 可执行或可查询的流程定义 | `process_id`, `title`, `version_id`, `entry_step_id`, `terminal_step_ids` |
| `ProcessStep` | 流程中的节点或步骤 | `step_id`, `code`, `step_type`, `title`, `description`, `department` |
| `DecisionRule` | 阈值、条件或分支规则 | `rule_id`, `input_key`, `unit`, `branches`, `rule_version` |
| `Evidence` | 支持某个结论或关系的证据 | `evidence_id`, `source_type`, `source_id`, `locator`, `content_hash` |
| `MediaAsset` | 流程图、照片、附件或图片区域 | `media_id`, `media_type`, `uri`, `page`, `region`, `caption` |
| `Case` | 已闭环的历史排查案例 | `case_id`, `status`, `summary`, `resolution`, `closed_at` |
| `QueryReference` | Agent 查询及其证据引用 | `reference_id`, `query`, `context`, `result_status`, `evidence_ids` |
| `Feedback` | 对知识、证据或流程的质量反馈 | `feedback_id`, `category`, `description`, `status`, `assignee` |

### 2.3 流程运行对象

| Object type | 业务含义 | 关键属性 |
| --- | --- | --- |
| `ProcessInstance` | 一次真实异常、工单或排查任务 | `instance_id`, `process_id`, `process_version`, `status`, `current_step_id` |
| `StepExecution` | 流程实例某一步的执行记录 | `execution_id`, `instance_id`, `step_id`, `status`, `started_at`, `completed_at`, `evidence_ids` |
| `ProcessEvent` | 驱动实例状态变化的事件 | `event_id`, `instance_id`, `event_type`, `source_system`, `event_time`, `idempotency_key` |
| `ProcessSnapshot` | 某个时点的流程状态快照 | `snapshot_id`, `instance_id`, `state_version`, `current_step_id`, `created_at` |

## 3. NC-WT-02 的对象映射

| Demo 数据 | KnowHub 对象 | 说明 |
| --- | --- | --- |
| `SOPDocument` | `Procedure` + `ProcedureVersion` | 不把整份 YAML 作为唯一知识对象 |
| `groups` | `FaultMode` 或 `ProcedureBranch` | A 焊缝偏移与 B 巴片偏移是排查分组 |
| `lanes` | `ProcedureBranch` + 起始 `ProcessStep` | A1 至 B3 是具体现象分支 |
| `nodes` | `ProcessStep` | `entry`、`decision`、`branch_gate`、`check_step` 和 `escalate` 分别表达不同节点语义 |
| `options` | `StepTransition` | 记录选择项、下一节点和适用条件 |
| `shared_rules` | `DecisionRule` | 例如 `gap_rework` |
| `on_hit` | `KnowledgeResolution` + `ActionDescriptor` | 保存原因、临时措施、返工说明和外部动作描述，不执行返工 |
| `reference_media` | `MediaAsset` + `Evidence` | 绑定流程节点和来源定位 |
| `closed_cases` | `Case` + `RootCause` + `Evidence` | 进入根因和相似案例查询 |
| `node_states` | `StepExecution.status` | 保存某个步骤的状态 |
| `visited_path` | `ProcessInstance` 的状态历史 | 保存实际走过的路径 |
| `snapshots` | `ProcessSnapshot` | 用于恢复、审计和历史回看 |
| `Citation` | `Evidence` | API 返回稳定证据 ID |

## 4. 关系类型

### 4.1 制造业务关系

| Relation | 起点 | 终点 | 关系属性 |
| --- | --- | --- | --- |
| `LOCATED_IN` | `Equipment` | `ProductionLine` | `effective_from`, `effective_to` |
| `BELONGS_TO_FACTORY` | `ProductionLine` | `Factory` | 来源和有效期 |
| `HAS_COMPONENT` | `Equipment` | `Component` | 数量、位置、版本 |
| `PRODUCES` | `ProductionLine` | `Product` | 工艺版本、有效期 |
| `OBSERVED_ON` | `Alarm` / `Symptom` | `Equipment` | 事件时间、来源 |
| `INDICATES` | `Alarm` | `Symptom` | 置信状态、证据 |
| `ASSOCIATED_WITH` | `Symptom` | `FaultMode` | `support_level`, `evidence_ids` |
| `MAY_HAVE_ROOT_CAUSE` | `FaultMode` | `RootCause` | `confirmation_status`, `evidence_ids` |
| `AFFECTS` | `FaultMode` / `RootCause` | `Equipment` / `Component` | 适用型号和范围 |
| `REFERENCES` | `QualityIssue` / `Case` | `WorkOrder` / `Evidence` | 来源系统和外部 ID |

### 4.2 知识和流程关系

| Relation | 起点 | 终点 | 关系属性 |
| --- | --- | --- | --- |
| `HAS_VERSION` | `Procedure` | `ProcedureVersion` | 版本号和状态 |
| `DEFINES` | `ProcedureVersion` | `ProcessDefinition` | 来源定位 |
| `HAS_STEP` | `ProcessDefinition` | `ProcessStep` | 顺序、条件和分支 |
| `TRANSITIONS_TO` | `ProcessStep` | `ProcessStep` | 条件、标签、优先级 |
| `USES_RULE` | `ProcessStep` | `DecisionRule` | 输入字段和前置条件 |
| `REQUIRES_EVIDENCE` | `ProcessStep` | `Evidence` | 证据类型和是否必需 |
| `APPLIES_TO` | `ProcedureVersion` | `Equipment` / `Product` / `ProductionLine` | 适用范围 |
| `SUPPORTED_BY` | `FaultMode` / `RootCause` | `ProcedureStep` / `Evidence` | 支持类型和来源 |
| `REALIZES` | `ProcessInstance` | `ProcessDefinition` | 实例使用的版本 |
| `CURRENT_STEP` | `ProcessInstance` | `ProcessStep` | 状态时间和状态版本 |
| `HAS_EXECUTION` | `ProcessInstance` | `StepExecution` | 执行顺序 |
| `TRIGGERED_BY` | `ProcessInstance` | `Alarm` / `QualityIssue` / `WorkOrder` | 外部来源 |

所有关系都应支持 `source_evidence_ids`、`valid_time`、`recorded_time`、`review_status` 和 `visibility_scope`。

## 5. 流程实例状态模型

### 5.1 实例状态

```text
created
  → triaged
  → in_progress
  → awaiting_input
  → awaiting_human_review
  → blocked
  → resolved
  → escalated
  → cancelled
```

状态变化必须由显式事件触发。没有新事件时，KnowHub 返回最后一次已接收状态和状态时间，不把旧状态表示成实时状态。

### 5.2 步骤状态

```text
pending → active → passed
                 ├→ hit
                 ├→ missed
                 ├→ uncertain
                 └→ skipped
```

`uncertain` 不得自动推进到下一步。需要重新提问、人工确认或外部系统事件。

### 5.3 事件写入要求

```json
{
  "event_id": "evt-20261221-0001",
  "instance_id": "pi-ncwt02-0001",
  "event_type": "step_completed",
  "source_system": "troubleshoot-agent",
  "source_actor": "agent-qa-01",
  "step_id": "A1_02",
  "event_time": "2026-12-21T10:30:00Z",
  "received_at": "2026-12-21T10:30:01Z",
  "idempotency_key": "troubleshoot-agent:evt-20261221-0001",
  "evidence_ids": ["ev-001", "ev-002"],
  "payload": {
    "outcome": "hit",
    "operator_quote": "发现极柱表面有氧化"
  }
}
```

## 6. 权限模型

### 6.1 身份维度

每次 API 调用至少包含：

- `application_identity`
- `user_identity`，如果存在实际用户
- `organization_scope`
- `factory_scope`
- `line_scope`
- `data_classification`
- `purpose`

### 6.2 权限判定

正式返回前执行以下交集过滤：

```text
调用方权限
∩ 用户权限
∩ 来源系统授权范围
∩ 对象可见范围
∩ 文档版本可见范围
∩ 当前业务场景适用范围
```

没有权限时返回 `not_authorized`，不透露被过滤对象的标题、摘要、数量或关系。

### 6.3 首期权限动作

| 能力 | 外部 Agent | 领域人员 | 管理员 |
| --- | --- | --- | --- |
| 查询已发布知识 | 按应用授权 | 按部门和对象范围 | 按管理范围 |
| 创建流程实例 | 按调用契约 | 可人工创建 | 可管理 |
| 写入流程事件 | 受信任应用 | 授权人员 | 可审计和修正 |
| 提交知识反馈 | 可以 | 可以 | 可以 |
| 审核关系和规则 | 不可以 | 授权领域内 | 可管理规则 |
| 发布知识版本 | 不可以 | 按签审规则 | 按治理规则 |
| 保存查询引用 | 只能保存自己的调用引用 | 只能保存自己的调用引用 | 可按审计授权查看 |

## 7. Action 设计

### 7.1 KnowHub 内部 Action

| Action | 作用 | 是否由 KnowHub 执行 |
| --- | --- | --- |
| `submit_feedback` | 提交知识问题 | 是 |
| `request_review` | 请求领域人员审核 | 是 |
| `publish_knowledge` | 发布知识版本 | 是，需权限 |
| `withdraw_knowledge` | 撤回知识版本 | 是，需权限 |
| `create_process_instance` | 创建流程实例 | 是 |
| `record_process_event` | 记录流程事件 | 是 |
| `transition_process_instance` | 校验并记录状态变化 | 是 |
| `save_query_reference` | 保存 Agent 查询引用 | 是 |

### 7.2 外部业务 Action

| Action | 作用 | KnowHub 行为 |
| --- | --- | --- |
| `create_mes_work_order` | 创建 MES 工单 | 返回契约，不执行 |
| `create_qms_issue` | 创建 QMS 问题单 | 返回契约，不执行 |
| `confirm_root_cause` | 确认生产异常根因 | 校验知识证据和权限，不代替业务签审 |
| `release_equipment` | 设备复产放行 | 返回前置条件，不执行 |
| `execute_rework` | 执行返工 | 返回返工依据，不执行 |

Action 需要包含：`action_id`、`action_type`、`input_schema`、`preconditions`、`required_permissions`、`evidence_requirements`、`target_system`、`audit_policy` 和 `execution_mode`。

## 8. 首期 API 草案

### 8.1 知识查询

```http
POST /api/v1/knowledge/query
```

```json
{
  "query": "偏焊时极柱表面有氧化应该如何排查？",
  "context": {
    "factory_id": "F001",
    "line_id": "L03",
    "equipment_id": "EQ-1024",
    "alarm_code": "NC-WT-02",
    "process_instance_id": "PI-20261221-001"
  },
  "query_types": ["procedure", "rule", "fault_mode", "root_cause", "case"],
  "top_k": 8,
  "include_graph": true,
  "include_evidence": true
}
```

响应至少包含：

```json
{
  "result_status": "answered",
  "answer": "先检查极柱表面是否存在脏污、氧化、划痕或毛刺。",
  "objects": [],
  "relations": [],
  "procedure_steps": [],
  "rules": [],
  "evidence": [],
  "suggested_actions": [],
  "query_reference_id": "qr-20261221-001"
}
```

### 8.2 流程实例

```http
POST /api/v1/process-instances
GET  /api/v1/process-instances/{instance_id}
POST /api/v1/process-instances/{instance_id}/events
POST /api/v1/process-instances/{instance_id}/transition
GET  /api/v1/process-instances/{instance_id}/timeline
```

### 8.3 Ontology 查询

```http
GET  /api/v1/ontology/objects/{object_type}/{object_id}
POST /api/v1/ontology/query
POST /api/v1/ontology/paths
GET  /api/v1/evidence/{evidence_id}
```

### 8.4 查询引用

```http
POST /api/v1/agent-memory/query-references
GET  /api/v1/agent-memory/query-references/{reference_id}
```

查询引用只保存调用上下文、结果状态、对象引用和证据引用。默认不保存完整 Agent 对话内容。

## 9. v0.1 暂不包含

- Agent 对话编排
- 现场自然语言分诊
- 图片诊断模型
- EAM / QMS 的业务调用执行
- 设备控制和生产放行
- 自动确认根因
- 自动执行返工
- 未审核关系直接进入正式图谱

## 10. 下一步实施顺序

1. 将 `NC-WT-02` YAML 导入 v0.1 对象和关系模型。
2. 建立 `Procedure`、`ProcessDefinition` 和 `ProcessStep` 的只读查询。
3. 建立 `ProcessInstance`、事件写入和状态时间线。
4. 建立 `Evidence` 和 `QueryReference`。
5. 为外部 troubleshoot Agent 提供知识查询 API。
6. 用同一组排查问题验证 RAG、图谱、流程状态和权限。
7. 通过适配器隔离 Semantica 能力，后续按插件评估结果决定是否集成。

## 11. 平台默认定义

- Factory、ProductionLine、Equipment 和 Product 使用稳定 ID，来源系统通过 source_system 标记。
- 报警和现场观察都可以由受信应用写入，创建和事件写入使用同一套幂等机制。
- RootCause 默认分为 candidate、under_review、confirmed、rejected 和 superseded。
- 流程实例默认允许回退到最近一个已保存快照，跨越多个步骤需要生成修订事件。
- 外部业务 Action 默认返回结构化描述和前置条件，不生成可直接执行的业务调用。
- 查询引用默认保存 90 天，跨应用共享默认关闭，命名空间可覆盖这些策略。

这些默认值可以通过新版本、命名空间配置和权限策略覆盖，不阻塞平台开发。
