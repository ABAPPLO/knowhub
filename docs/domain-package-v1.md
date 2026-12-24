# 领域模型包 v1

领域包把字段、对象类型、关系类型、查询接口、Action 描述、流程、规则与测试题作为一个版本化定义保存到单个知识空间。它是声明式 JSON，不接受脚本、命令或运行时执行代码。包中不得放置访问令牌、用户授权或流程实例。

## API

所有路由都在 `/api/v1` 下，并使用当前空间的 `X-KnowHub-Space`。预检可由空间编辑者或发布者执行，导入需要发布者权限。平台管理员可管理所有空间。

| 方法与路径 | 用途 |
| --- | --- |
| `GET /admin/domain-packages` | 读取当前空间包快照和版本目录，未导入时 `item` 为 `null` |
| `POST /admin/domain-packages/preview` | 验证定义并返回按定义类别分组的新增、变更和移除项 |
| `POST /admin/domain-packages` | 原子保存一个完整包快照 |

导入请求形如 `{"package": { ... }}`。更新已有包时必须同时提供 `expected_current_version`，避免覆盖他人刚发布的版本。每个空间保存一个当前领域包和历史快照。相同版本和相同内容可安全重复导入。已发布包版本和流程版本不可覆盖。数据库事务确保校验失败或写入失败时不会留下半份定义。

## 包结构

```json
{
  "package_id": "qms-quality",
  "version": "1.0.0",
  "name": "质量知识模型",
  "description": "检验资料、对象和流程定义",
  "dependencies": [{"package_id": "shared-quality-vocabulary", "version": "1.2.0"}],
  "fields": [{"id": "material_type", "label": "材料类型", "type": "enum", "options": ["A", "B"]}],
  "object_types": [{"id": "Inspection", "label": "检验项"}],
  "relationship_types": [{"id": "APPLIES_TO", "source_type": "Inspection", "target_type": "Inspection"}],
  "interfaces": [{"id": "inspection.lookup", "object_type": "Inspection", "mode": "query"}],
  "actions": [{"id": "request_review", "label": "请求人工复核", "execution_mode": "external"}],
  "processes": [{
    "id": "incoming-inspection",
    "entry_step_id": "start",
    "steps": [{"id": "start", "type": "task"}, {"id": "finish", "type": "end"}],
    "edges": [{"source": "start", "target": "finish", "outcome": "approve"}]
  }],
  "rules": [{"id":"temperature-range", "input_key":"temperature", "input_type":"number", "unit":"C", "minimum":10, "maximum":80, "evidence_ids":["ev-1"]}],
  "evidence_mappings": [{"id":"inspection-manual", "source_id":"manual-1", "evidence_ids":["ev-1"]}],
  "test_cases": []
}
```

每项定义必须有稳定且唯一的 `id`。字段类型支持 `string`、`number`、`boolean`、`enum` 和 `date`，可用 `required: false` 声明选填项。关系端点和接口对象类型会做引用检查。流程步骤使用 `id`，入口由 `entry_step_id` 指定，连线需提供 `source`、`target` 和 `outcome`，结束步骤标记 `type: end` 或 `end: true`。步骤可引用包字段形成动态表单，并引用规则定义。规则支持声明式数值范围与单位，输入和匹配结果连同证据保存在流程实例和事件中。流程版本可单独指定，缺省使用领域包版本。导入时会校验引用、可达性、出口和结束节点。相同步骤上的结果与选项只能指向一个目标，结束步骤不能有出边，避免事件转移出现歧义。流程定义也会拒绝脚本或执行代码。

`GET /process-definitions` 列出历史和当前定义，按流程 ID 与版本去重。`GET /process-definitions/{process_id}/versions/{version_id}` 读取单个定义。创建实例时使用 `process_id` 和 `process_version` 选择流程。实例保存定义快照，后续包升级不会更改已有实例的推进路径。提交事件时以当前步骤的 `outcome` 及可选 `option_id` 选择连线，进入结束步骤后状态变为 `completed`。`POST /process-definitions/{process_id}/versions/{version_id}/simulate` 只读试跑观察序列，不创建实例或事件。`GET /knowledge/schema` 返回空间字段、对象、关系、接口和 Action 描述。KnowHub 不执行 Action。

## 当前边界

已交付结构校验、依赖声明格式校验、版本差异预览、乐观并发保护、原子保存、审计记录、包与流程版本保留、声明式流程运行时、动态表单字段校验、范围规则观察记录、通用流程图呈现和只读模拟。旧偏焊样例库在服务启动时自动补齐领域包快照，不重写资料、对象或实例。依赖版本的跨包解析与锁定尚未实现。可视化编辑、撤销历史、流程定义激活以及跨空间复用尚未实现。JSON 包保存完整定义快照，发布语义由调用方显式完成。
