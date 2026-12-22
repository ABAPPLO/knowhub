# KnowHub 数据接入契约 v0.1

[平台决策记录](./KnowHub-平台决策-001.md)　[OpenAPI 草案](./KnowHub-API-v0.1.openapi.yaml)　[对象映射](./KnowHub-NC-WT-02对象映射.yaml)

**用途**　定义首批知识、主数据与告警源的稳定接入边界。这里只规定平台契约，不绑定某个集团系统的 URL、队列产品或数据库。

## 1. 首批接入范围

| 来源 | 进入 KnowHub 的对象 | 接入方式 | 谁是事实来源 |
| --- | --- | --- | --- |
| NC-WT-02 手册资料 | Procedure、ProcedureVersion、ProcessDefinition、ProcessStep、DecisionRule、Evidence | 离线文件导入，校验后生成草稿版本 | 原始资料保留为源证据。KnowHub 负责版本与发布状态 |
| 制造主数据 | Factory、ProductionLine、Equipment、Product、Component | 内网只读连接器。初始快照加增量变更，周期性全量对账 | 主数据系统拥有属性值。KnowHub 仅保存可查询副本、源 ID 和同步水位 |
| 异常监控 | Alarm | 受认证 HTTPS 事件 API。需要时可由网关转内部消息总线 | 监控系统拥有告警事件。KnowHub 记录收到的事实和接收时间 |
| 外部 Agent | Symptom observation、ProcessEvent、QueryReference | KnowHub 公开 API | Agent 是提交者。每条记录需保留调用应用和可选用户主体 |

MES、QMS、EAM 首期不是依赖项。后续如需引入工单或质量问题，使用独立的只读连接器和来源命名空间，不改变首期 API 语义。

## 2. 告警接收 API

### POST /api/v1/ingestion/alarms

监控系统使用应用身份调用。服务端将 source_system 与令牌中的客户端授权配置比对，拒绝冒用其他来源。

请求示例。

~~~json
{
  "source_system": "plant-monitoring",
  "source_event_id": "evt-20261221-00042",
  "idempotency_key": "plant-monitoring:evt-20261221-00042",
  "event_time": "2026-12-21T02:00:00Z",
  "alarm_code": "WELD-DEMO",
  "equipment_id": "EQ-DEMO-01",
  "factory_id": "F-DEMO",
  "line_id": "L-DEMO",
  "severity": "warning",
  "source_revision": "1",
  "payload": {
    "signal": "weld_offset",
    "measurement_ref": "measurement-778"
  }
}
~~~

接收回执。

~~~json
{
  "alarm_id": "alarm-01JFM8Q7W1J8",
  "source_system": "plant-monitoring",
  "source_event_id": "evt-20261221-00042",
  "ingest_status": "accepted",
  "received_at": "2026-12-21T02:00:01Z"
}
~~~

### 去重语义

- 主去重键为 (source_system, source_event_id)。
- idempotency_key 是调用方重试键。相同键和相同规范化内容返回原回执，状态为 duplicate。
- 相同键或 source_event_id 对应不同内容时返回 409 idempotency_conflict。
- event_time 记录监控系统的发生时间。received_at 由 KnowHub 生成，两者均保留。
- 告警更新用新的 source_revision 表达。历史修订保留，不覆盖原始事件。
- 接受告警不自动创建 ProcessInstance，不自动查询外部系统，也不触发通知。

## 3. 告警与流程实例的关系

告警和排查实例是不同对象。一个告警可以没有排查实例，也可以关联一个或多个实例，例如不同班次或独立复查。

推荐顺序。

1. 监控系统将告警写入 KnowHub，获得稳定 alarm_id。
2. 外部 Agent 根据自身策略展示、归并或忽略告警。
3. Agent 决定启动排查时调用 POST /process-instances，在 context 中传 alarm_event_id。
4. KnowHub 创建固定流程版本的实例，并建立 ProcessInstance TRIGGERED_BY Alarm 关系。
5. Agent 通过 transition 或 events 写入现场观察和步骤结果。

KnowHub 不根据告警严重等级自行决定是否停机、创建 MES 工单或启动 QMS 问题单。

## 4. 主数据同步

### 4.1 连接器契约

主数据通过仅允许读取的内部适配器接入。首批对象如下。

| 对象 | 必需字段 | 推荐字段 |
| --- | --- | --- |
| Factory | source_id、source_system、name、status | timezone、organization_id |
| ProductionLine | source_id、source_system、factory_source_id、name、status | process_scope |
| Equipment | source_id、source_system、line_source_id、name、status | model、vendor、equipment_type |
| Product | source_id、source_system、model、status | revision、product_family |
| Component | source_id、source_system、equipment_source_id、part_no | lot_no、position |

### 4.2 同步规则

- 主键使用 (source_system, object_type, source_id)，映射到 KnowHub 稳定 ID。
- 同步记录包含 source_revision、source_updated_at、received_at 和 content_hash。
- 初次采用全量快照，后续按水位增量读取。连接器定期执行全量校验，修复漏掉的增量。
- 同一源版本重复到达视为幂等成功。旧版本不覆盖新版本。
- 删除或停用采用 tombstone 事件。历史证据仍可审计，默认对象从当前查询候选中移除。
- 关系同步必须先解析端点。端点缺失时进入隔离队列，不创建悬空正式关系。
- 字段映射失败或来源断连时告警连接器状态，不把缺失字段默认为有效值。
- 对象属性与知识适用范围分开。设备属于产线不自动证明某手册适用于该设备。

### 4.3 内部同步信封示例

~~~json
{
  "source_system": "group-master-data",
  "object_type": "Equipment",
  "source_id": "EQ-DEMO-01",
  "source_revision": "1842",
  "operation": "upsert",
  "source_updated_at": "2026-12-21T01:55:00Z",
  "payload": {
    "name": "Busbar焊接设备示例",
    "factory_source_id": "F-DEMO",
    "line_source_id": "L-DEMO",
    "model": "LASER-DEMO",
    "status": "active"
  }
}
~~~

这是连接器内部模型，不是面向 Agent 的公共 API，也不要求主数据源采用相同字段名。

## 5. 身份上下文

### 5.1 必需主体

| 字段 | 应用调用 | 委托用户调用 |
| --- | --- | --- |
| client_id | 必须 | 必须 |
| sub | 应用主体 | 实际用户主体 |
| subject_type | application | user |
| aud | 必须等于 KnowHub API audience | 必须等于 KnowHub API audience |
| scope | 调用能力 | 调用能力与用户权限求交集 |
| org_id | 从客户端登记或令牌获得 | 从用户目录获得并与应用授权求交集 |
| exp | 必须验证 | 必须验证 |

实际 JWT claim 名称由集团身份网关映射。KnowHub 内部归一为以上字段，拒绝从 query、header 自定义字段或 JSON body 覆盖已验证身份。

### 5.2 审计字段

每个读写请求记录：

- request_id
- client_id
- subject_type
- subject_id
- org_id
- scope_snapshot
- resource_type 和 resource_id
- decision、reason_code
- event_time 与 received_at，如适用

默认不把 bearer token、密码、完整对话和未脱敏自由文本写入日志。

## 6. 隔离和环境策略

| 环境 | 数据内容 | 是否参与正式知识检索 |
| --- | --- | --- |
| 开发 | 合成数据和契约夹具 | 否 |
| 评审 | NC-WT-02 Demo、合成设备与告警 | 否 |
| 测试 | 经授权的脱敏副本和集成测试数据 | 否 |
| 生产 | 经发布治理的知识及授权来源数据 | 是 |

跨环境复制默认关闭。评审环境导出到生产必须重新执行来源、权限、发布、证据和流程 Linter 校验。

## 7. 可操作的验收用例

| 用例 | 预期 |
| --- | --- |
| 有效监控应用提交新告警 | 返回 accepted 和 KnowHub alarm_id |
| 相同 source_event_id 重试相同正文 | 返回 duplicate，不增加第二条告警 |
| 相同 source_event_id 但正文不同 | 返回 409，原事件不被覆盖 |
| 无权限应用声称 source_system 为监控系统 | 返回 403 |
| 有效告警到达 | 只写 Alarm，不创建 ProcessInstance |
| Agent 带 alarm_id 启动排查 | 创建实例并关联 Alarm，返回固定流程版本 |
| 主数据增量乱序到达 | 旧 revision 不覆盖新 revision，写审计和连接器结果 |
| 主数据设备失效 | 当前检索不将它作为有效设备候选，保留历史引用 |
| NC-WT-02 草稿查询 | 评审身份可在隔离空间查询，生产身份不可见 |
| 委托用户被撤权 | 后续证据和 QueryReference 请求重新鉴权并拒绝 |

## 8. 当前实现状态

OpenAPI 已定义告警接收和告警读取两条路径。身份认证、主数据适配器、存储、队列、正式部署和真实连接器尚未实现。以上是平台契约与测试标准，不代表集团系统已接入。
