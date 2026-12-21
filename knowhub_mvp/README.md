# KnowHub 本机 MVP

## 打开与启动

双击项目根目录的 [启动 KnowHub.cmd](../启动%20KnowHub.cmd)。服务就绪后浏览器将打开 [KnowHub 控制台](http://127.0.0.1:8766/)。同一端口已有本产品运行时，脚本会复用已有服务。直接打开 HTML 文件无法使用数据库。

首次使用时，准备 Python 3.11 或以上版本，在项目根目录运行以下命令。

~~~powershell
python -m pip install -r requirements.txt
python knowhub_mvp/app.py
~~~

手动启动时在终端按 Ctrl+C 停止。使用其他端口可先设置环境变量 KNOWHUB_PORT。本机后台演示由 Python 进程运行，可从项目根目录用以下命令确认进程路径后停止。双击启动的前台服务直接按 Ctrl+C。

~~~powershell
$listener = Get-NetTCPConnection -LocalAddress 127.0.0.1 -LocalPort 8766 -State Listen
$service = Get-CimInstance Win32_Process -Filter "ProcessId=$($listener.OwningProcess)"
$service | Select-Object ProcessId,CommandLine
if ($service.CommandLine -match 'knowhub_mvp[\\/]app\.py') { Stop-Process -Id $service.ProcessId }
~~~

## 建议试用顺序

1. 在「知识检索」查询“个别随机偏焊，极柱表面要检查什么？”。对照 A1_02 节点原文、异常现象及候选原因，点开查询引用。检索框右侧可按工厂、产线、设备和告警码过滤。
2. 点击「展开图谱」。选择关联对象查看证据和相邻节点，橙色表示候选或有争议的知识。图中最多展示当前对象的 8 条邻接，右侧列出全部直接关系。API 支持查询两层。
3. 在「流程进度」查看六条分支或新建隔离实例。演示实例 pi-demo-01 位于 A1_02。选择“命中候选项”并记录 0.50 mm 后，因原文两个区间都包含边界，流程会转入人工复核。任何测量都不会执行现场动作。
4. 在「导入与审核」导入资料。单文件上限 5 MB、20 万字、5000 段。支持 UTF-8 TXT、Markdown、HTML、YAML、文本 PDF（最多 250 页）及 DOCX 正文。扫描件不做 OCR。先核对证据与建议关系，再编辑、退回或发布。发布后检索新资料的独特关键词。
5. 在「知识版本」修订、撤回或使用历史版本恢复为草稿。草稿需要重新发布。内置样例保持只读。查看「审计记录」或在「API 调试」运行查询。

## 排查交互

- 在图上点击任意节点查看原文和后续分支。只能预选当前步骤允许的去向。蓝色虚线展示预选路径，点击「提交观察结果」后才会记录事件。
- 拖动画布或在触屏上滑动。点击缩放百分比适应宽度，点击「定位」返回当前步骤。展开后按 Esc 收起。
- 在当前标签页切换实例、打开图谱或刷新时，暂存同一状态版本下的未提交观察。关闭标签页或实例版本改变后，旧草稿不再恢复。若提交时提示进度已变更，请先核对当前记录。
- 「暂不确定」保留当前节点。A 组命中后记录间隙，B 组命中后等待补充观察。到达人工复核状态后停止提交。排查记录中的步骤名可打开对应手册。

## 接口与权限

服务仅监听 127.0.0.1。控制台向本机浏览器自动签发管理会话，任何能在这台电脑打开页面的人均能管理演示数据。外部应用联调使用本机随机生成的 Bearer 凭据。不要分享 data 文件夹、转发端口或导入生产机密。

| 身份 | 能力 |
|---|---|
| console | 本机控制台，管理发布与测试 |
| troubleshoot-agent | 已发布知识、流程状态、引用及告警读取，事件来源需同名 |
| monitoring-demo | 告警接收与读取，来源需同名，不创建流程 |
| mes-demo | 知识查询和读取、图谱读取及自己创建的查询引用 |

在项目根目录运行以下 PowerShell 示例，调用本机知识服务。调用方只保存引用 ID 即可在 90 天内读取。权限、版本变化和撤回会影响历史引用的可读性。

~~~powershell
$keys = Get-Content knowhub_mvp/data/knowhub.keys.json -Raw | ConvertFrom-Json
$headers = @{Authorization = "Bearer $($keys.'troubleshoot-agent')"}
$root = 'http://127.0.0.1:8766/api/v1'
$body = '{"query":"NC-WT-02 A1_02","context":{"factory_id":"F-DEMO"},"query_types":["procedure"],"include_graph":true}'
$r = Invoke-RestMethod -Uri "$root/knowledge/query" -Method Post -Headers $headers -ContentType 'application/json' -Body $body
$r.answer
Invoke-RestMethod -Uri "$root/agent-memory/query-references/$($r.query_reference_id)" -Headers $headers
~~~

接口字段可参考 [目标契约](../KnowHub-API-v0.1.openapi.yaml) 和 [排查回放](../examples/nc-wt-02/requests.json)。本机鉴权使用随机令牌，尚未接入契约中的集团 JWT 网关。流程固定为 NC-WT-02@1.0.0。调用方以实际响应中的实例 ID、引用 ID 替换样例值。事件同时校验步骤、状态版本、幂等键和来源。Action 仅提供描述，可读取 GET /api/v1/ontology/actions。

## 数据与验证

SQLite 文件位于 knowhub_mvp/data/knowhub.sqlite3，保存导入原件、切片、版本、图谱、实例、引用与审计。可通过 KNOWHUB_DB 切换文件。停止服务后复制数据库作为备份。恢复时先保留当前库，再将备份复制到新的可写路径，用 KNOWHUB_DB 指向它并重启。应用凭据在同目录的独立 keys.json 文件中，新路径首次启动会生成新的凭据。

~~~powershell
python -m unittest discover -s knowhub_mvp -v
python knowhub_mvp/smoke.py
~~~

第二条命令另需 Chrome，并提前执行 `python -m pip install playwright`。两组测试均使用临时数据库。浏览器测试会更新根目录的预览截图。

## 本版边界

这是单机单空间试用版。检索采用中文关键词、对象与原文片段匹配，返回摘录和已知规则提示。未接入向量模型、生成式大模型、通用矛盾检测、集团身份系统或部门级授权。导入 YAML 可提取节点作为资料，暂不生成可运行的新流程定义。未接入真实 MES、QMS、EAM 或监控系统，不运行生产 Agent，不执行业务 Action。所有示例仅供演示。
