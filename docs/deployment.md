# knowhub 部署与接入文档（NFR-D4）

## 1. 启动（NFR-D1 一键自举）

```bash
# 内网环境（默认即可跑，无需外网；模型端点按需配置）
KNOWHUB_ADMIN_API_KEY=kh_0123456789abcdef0123456789abcdef \
docker compose up -d

# 自举内容（app 启动期自动完成）：
#   1) 建库建表（含 pgvector / pg_trgm 扩展与索引）
#   2) 内置制造领域本体种子（幂等，不覆盖管理员修改）
#   3) bootstrap admin API Key（仅当无 active admin 时创建）
#   4) 在跑态任务恢复（NFR-R2）
# 就绪探针：curl http://localhost:8000/readyz → {"status":"ready"}
```

- 首次启动即完成初始化，`docker compose down`（不加 `-v`）后重启数据不丢（pgdata / files 卷，NFR-R1）。
- `KNOWHUB_ADMIN_API_KEY` 必须形如 `kh_<32 位小写十六进制>`（例：`openssl rand -hex 16 | sed 's/^/kh_/'`）。
  bootstrap 完成后可经 Key 管理接口吊销轮换。

## 2. 环境变量表（NFR-D3 唯一配置面，design.md §11.2）

| 变量 | 默认 | 说明 |
| --- | --- | --- |
| `KNOWHUB_PORT` | `8000` | 监听端口 |
| `KNOWHUB_DATABASE_URL` | `postgresql+asyncpg://knowhub:knowhub@postgres:5432/knowhub` | 连接串（口令在日志中全脱敏） |
| `KNOWHUB_FILES_DIR` | `/data/files` | 上传原件目录 |
| `KNOWHUB_ADMIN_API_KEY` | （空） | bootstrap admin Key；启动期无任何 active admin Key 时创建 |
| `EMBEDDING_BASE_URL` | （空） | embedding 端点（OpenAI 兼容 `/v1/embeddings`，如 vLLM/Ollama 承载 BGE 系中文模型）；空=能力未配置 |
| `EMBEDDING_MODEL` | `bge-large-zh-v1.5` | embedding 模型名（不硬编码，经配置注入） |
| `EMBEDDING_DIMENSION` | `1024` | 向量维度；**首次建库时固化**（见 §4 注意事项） |
| `EMBEDDING_API_KEY` | （空） | 端点鉴权（Bearer） |
| `EMBEDDING_TIMEOUT` | `30` | 秒 |
| `EXTRACTION_BASE_URL` | （空） | 抽取 LLM 端点（OpenAI 兼容 `/v1/chat/completions`）；空=触发抽取返回 503 |
| `EXTRACTION_MODEL` | （空） | 抽取模型名 |
| `EXTRACTION_API_KEY` / `EXTRACTION_TIMEOUT` | （空）/ `120` | — |
| `HYBRID_SEARCH_ENABLED` | `false` | 混合检索开关（P2；开启=向量+trigram 双通道 RRF 融合） |
| `RERANK_BASE_URL` | （空） | 重排端点（P2；空=不重排） |
| `KNOWHUB_LOG_LEVEL` | `INFO` | 日志级别（JSON 行 → stdout） |
| `KNOWHUB_HNSW_EF_SEARCH` | `200` | pgvector HNSW ef_search 调优 |
| `KNOWHUB_EMBED_BATCH_SIZE` / `KNOWHUB_EMBED_CONCURRENCY` | `32` / `8` | embedding 批大小 / 在途并发信号量 |
| `KNOWHUB_PARSE_TIMEOUT` | `120` | 单文件解析超时（秒，NFR-S3） |

## 3. 最小调用示例

### 3.1 REST（curl）

```bash
KEY=kh_0123456789abcdef0123456789abcdef

# 上传文档（multipart；标签为可重复字段 tags）
curl -s -H "X-API-Key: $KEY" -F "file=@手册.pdf" -F "title=空压机手册" \
     -F "department=动力部" -F "tags=设备" -F "tags=巡检" \
     http://localhost:8000/api/v1/documents
# → {"document_id":"doc_…","status":"pending", …}

# RAG 检索（含元数据过滤）
curl -s -H "X-API-Key: $KEY" -H "Content-Type: application/json" \
     -d '{"query":"轴承温度上限","top_k":5,"filters":{"department":"动力部"}}' \
     http://localhost:8000/api/v1/search/rag
```

- 全部接口经 `X-API-Key` 鉴权（401 无 Key/无效，403 角色不足）；
  免鉴权白名单：`/healthz` `/readyz` `/openapi.json` `/docs`（NFR-S1）。
- 错误结构统一：`{"code","message","request_id","details"?}`；
  分页：`?page=1&size=20`（size ≤ 100）→ `{items,page,size,total}`；
  幂等：`POST /documents`、`POST /processes` 支持 `Idempotency-Key` 头（24h 内同指纹重放首响）。
- 完整端点清单见 `http://localhost:8000/openapi.json` 与 Swagger UI `/docs`。

### 3.2 MCP（官方 Python SDK，Streamable HTTP）

传输方式（design D-MCP 传输）：**Streamable HTTP**，端点 `http://localhost:8000/mcp`，
与 REST 同进程同鉴权（`X-API-Key`）；不提供 stdio。stateless 模式（无需维护会话 ID）。

```python
# pip install "mcp>=1.2,<2"
import asyncio
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

KEY = "kh_0123456789abcdef0123456789abcdef"

async def main():
    async with streamablehttp_client(
        "http://localhost:8000/mcp", headers={"X-API-Key": KEY}
    ) as (read, write, _):
        async with ClientSession(read, write) as session:
            await session.initialize()
            tools = await session.list_tools()          # 发现：rag_search / graph_search / process_search
            print([t.name for t in tools.tools])
            result = await session.call_tool("rag_search", {"query": "轴承温度上限", "top_k": 3})
            print(result.content)

asyncio.run(main())
```

## 4. 运维要点

- **向量维度首启固化（RS-7）**：`chunks.embedding` 维度由首次建库时的 `EMBEDDING_DIMENSION` 决定；
  之后改维度需执行 `python scripts/reset_vectors.py --new-dimension <N>` 清列重灌（脚本头有完整步骤）。
- **能力未配置语义（NFR-D2）**：`EMBEDDING_BASE_URL` 未配置 → 检索/上传后向量化将给出
  `503 EMBEDDING_NOT_CONFIGURED`（明确错误，非空结果）；核心服务与已就绪功能不受影响。
- **就绪探针**：`/readyz` 在 PG 不可达时返回 503（`DEPENDENCY_UNAVAILABLE`），恢复后自动回 200。
- **指标**：`/metrics`（admin Key）暴露 QPS 计数、延迟直方图（桶 ≤ 2.5s）、任务积压 Gauge。
- **任务监控**：`GET /api/v1/tasks?type=parse&status=failed`（含耗时与可读错误）。
- **测试与验收**：
  - 单测：`pytest tests/unit`（无外部依赖）
  - 集成：`docker compose -f compose.test.yaml up -d --build && pytest tests/integration`
  - 冒烟：`python scripts/smoke.py --base-url http://localhost:8000 --admin-key $KEY`
  - 性能：`python scripts/bench.py --admin-key $KEY`（真实端点环境；报告落 `docs/benchmarks/`）
