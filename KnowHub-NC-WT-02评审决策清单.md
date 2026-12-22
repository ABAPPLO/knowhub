# KnowHub · NC-WT-02 评审决策清单

**版本**　v0.1 评审稿  
**日期**　2026 年 12 月 21 日  
**用途**　把 Demo 中发现的业务冲突转成 KnowHub 的平台默认规则。业务系统可以通过版本、配置和权限覆盖默认值。

## 1. 当前结论

本清单采用以下平台处理方式。

- 原始 YAML 继续作为来源事实保存。
- 映射文件保持 draft，不进入生产查询。
- 来源中的结论进入候选层，平台不会把候选原因升级成事实。
- KnowHub 记录观察、证据和流程状态，并为外部签审保留接口。

## 2. 平台默认决策

| ID | 事项 | Demo 现状 | KnowHub 默认规则 | 可覆盖方式 | 状态 |
| --- | --- | --- | --- | --- | --- |
| D-001 | gap_rework 的临界值 | ≤ 0.5 与 ≥ 0.5 在 0.5 重叠 | 默认采用小于 0.5 与大于等于 0.5。无法满足精度时进入 awaiting_human_review | 流程版本配置 | 已采纳 |
| D-002 | B 组是否使用间隙规则 | B1、B2、B3 有返工文字，没有 rework_rule_id | 未显式绑定规则的步骤不得触发测量规则。每个步骤独立声明 rule_id | 流程版本配置 | 已采纳 |
| D-003 | 支路未命中的处理 | 原图末端直接到 ESCALATE_ME，Demo 运行逻辑允许继续选择其他支路 | 分成 lane_exhausted 和 confirmed_escalation。单支路未命中不会自动升级 | 流程版本配置 | 已采纳 |
| D-004 | 根因确认 | on_hit.reason 只有候选原因 | 增加 RootCauseConfirmation。候选原因、事件根因和知识库根因使用不同状态 | 权限与审核策略 | 已采纳 |
| D-005 | 复产放行 | Demo 已声明需要人工签字 | 只提供外部 Action 描述和前置条件，KnowHub 不执行放行 | 外部系统实现 | 已采纳 |
| D-006 | 状态写入方式 | 需要 Agent、MES、QMS 和异常监控共同写入 | 同时支持 transition 和 events。两个入口共用状态机、幂等表和乐观锁 | 部署可关闭事件入口 | 已采纳 |
| D-007 | 迟到与乱序事件 | Demo 没有生产级事件策略 | 使用 expected_state_version 和 event_time。旧版本写入返回 state_conflict | 集成适配器重试策略 | 已采纳 |
| D-008 | 查询引用保存 | 没有期限和跨应用规则 | 默认保存 90 天，只保存最小上下文、对象 ID、证据 ID、版本和结果状态。跨应用共享默认关闭 | 命名空间策略可覆盖 | 已采纳 |
| D-009 | Semantica 的引入方式 | 目前是参考项目 | 以适配器和能力映射方式接入，KnowHub 核心不依赖其运行时 | 架构插件策略 | 已采纳 |

## 3. 平台状态语义

### 3.1 支路排查状态

~~~text
active
  → hit
  → missed
  → uncertain
  → blocked
~~~

missed 表示当前支路的检查没有命中。它不自动表示整条流程需要升级。

### 3.2 升级状态

~~~text
lane_exhausted
  → awaiting_lane_selection
  → confirmed_escalation
  → escalated
~~~

confirmed_escalation 需要调用方明确提交确认事件。该事件应包含已排除支路、保留证据和接收岗位。

### 3.3 根因状态

~~~text
candidate
  → under_review
  → confirmed
  → rejected
  → superseded
~~~

流程步骤命中的原因默认为 candidate。它不能直接写入集团正式根因库，也不能作为本次事件的确定结论。

## 4. 建议新增的对象

### RootCauseConfirmation

| 字段 | 含义 |
| --- | --- |
| confirmation_id | 确认记录 ID |
| root_cause_id | 被确认的根因 |
| process_instance_id | 对应的本次异常实例 |
| decision | confirmed、rejected 或 inconclusive |
| confirmed_by | 业务责任人 |
| confirmed_at | 业务确认时间 |
| evidence_ids | 支持确认的证据 |
| source_work_order_id | 来源工单或质量问题单 |
| scope | 工厂、产线、设备、产品和有效期 |
| review_note | 业务说明 |

### EscalationConfirmation

| 字段 | 含义 |
| --- | --- |
| confirmation_id | 升级确认记录 ID |
| process_instance_id | 对应的异常实例 |
| excluded_lanes | 已排除的支路 |
| reason | 升级理由 |
| receiver_role | 接收岗位 |
| evidence_ids | 现场证据 |
| confirmed_by | 确认人 |
| confirmed_at | 确认时间 |

## 5. 后续扩展顺序

1. 先把 D-001 的规则解析器和人工复核状态实现。
2. 再把 D-002 的步骤级 rule_id 校验接入流程定义发布检查。
3. 用 D-003 的状态语义统一同步 API 和事件 API。
4. 实现 D-004 的根因确认对象和权限校验。
5. 最后将 D-008 的保存策略做成命名空间级配置。

## 6. 评审通过标准

- 所有正式规则都有责任人和生效范围。
- 规则没有重叠或空白区间，测量精度有明确说明。
- 候选根因和已确认根因在 API 中可以明确区分。
- 流程升级不会因为单条支路未命中而自动触发。
- 事件重复、乱序和并发写入有可观察的错误结果。
- 评审数据与生产数据有明确隔离。

## 7. 平台实现边界

- 这些默认规则用于冻结平台接口和数据模型。
- 业务系统可以通过流程新版本、规则配置和命名空间策略覆盖默认值。
- 覆盖必须形成新的版本，不能修改已经被流程实例引用的版本。
- RootCauseConfirmation 和 EscalationConfirmation 由平台保存，具体审批动作仍由外部系统完成。
- 本文件不改变原始 SOP，也不代表任何生产操作授权。
