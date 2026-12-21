# knowhub — 集团知识库平台（知识层）

制造集团私有化部署的知识库平台，本期建设知识层：文档 RAG、本体与知识图谱、流程知识、图谱语义检索，并为 agent 层预留 MCP + REST 调用接口。

## 运行本机 MVP

需要 Python 3.11+。进入项目根目录，安装依赖并启动服务。

~~~shell
python -m pip install -r requirements.txt
python knowhub_mvp/app.py
~~~

打开 [知识检索](http://127.0.0.1:8766/) 或 [偏焊排查流程图](http://127.0.0.1:8766/#flow)。Windows 安装依赖后也可以双击「启动 KnowHub.cmd」。

- 知识消费支持关键词检索、手册原文、关系图谱、流程进度和查询引用。
- 知识生产支持导入、核对证据、编辑、审核与发布。
- 知识治理支持版本修订、撤回、恢复和审计。对外提供本机 REST 接口。

演示使用 NC-WT-02 样例。控制台自动取得本地管理权限，请勿转发端口或导入生产机密。检索不依赖大模型，未部署 MCP 服务。KnowHub 记录观察和候选原因，业务 Action 由外部系统负责，复核由人工完成。

[操作指南、接口权限及测试](knowhub_mvp/README.md) · [目标 API 契约](KnowHub-API-v0.1.openapi.yaml) · [流程联调样例](examples/nc-wt-02/requests.json)
