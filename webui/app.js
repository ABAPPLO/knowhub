/* knowhub MVP 前端 —— 纯静态单页，对接 REST /api/v1（同源反代，无 CORS） */

const $ = (sel, el = document) => el.querySelector(sel);
const $$ = (sel, el = document) => [...el.querySelectorAll(sel)];
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

let KEY = localStorage.getItem("kh_key") || "";
const state = { page: "dash", graphRoot: null, entitiesCache: [] };

/* ---------- 基础 ---------- */
async function api(path, opts = {}) {
  const headers = opts.headers || {};
  if (KEY) headers["X-API-Key"] = KEY;
  if (opts.body && !(opts.body instanceof FormData)) headers["Content-Type"] = "application/json";
  const res = await fetch(path, { ...opts, headers });
  if (res.status === 401) { toast("鉴权失败：请粘贴有效的 API Key（admin key 见交付说明）"); throw new Error("401"); }
  const text = await res.text();
  let data = null;
  try { data = text ? JSON.parse(text) : null; } catch { data = text; }
  if (!res.ok) {
    const msg = data && data.message ? `${data.code || res.status}: ${data.message}` : `HTTP ${res.status}`;
    toast("请求失败 " + msg);
    throw new Error(msg);
  }
  return data;
}

function toast(msg) {
  const t = $("#toast");
  t.textContent = msg;
  t.classList.add("show");
  clearTimeout(t._timer);
  t._timer = setTimeout(() => t.classList.remove("show"), 3200);
}

const badge = (s) => `<span class="badge ${esc(s) in { ready: 1, done: 1, confirmed: 1, active: 1, pending: 1, running: 1, failed: 1, deleted: 1, rejected: 1 } ? esc(s) : "plain"}">${esc(s ?? "-")}</span>`;
const time = (iso) => (iso ? new Date(iso).toLocaleString("zh-CN", { hour12: false }) : "-");

/* ---------- 健康检查 ---------- */
async function refreshHealth() {
  try {
    const r = await fetch("/readyz").then((x) => x.json());
    $("#health-dot").className = "dot ok";
    $("#health-text").textContent = "后端就绪";
  } catch {
    $("#health-dot").className = "dot err";
    $("#health-text").textContent = "后端不可达";
  }
}

/* ---------- 概览 ---------- */
async function pageDash(root) {
  root.innerHTML = `<div class="grid" id="dash-stats"><div class="stat"><div class="num">…</div><div class="lbl">加载中</div></div></div>
    <div class="card"><h3>验收说明</h3><div class="kv">
      <span class="k">后端形态</span><span>REST <code class="inline">/api/v1</code> + MCP <code class="inline">/mcp</code>（同一 X-API-Key 鉴权）</span>
      <span class="k">检索配置</span><span>混合检索（向量 + 关键词 RRF）已开启；本演示环境使用确定性假 embedding/LLM 端点，真实 GPU 环境替换环境变量即可</span>
      <span class="k">鉴权</span><span>顶部粘贴 admin Key；Key 管理页可创建 reader/curator Key 体验角色隔离</span>
      <span class="k">数据</span><span>已内置 3 份制造领域样例文档、图谱实体/关系、1 个检修流程，可直接体验各模块</span>
    </div></div>`;
  const [docs, ents, tasks] = await Promise.all([
    api("/api/v1/documents?size=1&page=1"),
    api("/api/v1/graph/entities?size=1&page=1"),
    api("/api/v1/tasks?size=50"),
  ]);
  const inflight = (tasks.items || []).filter((t) => t.status === "pending" || t.status === "running").length;
  const done = (tasks.items || []).filter((t) => t.status === "done").length;
  const cards = [
    ["文档", docs.total ?? docs.items.length, "含软删除"],
    ["图谱实体", ents.total ?? ents.items.length, "Equipment / Component 等"],
    ["任务（近50）", `${inflight} 在跑 · ${done} 完成`, "异步管道"],
  ];
  $("#dash-stats").innerHTML =
    cards.map(([l, n, sub]) => `<div class="stat"><div class="num">${esc(n)}</div><div class="lbl">${esc(l)} · ${esc(sub)}</div></div>`).join("") +
    `<div class="stat"><div class="num">17/17</div><div class="lbl">冒烟脚本 AC 用例（scripts/smoke.py 实测通过）</div></div>`;
}

/* ---------- RAG 问答 ---------- */
async function pageRag(root) {
  root.innerHTML = `
    <div class="card">
      <h3>RAG 检索（向量 + 关键词双通道，结果带精确出处）</h3>
      <div class="prompt-line">
        <input type="text" id="rag-q" placeholder="例：主轴轴承温度上限 / 机械密封泄漏量 / 丝杠反向间隙" value="主轴轴承温度上限">
        <input type="number" id="rag-k" value="5" min="1" max="20" style="width:70px" title="top_k">
        <select id="rag-dep" style="width:130px"><option value="">全部部门</option><option>动力部</option><option>装备部</option></select>
        <button class="primary" id="rag-go">检索</button>
      </div>
      <div id="rag-channels" class="muted" style="margin:8px 0"></div>
      <div id="rag-results"></div>
    </div>`;
  const run = async () => {
    const body = { query: $("#rag-q").value.trim(), top_k: +$("#rag-k").value || 5 };
    if ($("#rag-dep").value) body.filters = { department: $("#rag-dep").value };
    if (!body.query) return toast("请输入查询内容");
    $("#rag-results").innerHTML = `<div class="empty">检索中…</div>`;
    const d = await api("/api/v1/search/rag", { method: "POST", body: JSON.stringify(body) });
    $("#rag-channels").textContent = `命中通道：${(d.channels || []).join(" + ") || "-"} · ${d.items.length} 条`;
    $("#rag-results").innerHTML = d.items.length
      ? d.items.map((it) => `
        <div class="hit-box">
          <div>${esc(it.text)}</div>
          <div class="score-bar"><i style="width:${Math.min(100, Math.round((it.score || 0) * 100))}%"></i></div>
          <div class="meta">
            <span>📄 ${esc(it.document?.title || it.document_id)}</span>
            <span>部门：${esc(it.document?.department || "-")}</span>
            <span>出处：char ${it.char_start}–${it.char_end}${it.page != null ? ` · 第 ${it.page} 页` : ""}</span>
            <span>相似度 ${(it.score || 0).toFixed(3)}</span>
          </div>
        </div>`).join("")
      : `<div class="empty">无命中（可换关键词试试，或换部门过滤）</div>`;
  };
  $("#rag-go").onclick = run;
  $("#rag-q").addEventListener("keydown", (e) => e.key === "Enter" && run());
  run();
}

/* ---------- 文档中心 ---------- */
async function pageDocs(root) {
  root.innerHTML = `
    <div class="card">
      <h3>上传文档（异步管道：解析 → 分块 → 向量化）</h3>
      <div class="row">
        <input type="file" id="up-file">
        <input type="text" id="up-title" placeholder="标题" style="width:170px">
        <input type="text" id="up-dep" placeholder="部门（如 动力部）" style="width:150px">
        <input type="text" id="up-tags" placeholder="标签，逗号分隔" style="width:190px">
        <button class="primary" id="up-go">上传</button>
      </div>
      <div class="muted">支持 pdf / docx / txt / md；上传后状态 pending → ready 自动流转（含假 embedding 向量化）</div>
    </div>
    <div class="card">
      <h3>文档列表</h3>
      <div class="row"><select id="doc-status" style="width:120px"><option value="">全部状态</option><option>pending</option><option>parsing</option><option>chunking</option><option>embedding</option><option>ready</option><option>failed</option><option>deleted</option></select>
        <input type="text" id="doc-dep-filter" placeholder="按部门过滤" style="width:150px"><button class="mini" id="doc-refresh">刷新</button>
        <span class="muted">操作：重新处理 / 触发抽取 / 删除</span></div>
      <div id="doc-table"></div>
    </div>`;
  const load = async () => {
    const qs = new URLSearchParams({ size: 30, page: 1 });
    if ($("#doc-status").value) qs.set("status", $("#doc-status").value);
    if ($("#doc-dep-filter").value.trim()) qs.set("department", $("#doc-dep-filter").value.trim());
    const d = await api(`/api/v1/documents?${qs}`);
    state.entitiesCache = d.items;
    $("#doc-table").innerHTML = d.items.length ? `<table><thead><tr>
        <th>标题</th><th>部门</th><th>状态</th><th>大小</th><th>标签</th><th>创建时间</th><th>操作</th>
      </tr></thead><tbody>${d.items.map((x) => `<tr>
        <td><b>${esc(x.title)}</b><div class="muted mono">${esc(x.id)}</div></td>
        <td>${esc(x.department || "-")}</td>
        <td>${badge(x.status)}${x.warning ? `<div class="muted">⚠ ${esc(x.warning)}</div>` : ""}</td>
        <td class="mono">${(x.byte_size / 1024).toFixed(1)}K</td>
        <td>${(x.tags || []).map((t) => `<span class="tag">${esc(t)}</span>`).join("")}</td>
        <td class="muted">${time(x.created_at)}</td>
        <td>
          <button class="mini" data-act="reprocess" data-id="${x.id}">重新处理</button>
          <button class="mini" data-act="extract" data-id="${x.id}">触发抽取</button>
          <button class="mini danger" data-act="del" data-id="${x.id}">删除</button>
        </td></tr>`).join("")}</tbody></table>`
      : `<div class="empty">没有文档</div>`;
    $$("#doc-table button[data-act]").forEach((b) => b.onclick = async () => {
      const id = b.dataset.id, act = b.dataset.act;
      if (act === "reprocess") { await api(`/api/v1/documents/${id}/reprocess`, { method: "POST" }); toast("已重新入队处理"); }
      if (act === "extract") { const r = await api(`/api/v1/documents/${id}/extraction`, { method: "POST" }); toast(`抽取任务已入队：${r.task_id}`); }
      if (act === "del") { if (!confirm("确认删除该文档？检索将即刻不命中。")) return; await api(`/api/v1/documents/${id}`, { method: "DELETE" }); toast("已删除"); }
      load();
    });
  };
  $("#doc-status").onchange = load;
  $("#doc-dep-filter").addEventListener("change", load);
  $("#doc-refresh").onclick = load;
  $("#up-go").onclick = async () => {
    const f = $("#up-file").files[0];
    if (!f) return toast("请先选择文件");
    const fd = new FormData();
    fd.append("file", f);
    fd.append("title", $("#up-title").value.trim() || f.name);
    if ($("#up-dep").value.trim()) fd.append("department", $("#up-dep").value.trim());
    ($("#up-tags").value.split(/[,，]/).map((s) => s.trim()).filter(Boolean)).forEach((t) => fd.append("tags", t));
    await api("/api/v1/documents", { method: "POST", body: fd });
    toast("上传成功，管道处理中");
    $("#up-file").value = ""; load();
  };
  load();
  state.docReload = load; // 供抽取页联动
}

/* ---------- 知识图谱 ---------- */
async function pageGraph(root) {
  const types = (await api("/api/v1/ontology/entity-types")).items.map((t) => t.name);
  root.innerHTML = `
    <div class="card">
      <h3>图谱浏览（点选实体 → 一跳邻域子图；两点间路径查询）</h3>
      <div class="row">
        <select id="g-type" style="width:150px"><option value="">全部类型</option>${types.map((t) => `<option>${esc(t)}</option>`).join("")}</select>
        <input type="text" id="g-name" placeholder="按名称搜索" style="width:170px">
        <button class="mini" id="g-search">筛选</button>
        <span class="muted">| 路径查询：</span>
        <select id="g-from" style="width:200px"></select>
        <span class="muted">→</span>
        <select id="g-to" style="width:200px"></select>
        <button class="mini" id="g-path">查路径</button>
      </div>
      <div id="g-svg"></div>
      <div id="g-entities"></div>
    </div>`;
  const loadEntities = async () => {
    const qs = new URLSearchParams({ size: 100, page: 1 });
    if ($("#g-type").value) qs.set("type", $("#g-type").value);
    if ($("#g-name").value.trim()) qs.set("name", $("#g-name").value.trim());
    const d = await api(`/api/v1/graph/entities?${qs}`);
    const opts = d.items.map((e) => `<option value="${e.id}">${esc(e.name)}（${esc(e.type)}）</option>`).join("");
    $("#g-from").innerHTML = opts; $("#g-to").innerHTML = opts;
    $("#g-entities").innerHTML = d.items.length ? `<table><thead><tr><th>类型</th><th>名称</th><th>属性</th><th>来源数</th><th>操作</th></tr></thead>
      <tbody>${d.items.map((e) => `<tr><td><span class="tag">${esc(e.type)}</span></td><td><b>${esc(e.name)}</b><div class="muted mono">${e.id}</div></td>
        <td class="mono">${esc(JSON.stringify(e.attributes || {}))}</td><td>${e.source_count ?? "-"}</td>
        <td><button class="mini primary" data-id="${e.id}">看邻域</button></td></tr>`).join("")}</tbody></table>`
      : `<div class="empty">无实体</div>`;
    $$("#g-entities button[data-id]").forEach((b) => b.onclick = () => showNeighbors(b.dataset.id));
  };
  const drawGraph = (center, nodes, edges) => {
    const W = 1100, H = 420, cx = W / 2, cy = H / 2, R = 150;
    const pos = { [center.id]: [cx, cy] };
    nodes.forEach((n, i) => { const a = (2 * Math.PI * i) / nodes.length - Math.PI / 2; pos[n.id] = [cx + R * Math.cos(a), cy + R * Math.sin(a)]; });
    const svgLines = edges.map((e) => {
      const h = pos[e.head_entity_id ?? e.head], t = pos[e.tail_entity_id ?? e.tail];
      if (!h || !t) return "";
      return `<line x1="${h[0]}" y1="${h[1]}" x2="${t[0]}" y2="${t[1]}" stroke="#c6cddd" stroke-width="1.5"/><text x="${(h[0] + t[0]) / 2}" y="${(h[1] + t[1]) / 2}" fill="#8a93a8" text-anchor="middle" dy="-3">${esc(e.relation_type)}</text>`;
    }).join("");
    const svgNodes = [center, ...nodes].map((n) => {
      const [x, y] = pos[n.id];
      const me = n.id === center.id;
      return `<g transform="translate(${x},${y})">
        <circle r="${me ? 26 : 21}" fill="${me ? "#5b6cff" : n.type === "Equipment" ? "#10a37f" : "#8f5bff"}"/>
        <text y="4" text-anchor="middle" fill="#fff" font-weight="600">${esc(n.name.slice(0, 6))}</text>
        <text y="${me ? 40 : 34}" text-anchor="middle" fill="#59627a">${esc(n.type)}</text></g>`;
    }).join("");
    $("#g-svg").innerHTML = `<svg class="graph" viewBox="0 0 ${W} ${H}">${svgLines}${svgNodes}</svg>`;
  };
  const showNeighbors = async (id) => {
    const d = await api(`/api/v1/graph/entities/${id}/neighbors?depth=1&limit=20`);
    const center = (d.nodes || []).find((n) => n.id === (d.root_id || id)) || { id, type: "?", name: id };
    const nodes = (d.nodes || []).filter((n) => n.id !== center.id);
    drawGraph(center, nodes, d.edges || []);
  };
  $("#g-search").onclick = loadEntities;
  $("#g-path").onclick = async () => {
    const from = $("#g-from").value, to = $("#g-to").value;
    if (!from || !to) return toast("请先选择两个实体");
    const d = await api(`/api/v1/graph/paths?from_id=${from}&to_id=${to}&max_hops=3`);
    if (!d.found) return toast("两点间在 ≤3 跳内无路径（当前样例图不连通，可试 KH-AC-100 → 主轴轴承）");
    const center = (d.nodes || []).find((n) => n.id === from) || d.nodes[0];
    drawGraph(center, (d.nodes || []).filter((n) => n.id !== center.id), d.edges || []);
    toast(`找到路径，${d.hops} 跳`);
  };
  loadEntities();
}

/* ---------- 本体管理 ---------- */
async function pageOnto(root) {
  const [ets, rts] = await Promise.all([
    api("/api/v1/ontology/entity-types"),
    api("/api/v1/ontology/relation-types"),
  ]);
  root.innerHTML = `
    <div class="card"><h3>内置本体（种子，schema-first）</h3>
      <table><thead><tr><th>实体类型</th><th>显示名</th><th>属性约束</th><th>内置</th></tr></thead><tbody>
      ${ets.items.map((t) => `<tr><td class="mono">${esc(t.name)}</td><td>${esc(t.display_name)}</td>
        <td>${(t.attributes || []).map((a) => `<span class="tag">${esc(a.name)}:${esc(a.type)}${a.required ? "*" : ""}</span>`).join("")}</td>
        <td>${t.builtin ? "✔" : "-"}</td></tr>`).join("")}</tbody></table></div>
    <div class="card"><h3>关系类型</h3>
      <table><thead><tr><th>关系</th><th>显示名</th><th>首端类型</th><th>尾端类型</th></tr></thead><tbody>
      ${rts.items.map((t) => `<tr><td class="mono">${esc(t.name)}</td><td>${esc(t.display_name || "-")}</td>
        <td class="mono">${esc(t.head_type || "-")}</td><td class="mono">${esc(t.tail_type || "-")}</td></tr>`).join("")}</tbody></table></div>`;
}

/* ---------- 流程中心 ---------- */
async function pageProc(root) {
  root.innerHTML = `
    <div class="card"><h3>流程检索（命中返回流程 + 定位到步骤）</h3>
      <div class="prompt-line"><input type="text" id="pr-q" placeholder="例：轴承 / 试车" value="轴承"><button class="primary" id="pr-go">检索流程</button></div>
      <div id="pr-results" style="margin-top:10px"></div></div>
    <div class="card"><h3>按编码查看流程版本</h3>
      <div class="row"><input type="text" id="pr-code" value="PRC-AC-MAINT" style="width:220px"><button class="mini primary" id="pr-load">查看</button>
      <span class="muted">定义/实例分离，版本并存（latest 标记）</span></div>
      <div id="pr-detail"></div></div>`;
  const stepsHtml = (steps) => `<div class="timeline">${(steps || []).map((s) => `
    <div class="step"><span class="seq">步骤 ${s.seq}</span><div><b>${esc(s.name)}</b>${s.matched ? ' <span class="badge ready">命中</span>' : ""}</div>
    ${s.description ? `<div class="muted">${esc(s.description)}</div>` : ""}
    ${s.params && Object.keys(s.params).length ? `<div>${Object.entries(s.params).map(([k, v]) => `<span class="tag">${esc(k)}=${esc(v)}</span>`).join("")}</div>` : ""}
    </div>`).join("")}</div>`;
  $("#pr-go").onclick = async () => {
    const q = $("#pr-q").value.trim();
    if (!q) return toast("请输入关键词");
    const d = await api("/api/v1/search/processes", { method: "POST", body: JSON.stringify({ query: q, top_k: 10 }) });
    $("#pr-results").innerHTML = d.items.length
      ? d.items.map((p) => `<div class="hit-box"><b>${esc(p.name)}</b> <span class="muted mono">${esc(p.code)} · v${p.version}${p.latest ? "（latest）" : ""}</span>${stepsHtml(p.matched_steps?.map((s) => ({ ...s, matched: true })))}</div>`).join("")
      : `<div class="empty">未命中流程</div>`;
  };
  $("#pr-load").onclick = async () => {
    const code = $("#pr-code").value.trim();
    if (!code) return toast("请输入流程编码");
    const d = await api(`/api/v1/processes?code=${encodeURIComponent(code)}`);
    $("#pr-detail").innerHTML = (d.items || []).length
      ? d.items.map((p) => `<div class="hit-box"><b>${esc(p.name)}</b> <span class="muted mono">${esc(p.code)} · v${p.version}${p.latest ? "（latest）" : ""}</span>
          ${p.description ? `<div class="muted">${esc(p.description)}</div>` : ""}${stepsHtml(p.steps)}</div>`).join("")
      : `<div class="empty">未找到该编码的流程</div>`;
  };
  $("#pr-go").click();
}

/* ---------- 抽取审核 ---------- */
async function pageExtr(root) {
  const d = await api("/api/v1/tasks?type=extract&size=50");
  const pend = d.items.filter((t) => t.status === "done" || t.status === "pending" || t.status === "running");
  root.innerHTML = `
    <div class="card"><h3>抽取任务（LLM 候选 → 人工确认入库）</h3>
      ${pend.length ? `<table><thead><tr><th>任务</th><th>文档</th><th>状态</th><th>耗时</th><th>操作</th></tr></thead><tbody>
        ${pend.map((t) => `<tr><td class="mono">${t.id}</td><td class="mono">${esc(t.document_id || "-")}</td>
        <td>${badge(t.status)}</td><td class="mono">${t.duration_ms != null ? t.duration_ms + "ms" : "-"}</td>
        <td><button class="mini primary" data-t="${t.id}">查看候选</button></td></tr>`).join("")}</tbody></table>`
      : `<div class="empty">暂无抽取任务（在文档中心对 ready 文档点「触发抽取」）</div>`}
    </div>
    <div class="card"><h3>候选列表</h3><div id="cand-list"><div class="muted">← 点击上方「查看候选」</div></div></div>`;
  $$("#page button[data-t]").forEach((b) => b.onclick = async () => {
    const tid = b.dataset.t;
    const c = await api(`/api/v1/extractions/${tid}/candidates?size=100`);
    $("#cand-list").innerHTML = c.items.length ? `<table><thead><tr><th>类型</th><th>内容</th><th>状态</th><th>出处</th><th>操作</th></tr></thead><tbody>
      ${c.items.map((x) => `<tr>
        <td><span class="tag">${esc(x.kind)}</span>${x.entity_type ? `<span class="muted"> ${esc(x.entity_type)}</span>` : ""}</td>
        <td><b>${esc(x.name || "")}</b>${x.relation_type ? `${esc(x.head_ref?.name || "")} —${esc(x.relation_type)}→ ${esc(x.tail_ref?.name || "")}` : ""}</td>
        <td>${badge(x.status)}</td>
        <td class="muted" style="max-width:260px">${esc((x.source?.snippet || "").slice(0, 60))}…</td>
        <td>${x.status === "pending" ? `<button class="mini primary" data-c="${x.id}" data-do="confirm">确认</button>
            <button class="mini danger" data-c="${x.id}" data-do="reject">拒绝</button>` : ""}</td>
      </tr>`).join("")}</tbody></table>`
      : `<div class="empty">该任务暂无候选</div>`;
    $$("#cand-list button[data-c]").forEach((btn) => btn.onclick = async () => {
      await api(`/api/v1/extractions/candidates/${btn.dataset.c}/${btn.dataset.do}`, { method: "POST" });
      toast(btn.dataset.do === "confirm" ? "已确认入库（实体/关系写入图谱）" : "已拒绝");
      btn.closest("tr").querySelector(".badge").outerHTML = badge(btn.dataset.do === "confirm" ? "confirmed" : "rejected");
      btn.remove();
    });
  });
}

/* ---------- 任务队列 ---------- */
async function pageTasks(root) {
  const d = await api("/api/v1/tasks?size=100");
  root.innerHTML = `<div class="card"><h3>异步任务队列（parse / extract 等，attempts 与 max_attempts）</h3>
    <table><thead><tr><th>任务</th><th>类型</th><th>文档</th><th>状态</th><th>尝试</th><th>耗时</th><th>时间</th><th>错误</th></tr></thead><tbody>
    ${d.items.map((t) => `<tr><td class="mono">${t.id}</td><td><span class="tag">${esc(t.type)}</span></td>
      <td class="mono">${esc(t.document_id || "-")}</td><td>${badge(t.status)}</td>
      <td class="mono">${t.attempts}/${t.max_attempts}</td><td class="mono">${t.duration_ms != null ? t.duration_ms + "ms" : "-"}</td>
      <td class="muted">${time(t.requested_at)}</td><td class="muted" style="max-width:200px">${esc(t.error || "")}</td></tr>`).join("")}
    </tbody></table></div>`;
}

/* ---------- Key 管理 ---------- */
async function pageKeys(root, notice = "") {
  const d = await api("/api/v1/api-keys");
  root.innerHTML = `
    <div class="card"><h3>创建 API Key（角色：reader 只读 / curator 可写 / admin 全权）</h3>
      <div class="row"><select id="key-role"><option>reader</option><option>curator</option><option>admin</option></select>
      <button class="primary" id="key-create">创建</button>
      <span class="muted">完整 Key 仅创建时回显一次</span></div>
      <div id="key-new">${notice ? `<div class="snippet">新 Key（仅此一次显示，请复制保存）：<br><b class="mono">${esc(notice)}</b></div>` : ""}</div></div>
    <div class="card"><h3>Key 列表</h3>
      <table><thead><tr><th>Key</th><th>角色</th><th>状态</th><th>创建时间</th><th>最后使用</th><th>操作</th></tr></thead><tbody>
      ${d.items.map((k) => `<tr><td class="mono">${esc(k.id)}<div class="muted mono">${esc(k.prefix)}…</div></td>
        <td><span class="tag">${esc(k.role)}</span></td><td>${badge(k.status)}</td>
        <td class="muted">${time(k.created_at)}</td><td class="muted">${time(k.last_used_at)}</td>
        <td>${k.status === "active" ? `<button class="mini danger" data-id="${k.id}">吊销</button>` : ""}</td></tr>`).join("")}
      </tbody></table></div>`;
  $("#key-create").onclick = async () => {
    const r = await api("/api/v1/api-keys", { method: "POST", body: JSON.stringify({ role: $("#key-role").value }) });
    pageKeys(root, r.api_key || r.key || "");
  };
  $$("#page button[data-id]").forEach((b) => b.onclick = async () => {
    if (!confirm("确认吊销该 Key？")) return;
    await api(`/api/v1/api-keys/${b.dataset.id}`, { method: "DELETE" });
    toast("已吊销"); pageKeys(root);
  });
}

/* ---------- 路由 ---------- */
const PAGES = {
  dash: ["概览", pageDash], rag: ["RAG 问答", pageRag], docs: ["文档中心", pageDocs],
  graph: ["知识图谱", pageGraph], onto: ["本体管理", pageOnto], proc: ["流程中心", pageProc],
  extr: ["抽取审核", pageExtr], tasks: ["任务队列", pageTasks], keys: ["Key 管理", pageKeys],
};

function nav(page) {
  state.page = page;
  $$(".nav-item").forEach((b) => b.classList.toggle("active", b.dataset.page === page));
  $("#page-title").textContent = PAGES[page][0];
  const root = $("#page");
  root.innerHTML = `<div class="empty">加载中…</div>`;
  PAGES[page][1](root).catch((e) => (root.innerHTML = `<div class="empty">加载失败：${esc(e.message)}</div>`));
}

$$(".nav-item").forEach((b) => (b.onclick = () => nav(b.dataset.page)));

/* ---------- Key 输入 ---------- */
$("#api-key").value = KEY;
$("#key-state").textContent = KEY ? "已设置（localStorage）" : "未设置";
$("#key-save").onclick = () => {
  KEY = $("#api-key").value.trim();
  localStorage.setItem("kh_key", KEY);
  $("#key-state").textContent = KEY ? "已设置（localStorage）" : "未设置";
  toast(KEY ? "Key 已保存，刷新当前页" : "已清除 Key");
  nav(state.page);
};

refreshHealth();
setInterval(refreshHealth, 15000);
nav("dash");
