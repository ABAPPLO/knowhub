# knowhub webui（MVP 验收前端）

零依赖静态单页 + 同源反代（`proxy.py`，纯 Python 标准库）：

- 静态页：`/`、`/index.html`、`/app.js`、`/style.css`
- 同源转发到后端：`/api/*`、`/healthz`、`/readyz`、`/metrics`、`/openapi.json`、`/docs*`、`/mcp*`（规避浏览器 CORS）

页面：概览 / RAG 问答 / 文档中心 / 知识图谱 / 本体管理 / 流程中心 / 抽取审核 / 任务队列 / Key 管理。

## 本地运行

```bash
KH_BACKEND=http://127.0.0.1:8000 python3 webui/proxy.py   # 默认监听 5173
```

## 服务器部署

见仓库根 `compose.cloud.yaml`（postgres + app + 假 embedding/LLM + webui 一键栈），用法见该文件头部注释。访问地址 `http://<服务器IP>:5173/`。
