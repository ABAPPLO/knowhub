# KnowHub 平台架构 v0.1

**定位**　面向集团 Agent 和制造应用的知识基础设施。  
**边界**　KnowHub 管理知识、Ontology、流程状态、证据、权限和查询引用。外部 Agent 负责对话编排，MES、QMS、EAM 和设备系统负责业务执行。

[MVP 产品定义 v1](./KnowHub-MVP产品-v1.md)

## 0. 当前部署默认值

v0.1 的部署、认证与首批数据源已由平台先行定义，详见 [平台决策记录 001](./KnowHub-平台决策-001.md)。

- 部署于集团私有网络，组件默认不向公共 SaaS 发送知识或查询数据。
- 以应用身份为必需身份，存在实际用户时附加委托用户身份。
- 首批覆盖 NC-WT-02 草稿、只读主数据和监控告警事件。
- Demo 数据进入隔离评审区，不自动发布到生产知识空间。
- 业务系统差异通过连接器、命名空间和版本策略配置。

## 1. 架构原则

1. **业务对象优先**  
   文档、图谱和流程都通过稳定对象 ID 关联，调用方不依赖内部文件路径。

2. **知识与运行状态分离**  
   Procedure 和 ProcessDefinition 描述可复用知识。ProcessInstance 和 StepExecution 描述一次实际排查。

3. **证据贯穿所有结果**  
   文档片段、图谱关系、规则和流程步骤都可以回到 Evidence。

4. **查询与写入分离**  
   查询优先保证低延迟和权限过滤。写入通过版本、事件、幂等键和审计记录保证一致性。

5. **外部执行隔离**  
   KnowHub 可以定义 Action、校验前置条件和生成描述，但不直接执行 MES、QMS 或设备操作。

## 2. 逻辑模块

~~~
外部 Agent / MES / QMS / 异常监控
                 │ API / 事件
                 ▼
API Gateway
身份、限流、版本、审计
                 │
 ┌───────────────┼────────────────┐
 ▼               ▼                ▼
Knowledge API  Ontology API    Process API
RAG、证据      对象、关系       定义、实例、事件
 └───────────────┼────────────────┘
                 ▼
Policy & Provenance
权限、适用范围、版本、证据
                 │
 ┌───────────────┼────────────────┐
 ▼               ▼                ▼
文档与附件      业务对象图谱     流程状态与事件
搜索索引        向量索引         审计日志
~~~

## 3. 模块职责

### 3.1 API Gateway

- 统一 API 版本和错误格式
- 校验应用身份和用户身份
- 传递组织、工厂、产线和数据范围
- 处理限流、超时、请求追踪和审计关联 ID

### 3.2 Knowledge Service

- 文档、章节、Chunk 和 Evidence 查询
- 关键词、向量、结构化过滤和图谱过滤组合检索
- 返回答案、候选、证据不足、冲突和无结果状态
- 保存知识反馈和查询引用

### 3.3 Ontology Service

- 管理 Object type、Object、Relation、Interface 和 Action descriptor
- 支持对象详情、邻域查询、路径查询和关系证据回溯
- 保存候选关系、已确认关系和撤回关系
- 让流程、文档和制造对象使用同一套对象 ID

### 3.4 Process Service

- 保存 ProcessDefinition 和版本
- 创建 ProcessInstance
- 接受 transition 和 event 两种写入
- 使用 state_version、idempotency_key 和事件日志处理并发
- 返回当前步骤、实际路径、阻塞原因和时间线

### 3.5 Policy & Provenance

- 先做权限过滤，再做适用范围过滤
- 校验发布状态、有效时间和来源撤回状态
- 绑定 Evidence、source_system、content_hash 和 locator
- 对查询引用重新执行权限校验

### 3.6 Knowledge Production

- 接收 HTML、YAML、Markdown、PDF 和结构化数据
- 解析、去重、切片、抽取候选对象和关系
- 执行 Linter、版本比较和发布检查
- 草稿、审核、发布、撤回都形成审计记录

## 4. 存储边界

| 存储 | 主要内容 | 访问方式 |
| --- | --- | --- |
| Object Store | 原始文档、流程图、图片、附件 | 通过 Evidence 和受控 URI 访问 |
| Relational Store | 对象主表、版本、权限、流程状态、查询引用 | 事务读写 |
| Graph Store | Object、Relation、路径和关系证据 | 图查询服务访问 |
| Search Index | Chunk、字段、关键词和过滤字段 | Knowledge Service 访问 |
| Vector Index | 文本和多模态向量 | Knowledge Service 访问 |
| Event Store | ProcessEvent、幂等记录和状态变更 | Process Service 访问 |
| Audit Store | 查询、拒绝、发布、撤回和管理操作 | 只追加写入 |

v0.1 可以使用关系数据库加搜索引擎实现。图存储和向量存储通过接口隔离，避免第一版锁定具体产品。

## 5. 关键数据流

### 5.1 知识查询

1. 外部 Agent 提交问题和业务上下文。
2. Gateway 获取应用和用户身份。
3. Policy Service 计算权限交集。
4. Knowledge Service 执行关键词、向量和结构化过滤。
5. Ontology Service 补充对象关系和流程步骤。
6. Provenance Service 绑定证据、版本和适用范围。
7. Query Reference Service 保存最小引用。
8. API 返回结构化结果。

### 5.2 流程事件写入

1. 外部调用方提交事件、幂等键和预期状态版本。
2. Process Service 检查实例、流程版本、当前节点和权限。
3. 事务追加事件并更新 StepExecution。
4. 更新 ProcessSnapshot 和当前状态。
5. 返回状态版本和当前步骤。
6. 重复事件返回原回执，乱序事件返回 state_conflict。

### 5.3 知识发布

1. 导入源文件并保存原始内容。
2. 解析对象、关系、流程步骤和证据。
3. 执行结构检查、断链检查、规则冲突检查和权限检查。
4. 生成草稿版本。
5. 发布动作创建新版本状态。
6. 搜索索引、图谱和缓存按版本更新。
7. 撤回时停止返回正文和派生结果，并记录影响范围。

## 6. API 分层

~~~
/api/v1/knowledge/*
/api/v1/ontology/*
/api/v1/procedures/*
/api/v1/process-definitions/*
/api/v1/process-instances/*
/api/v1/evidence/*
/api/v1/actions/*
/api/v1/agent-memory/*
/api/v1/admin/*
~~~

外部 Agent 主要使用 knowledge、ontology、procedures、process-instances 和 agent-memory。管理员和知识生产者使用 admin 及治理相关接口。

## 7. 运行边界

KnowHub 内部可以运行以下逻辑。

- 文档解析和索引
- 对象与关系校验
- 权限过滤
- 流程状态机
- 证据绑定
- 查询引用保存
- 知识反馈和版本治理

以下逻辑保留在外部调用方。

- Agent 对话和追问
- 图片理解和语音理解
- MES、QMS、EAM 的业务调用
- 设备控制和返工执行
- 生产放行
- 面向工程师的最终报告编排

## 8. 首期实现顺序

1. 实现文档、知识页、版本、证据、权限和对象关系的基础数据结构，导入 NC-WT-02 隔离样例。
2. 完成知识生产界面，包括解析状态、候选页与关系审核、修订、发布、退回和撤回。
3. 完成消费界面与 Knowledge Query，检索知识页和原文证据，展示适用范围、冲突和结果状态。
4. 完成 Evidence 与 Ontology 对象/邻接关系 API，支持来源定位及图谱关系浏览。
5. 完成 ProcessDefinition、ProcessInstance 和幂等 ProcessEvent，满足告警关联排查回放。
6. 完成 QueryReference、身份鉴权、审计和权限回归测试。
7. 用标准问题集、负面用例和权限矩阵验证 MVP，确认后再接真实试点数据。
8. 根据评测结果再决定向量检索、图存储、OCR、真实数据连接器及 Semantica 适配器的引入顺序。

## 9. v0.1 的技术决策

- API 先采用 REST JSON，事件入口使用同一事件模型。
- 流程状态采用乐观锁和幂等写入。
- 证据是所有答案、关系和步骤的共同引用单位。
- 查询结果默认不产生流程副作用。
- 规则冲突返回可解释状态，不生成处置结论。
- 外部 Action 只返回描述、前置条件和审计要求。
- 查询引用默认保存 90 天，按命名空间覆盖。

本文件是平台架构基线。具体数据库、搜索引擎、图数据库和模型服务可以在不改变 API 与 Ontology 的前提下替换。
