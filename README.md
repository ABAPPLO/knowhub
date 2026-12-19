# knowhub — 集团知识库平台（知识层）

制造集团私有化部署的知识库平台知识层：文档 RAG、本体与知识图谱、流程知识，以 REST + MCP 双形态接口对内提供服务，供 agent 层直接接入。产品需求见 requirement.md，架构设计见 design.md。

## 技术栈

Python 3.12 + FastAPI + SQLAlchemy(async) · 单一 PostgreSQL 16（pgvector + pg_trgm）承载关系 / 向量 / 图邻接 / 任务队列 · 官方 MCP SDK（Streamable HTTP `/mcp`）· 零外部 SaaS。

## 快速开始

```bash
KNOWHUB_ADMIN_API_KEY=kh_0123456789abcdef0123456789abcdef docker compose up -d
curl http://localhost:8000/readyz        # {"status":"ready"}
# 部署/环境变量/REST 与 MCP 调用示例：docs/deployment.md
```

## 云端/服务器演示栈（含 webui 前端）

```bash
KNOWHUB_ADMIN_API_KEY=$(openssl rand -hex 16 | sed 's/^/kh_/') \
  docker compose -f compose.cloud.yaml up -d --build
curl http://localhost:8000/readyz
python3 scripts/seed_demo.py --base-url http://localhost:8000 --admin-key $KNOWHUB_ADMIN_API_KEY   # 灌样例数据
# 浏览器访问 http://<服务器IP>:5173/ ，API Key 用上面的 KNOWHUB_ADMIN_API_KEY
```

栈内含确定性假 embedding/LLM 端点（`docker/fake_sidecar.py`），RAG/抽取全链路可演示；接真实 GPU 模型端点的方法见 `compose.cloud.yaml` 头部注释。

## 测试（NFR-M1，一键命令）

```bash
pip install -e ".[dev]"

pytest tests/unit -q                      # 单测（无外部依赖）
docker compose -f compose.test.yaml up -d --build
pytest tests/integration -q               # 集成（compose.test.yaml 或本地 PG，见 tests/integration/conftest.py）
python scripts/smoke.py --base-url http://localhost:8000 --admin-key <admin-key>   # A3 冒烟证据
python scripts/bench.py --admin-key <admin-key>                                    # NFR-P* 性能实测
```

## 结构

```
src/knowhub/
├── app/        应用工厂、配置（全部环境变量）、鉴权/会话依赖
├── api/        REST 路由（薄层：参数/鉴权/错误映射）
├── core/       错误结构、ID、分页、日志、metrics
├── adapters/   存储适配层（NFR-M2）：relational / vector(pgvector) / graph(PG 邻接表+递归 CTE)
├── services/   业务层（REST 与 MCP 共用）
├── pipeline/   worker（任务循环/状态机）与文档解析器
├── mcp/        MCP server（FastMCP Streamable HTTP）与三工具
└── migrations/ 版本化 SQL + 幂等 runner
scripts/        smoke.py（冒烟）/ bench.py（性能实测）/ reset_vectors.py（维度变更）
```
