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
  "processes": [],
  "rules": [],
  "test_cases": []
}
```

每项定义必须有稳定且唯一的 `id`。关系端点和接口对象类型会做引用检查。规则、流程和题集目前保存为声明式定义，后续迭代再连接到运行时流程、规则求值与检索评测。KnowHub 不执行 Action。已导入包不会改变已有流程实例，也不会自动把包内定义作为查询规则。

## 当前边界

P1 首步交付了结构校验、依赖检查、版本差异预览、乐观并发保护、原子保存和审计记录。可视化编辑、导入包依赖锁定、撤销历史、流程定义激活以及跨空间复用尚未实现。JSON 包保存完整定义快照，发布语义由调用方显式完成。
