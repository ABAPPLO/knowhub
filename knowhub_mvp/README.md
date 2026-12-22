# KnowHub 多空间知识平台

## 打开与启动

双击项目根目录的 [启动 KnowHub.cmd](../启动%20KnowHub.cmd)。服务就绪后浏览器将打开 [KnowHub 控制台](http://127.0.0.1:8766/)。同一端口已有本产品运行时，脚本会复用已有服务。直接打开 HTML 文件无法使用数据库。

首次使用时，准备 Python 3.11 或以上版本并在项目根目录启动。系统创建空数据库，不会自动安装 NC-WT-02。首次启动会在终端显示一次性平台管理令牌。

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

## 首次使用和空间管理

1. 首次启动后，从启动终端安全复制一次性管理令牌，登录首页。
2. 打开「知识空间」，新建空间并添加字段。字段英文键稳定，用于 API 查询和数据筛选。
3. 在空间中导入文档、审核并发布。修改正文生成与新版本对应的新证据，历史引用会标记失效。
4. 管理员可为个人或外部应用创建独立凭据并授权。只读应用只能查询，编辑身份可以维护草稿和流程观察，发布身份可以审核、发布和撤回。
5. 偏焊样例不会随空库自动安装。管理员可以从空间管理页单独安装至「制造工艺」。

共享模式通过环境变量 KNOWHUB_SHARED=1 启用。建议设置 KNOWHUB_HTTPS=1 并由内部 TLS 代理终止 HTTPS。数据库和凭据默认保存在服务账户的 .knowhub 目录，也可使用 KNOWHUB_DATA_DIR 或 KNOWHUB_DB 变更。密钥不得放进浏览器地址、请求正文或提交到 Git。

## 建议试用顺序

1. 如需偏焊体验，管理员先安装偏焊样例，再进入「制造工艺」空间。查询“个别随机偏焊，极柱表面要检查什么？”，对照证据并按需展开图谱。检索字段由空间配置决定。
2. 点击「展开图谱」。选择关联对象查看证据和相邻节点，橙色表示候选或有争议的知识。图中最多展示当前对象的 8 条邻接，右侧列出全部直接关系。API 支持查询两层。
3. 在「流程进度」查看六条分支或新建隔离实例。演示实例 pi-demo-01 位于 A1_02。选择“命中候选项”并记录 0.50 mm 后，因原文两个区间都包含边界，流程会转入人工复核。任何测量都不会执行现场动作。
4. 在「导入与审核」导入资料。单文件上限 5 MB、20 万字、5000 段。支持 UTF-8 TXT、Markdown、HTML、YAML、文本 PDF（最多 250 页）及 DOCX 正文。扫描件不做 OCR。先核对证据与建议关系，再编辑、退回或发布。发布后检索新资料的独特关键词。
5. 在「知识版本」修订、撤回或使用历史版本恢复为草稿。草稿需要重新发布。独立安装的示例手册保持只读。查看「审计记录」或在「API 调试」运行查询。

## 调试检索与质量评测

1. 进入 [检索调试台](http://127.0.0.1:8766/#studio)，选择预置问题“A1_02 极柱表面”，点击「运行检索」。点击回答中的序号定位片段，展开「检索 Trace」查看各阶段输入、数量与耗时。分数是排序权重，可以超过 1，不能解释为概率。
2. 更改权重、重排开关或模式后，点击「与上次对比」。可以勾选多个知识空间，并按工厂、产线、设备、告警码筛选。未限定某个字段的资料通用。空间查询受到用户和应用授权约束，明确请求无权访问的空间会被拒绝。
3. 勾选片段的「正确依据」并保存。相同问题、空间与筛选条件再次标注会更新原题。在 [质量评测](http://127.0.0.1:8766/#quality) 运行测试集，逐题检查遗漏依据、引用和资料版本。冲突规则展示独立于普通 Top K，按适用规则分组返回全部依据。
4. 评测按证据 ID 去重。召回率为命中标注数除以全部标注数，检索准确率为命中标注数除以全部召回数，引用准确率为正确引用数除以全部引用数。前三项按测试集总数计算，无引用时显示横线。问题命中率为至少命中一项标注的题数占比。原文被修订后请复查标注。
5. 查询历史保留当前空间最近 150 条快照，控制台仅展示自身记录。已撤回或版本变化的依据不能回放，仍可载入条件重新查询。评测页面展示最近 12 份报告。

## 媒体、专题和本体

在 [媒体与 Wiki](http://127.0.0.1:8766/#library) 导入 JPG、PNG、WebP、WAV、MP3、M4A、OGG、MP4、WebM 或 MOV。文件最大 5 MB，图片最多 2000 万像素，音视频最长 10 分钟。浏览器预览取决于编码支持。图片检索比较 12 × 12 缩略图的颜色布局。图片检索文本来自说明或文件名，未启用 OCR 和视觉理解。

字幕每行一段，可填写 `00:12 检查极柱表面`，最多 500 段。审核时点击时间位置预览，逐段校对并保存草稿。发布后可从调试台跳转到媒体位置。自动转写可能误识别工艺术语，请先核对原件。

本机中文转写可选。另行安装依赖，将 `KNOWHUB_WHISPER` 指向已准备好的本地 faster-whisper 模型目录，或使用缓存中的 `small` 模型。按 CPU int8 运行，服务不会下载模型。修改环境变量后重启服务。

~~~powershell
python -m pip install -r knowhub_mvp/requirements-media.txt
$env:KNOWHUB_WHISPER = 'D:\models\faster-whisper-small'
python -X utf8 knowhub_mvp/app.py
~~~

专题 Wiki 从 1 至 8 份已发布原始资料中摘录匹配段落，保留版本和证据 ID。来源范围不能互相冲突，发布时必须保留来源限制。任一引用来源撤回或重新发布时，关联专题会自动撤回。跨空间检索同一证据优先展示原始资料。

原文中的“设备：CAM-X22”“工序：极柱检测”等结构和部分编码可生成候选对象。审核人勾选并发布后会生成 Entity 对象及 MENTIONS 关系。候选源自规则，编辑正文不会改写文档原件。媒体说明校对会生成新证据并保留原件，保存后可重新查看候选。

## 资源和模型连接

[资源与用量](http://127.0.0.1:8766/#usage) 支持设置 Top K 上限、单批评测题数、每日额度和月预算。以 UTC 日、月统计。每次 `knowledge/search` 和每道评测题计一次，模型对比确认后计两次，包含端点请求失败的情况。普通 `knowledge/query` 和流程不占用调试额度。月预算为 0 表示不限，超限返回 HTTP 429。页面金额按内部单价估算，供应商实际费用另计。

可在服务进程环境中配置以下变量。两组均配置后，选择「在线模型对比」并确认，才会向两个端点发送本次问题和最多 8 段证据，每段最多 600 字。冲突或无证据时禁用。使用允许外发的数据，密钥只在服务端配置，勿写入仓库。

| 变量 | 用途 |
| --- | --- |
| `KNOWHUB_A_URL`、`KNOWHUB_B_URL` | 完整的兼容 Chat Completions 的 POST 地址，HTTPS 或 localhost / 127.0.0.1 的 HTTP |
| `KNOWHUB_A_MODEL`、`KNOWHUB_B_MODEL` | 请求体中的模型名称 |
| `KNOWHUB_A_KEY`、`KNOWHUB_B_KEY` | 可选 Bearer 凭据 |

模型输出仅供对比，需人工核对。不会自动回写知识、触发 Action 或推进排查。

## 排查交互

- 在图上点击任意节点查看原文和后续分支。只能预选当前步骤允许的去向。蓝色虚线展示预选路径，点击「提交观察结果」后才会记录事件。
- 拖动画布或在触屏上滑动。点击缩放百分比适应宽度，点击「定位」返回当前步骤。展开后按 Esc 收起。
- 在当前标签页切换实例、打开图谱或刷新时，暂存同一状态版本下的未提交观察。关闭标签页或实例版本改变后，旧草稿不再恢复。若提交时提示进度已变更，请先核对当前记录。
- 「暂不确定」保留当前节点。A 组命中后记录间隙，B 组命中后等待补充观察。到达人工复核状态后停止提交。排查记录中的步骤名可打开对应手册。

## 接口与权限

默认服务仅监听 127.0.0.1。本机控制台使用服务端管理身份，任何能在这台电脑打开页面的人均能管理本机数据。共享模式要求通过管理员签发的个人凭据登录，应用凭据通过 Bearer 令牌调用 API。不要分享数据库或密钥文件，也不要将未受保护的端口暴露到网络。

| 身份 | 能力 |
|---|---|
| console | 本机控制台，管理发布与测试 |
| troubleshoot-agent | 已发布知识、流程状态、引用及告警读取，事件来源需同名 |
| monitoring-demo | 告警接收与读取，来源需同名，不创建流程 |
| mes-demo | 知识查询和读取、图谱读取及自己创建的查询引用 |

在项目根目录运行以下 PowerShell 示例，调用本机知识服务。凭据文件与数据库位于用户目录下的 `.knowhub`，默认不是仓库内的 `knowhub_mvp/data`。调用方只保存引用 ID 即可在 90 天内读取。权限、版本变化和撤回会影响历史引用的可读性。

~~~powershell
$keys = Get-Content "$HOME/.knowhub/knowhub.keys.json" -Raw | ConvertFrom-Json
$headers = @{Authorization = "Bearer $($keys.'troubleshoot-agent')"}
$root = 'http://127.0.0.1:8766/api/v1'
$body = '{"query":"NC-WT-02 A1_02","context":{"factory_id":"F-DEMO"},"query_types":["procedure"],"include_graph":true}'
$r = Invoke-RestMethod -Uri "$root/knowledge/query" -Method Post -Headers $headers -ContentType 'application/json' -Body $body
$r.answer
Invoke-RestMethod -Uri "$root/agent-memory/query-references/$($r.query_reference_id)" -Headers $headers
~~~

### 供外部应用使用的检索接口

在上例设置好 `$headers` 和 `$root` 后，可调用 `POST /api/v1/knowledge/search`。传入应用自身的身份。该接口返回 `hits`、`sentences`、`relations`、`stages`、`trace_id`、`query_reference_id` 和 `production_eligible=false`。回答的 `citations` 从 1 开始编号，对应 `hits` 顺序。通过 `GET /api/v1/knowledge/evidence/{evidence_id}` 获取已发布证据。

~~~powershell
$data = @{
  query = 'A1_02 极柱表面'
  mode = 'answer'
  spaces = @('制造工艺')
  context = @{factory_id='F-DEMO'}
  keyword = 55
  top_k = 5
  rerank = $true
} | ConvertTo-Json -Depth 4
$r = Invoke-RestMethod -Uri "$root/knowledge/search" -Method Post -Headers $headers -ContentType 'application/json; charset=utf-8' -Body ([Text.Encoding]::UTF8.GetBytes($data))
$r.sentences
$r.hits | Select-Object rank,initial_rank,score,locator,evidence_id
~~~

`mode` 可取 `answer`（摘录回答）、`search`（片段）、`flow`（流程节点）、`graph`（图谱一跳）和 `plan`（最多两跳关系扩展）。`keyword` 为 0 至 100 的整数，剩余权重用于 TF-IDF 余弦分数。`rerank` 控制正文覆盖度和对象编码加权。`spaces` 为空时查询全部空间。`context` 支持 `factory_id`、`line_id`、`equipment_id` 和 `alarm_code`。遇到已知冲突时需至少两个结果位。调试台的「REST 示例」按当前条件生成命令。`/api/v1/admin/studio/*` 及 `/api/v1/admin/assets/*` 只对控制台开放。

接口字段可参考 [目标契约](../KnowHub-API-v0.1.openapi.yaml)、[领域包格式](../docs/domain-package-v1.md) 和 [排查回放](../examples/nc-wt-02/requests.json)。本机鉴权使用随机令牌，尚未接入集团 JWT 网关。流程由当前空间导入的领域包提供，可通过 `GET /api/v1/process-definitions` 发现，并以 `process_id` 和 `process_version` 创建实例。领域包管理员 API 支持预检、差异预览和版本化导入。调用方以实际响应中的实例 ID、引用 ID 替换样例值。事件同时校验步骤、状态版本、幂等键和来源。Action 仅提供描述，可读取 `GET /api/v1/ontology/actions`。

## 数据与验证

SQLite 文件默认位于 `$HOME/.knowhub/knowhub.sqlite3`，保存导入原件、切片、版本、图谱、实例、引用与审计。可通过 `KNOWHUB_DATA_DIR` 或 `KNOWHUB_DB` 更改路径。代码不会自动打开或覆盖仓库内的旧 `knowhub_mvp/data` 数据库。旧版单空间数据如需保留，应先停服、备份数据库及密钥，再复制到新的目标路径并单独验证迁移结果。应用凭据以哈希保存在数据库中，平台管理令牌保存在同目录的 `.keys.json` 文件中。

~~~powershell
python -m unittest discover -s knowhub_mvp -v
python knowhub_mvp/smoke.py
python knowhub_mvp/smoke_studio.py
python knowhub_mvp/smoke_spaces.py
~~~

三组浏览器测试另需 Chrome，并提前执行 `python -m pip install playwright`。所有测试均使用临时数据库，双模型测试使用本地模拟端点，截图写入临时目录。

## 本版边界

这是单机试用版。调试检索使用关键词与本地稀疏 TF-IDF，按查询计算。多轮检索沿图谱展开，未启用大模型自主规划、神经向量模型、通用矛盾检测、集团身份系统或部门级授权。可运行流程通过声明式领域包导入，不从普通 YAML 文档自动推断流程。当前不支持领域包依赖的跨包解析与版本锁定、并行编排、可视化定义编辑、撤销历史和跨空间复用。未接入真实 MES、QMS、EAM 或监控系统，不运行生产 Agent，不执行业务 Action。所有示例仅供演示。
