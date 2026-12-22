# 领域模型包 v1

领域包把字段、对象类型、关系类型、查询接口、Action 描述、流程、规则与测试题作为一个版本化定义保存到单个知识空间。它是声明式 JSON，不接受脚本、命令或运行时执行代码。包中不得放置访问令牌、用户授权或流程实例。

## API

所有路由都在 `/api/v1` 下，并使用当前空间的 `X-KnowHub-Space`。预检可由空间编辑者或发布者执行，导入需要发布者权限。平台管理员可管理所有空间。

| 方法与路径 | 用途 |
| --- | --- |
| `GET /admin/domain-packages` | 读取当前空间已导入包，未导入时 `item` 为 `null` |
| `POST /admin/domain-packages/preview` | 验证定义并返回按定义类别分组的新增、变更和移除项 |
| `POST /admin/domain-packages` | 原子保存一个完整包快照 |

导入请求形如 `{"package": { ... }}`。更新已有包时必须同时提供 `expected_current_version`，避免覆盖他人刚发布的版本。现阶段每个空间保存一个当前领域包，内容变化时需使用同一 `package_id` 并提升版本号。相同版本和相同内容可安全重复导入。数据库事务确保校验失败或写入失败时不会留下半份定义。

## 包结构

```json
{
  "package_id": "qms-quality",
  "version": "1.0.0",
  "name": "质量知识模型",
  "description": "检验资料、对象和流程定义",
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
  "rules": [],
  "test_cases": []
}
```

每项定义必须有稳定且唯一的 `id`。关系端点和接口对象类型会做引用检查。流程步骤使用 `id`，入口由 `entry_step_id` 指定，连线需提供 `source`、`target` 和 `outcome`，结束步骤标记 `type: end` 或 `end: true`。流程版本可单独指定，缺省使用领域包版本。导入时会校验引用、可达性、出口和结束节点。相同步骤上的结果与选项只能指向一个目标，结束步骤不能有出边，避免事件转移出现歧义。流程定义也会拒绝脚本或执行代码。

`GET /process-definitions` 列出空间配置中的流程和当前领域包流程，按流程 ID 与版本去重。`GET /process-definitions/{process_id}/versions/{version_id}` 读取单个定义。创建实例时使用 `process_id` 和 `process_version` 选择流程。实例保存定义快照，后续包升级不会更改已有实例的推进路径。提交事件时以当前步骤的 `outcome` 及可选 `option_id` 选择连线，进入结束步骤后状态变为 `completed`。KnowHub 不执行 Action。

## 当前边界

P1 已交付结构校验、依赖检查、版本差异预览、乐观并发保护、原子保存、审计记录和声明式流程运行时接入。可视化编辑、导入包依赖锁定、撤销历史、流程定义激活以及跨空间复用尚未实现。JSON 包保存完整定义快照，发布语义由调用方显式完成。
