'use strict'
const studioNames={studio:'检索调试台',quality:'质量评测',usage:'资源与用量',library:'媒体与 Wiki'}
const studioIcons={
 studio:'M4 3h16v18H4zM8 8l3 3-3 3m5 1h4',
 quality:'M3 3v18h18M7 16v-4m5 4V7m5 9V4',
 usage:'M4 18a10 10 0 1 1 16 0H4zm8-5 5-6',
 library:'M3 5h18v14H3zM3 16l6-6 5 5 3-3 4 4M16 8h1'
}
const studioPages={studio:studioPage,quality:qualityPage,usage:usagePage,library:libraryPage}
const modeNames={answer:'检索并回答',search:'只看召回',graph:'图谱检索',flow:'流程节点',plan:'多轮检索'}
const getLab=path=>api('/admin/studio/'+path)
const postLab=(path,d)=>api('/admin/studio/'+path,d)
const fmt=n=>n==null?'—':(n*100).toFixed(1)+'%'
const valueScore=n=>n==null?'—':n.toFixed(3)
const groupChecks=(xs,name,selected)=>map(xs,x=>`<label class="pick"><input name="${name}" type="checkbox" value="${esc(x)}" ${selected.includes(x)?'checked':''}>${esc(x)}</label>`)
const checked=name=>Array.from(document.querySelectorAll('input[name="'+name+'"]:checked'),e=>e.value)
let labInfo,activeTrace,baseline,labInput,assetURL
const defaults=()=>({query:question,mode:'answer',top_k:Math.min(labInfo.settings.max_k,5),keyword:55,rerank:true,spaces:[],context:scope})

function settingsForm(c,minK=1){
 const cap=labInfo.settings.max_k
 return `<div class="weights"><div class="between"><b>关键词 ${c.keyword}%</b><b>向量 ${100-c.keyword}%</b></div>
 <input aria-label="关键词权重" id="mix" type="range" min="0" max="100" value="${c.keyword}">
 <small>向量使用本地 TF-IDF 余弦相似度</small></div>
 <div class="between params"><label>Top K <input id="topK" type="number" min="${minK}" max="${cap}" required value="${Math.min(c.top_k,cap)}"></label>
 <label class="pick"><input type="checkbox" id="rerank" ${c.rerank?'checked':''}>结果重排</label></div>`
}
function bindWeights(){
 $('#mix').oninput=e=>{
   const k=+e.target.value
   $('.weights .between').innerHTML=`<b>关键词 ${k}%</b><b>向量 ${100-k}%</b>`
 }
}
function parameters(){
 return {keyword:+$('#mix').value,top_k:+$('#topK').value,rerank:$('#rerank').checked}
}
function readLab(){
 return {query:$('#labQuery').value.trim(),mode:$('#labMode').value,...parameters(),context:readFilters(),spaces:checked('spaces')}
}
function historyList(){
 return map(labInfo.history,r=>`<div class="item"><div class="row">${tag(r.standard?'知识检索':modeNames[r.config.mode])}<small>${time(r.created_at)}</small></div>
 <p>${esc(r.query)}</p><div class="row">${btn('查看记录','snapshot',r.trace_id)}${btn('载入条件','reloadQuery',r.trace_id)}</div></div>`)||'<p class="empty">暂无查询记录</p>'
}
async function studioPage(){
 const ticket=epoch
 const info=await getLab('overview')
 if(ticket!==epoch)return
 labInfo=info
 baseline=null
 const c=labInput||defaults()
 main.innerHTML=head('studio','对比召回片段、引用和检索路径，验证外部应用能查到的知识。',btn(icon('history')+' 查询历史','traces','','secondary')+btn('质量评测 '+icon('arrow',15),'quality','','soft'))+
 `<form id="labForm">
 <div class="panel labSearch">
 <select aria-label="查询模式" id="labMode">${map(Object.keys(modeNames),m=>`<option value="${m}" ${m===c.mode?'selected':''}>${modeNames[m]}</option>`)}</select>
 <input aria-label="测试问题" id="labQuery" required maxlength="1000" placeholder="输入需要验证的问题" value="${esc(c.query)}">
 <button type="submit" class="primary">${icon('search',18)}运行检索</button></div>
 <div class="labGrid"><div class="gap labSide">${card(`<div class="between"><h2>${icon('filter')}检索设置</h2>${btn('重置','resetLab')}</div>
 <h3>知识空间</h3><div class="stack">${groupChecks([...new Set([...info.spaces,...c.spaces])],'spaces',c.spaces)}</div>
 <small>不勾选时仅查询当前空间</small>
 <details ${Object.keys(c.context).length?'open':''}><summary>元数据筛选</summary>${filters(c.context)}</details>
 <hr>${settingsForm(c)}
 <div class="labActions">${btn('与上次对比','compareLab','','secondary')}${btn('REST 示例','restSample','','secondary')}</div>`)}
 ${card(`<div class="between"><h2>测试问题</h2>${tag(info.cases.length,'gray')}</div><div class="scroll">${map(info.cases,i=>btn(esc(i.query),'useCase',i.id,'item block'))||'<p class="sub space">在召回片段中标记正确依据。</p>'}</div>`)}</div>
 <div id="labResults" aria-live="polite"></div></div></form>`
 bindWeights()
 $('#labForm').onsubmit=e=>{e.preventDefault();execute().catch(e=>say(e.message))}
 if(activeTrace){
   const current=activeTrace
   try{
     const restored=await getLab('trace/'+activeTrace.trace_id)
     if(ticket===epoch&&activeTrace?.trace_id===restored.trace_id)renderResult(restored)
   }catch(err){if(ticket===epoch&&current===activeTrace){activeTrace=null;baseline=null;$('#labResults').innerHTML=card(esc(err.message))}}
 }else{
   $('#labResults').innerHTML=card(`<div class="empty labStart">${icon('studio',38)}<h2>验证一次知识检索</h2>
    <p>选择测试问题，或输入问题后运行检索。</p><p>切换到多轮检索可追踪两轮对象关系扩展。</p></div>`)
 }
}

async function execute(compare=false){
 const form=$('#labForm'),b=form.querySelector('[type=submit]')
 if(!form.reportValidity()||b.disabled)return
 const input=readLab()
 if(!input.query)return say('请输入测试问题')
 if(compare&&(!activeTrace||activeTrace.query!==input.query))return say('请先对同一问题运行一次检索')
 b.disabled=true;b.textContent='检索中…'
 try{
   const prev=compare?await getLab('trace/'+activeTrace.trace_id):null
   const result=await api('/knowledge/search',input)
   if(!form.isConnected)return
   baseline=prev;labInput=input
   renderResult(result)
   if(innerWidth<840)$('#labResults').scrollIntoView({block:'start'})
 }finally{b.disabled=false;b.innerHTML=icon('search',18)+'运行检索'}
}

function evidenceItem(h,i){
 const delta=h.initial_rank-h.rank
 const ids=h.objects||[]
 return `<div class="fragment" id="frag-${i+1}"><div class="between">
 <div class="line"><span class="num">${i+1}</span><b>${esc(h.title)}</b></div>
 <div class="row">${h.cited?tag('已引用','green'):''}${h.score==null?'':tag('综合 '+valueScore(h.score))}</div></div>
 <div class="meta">${esc(h.space)}　v${esc(h.version)}　${esc(h.locator)}</div>
 <p>${esc(h.excerpt)}</p>
 ${h.keyword==null?'':`<div class="row scores"><small>关键词 ${valueScore(h.keyword)}</small><small>向量 ${valueScore(h.vector)}</small>
 <small>${h.hop?'关系扩展 '+h.hop+' 跳':delta?'排名 '+h.initial_rank+' → '+h.rank:'排名不变'}</small></div>`}
 <div class="between"><div class="row">${btn('原文 ↗','ev',h.evidence_id)}
 ${h.media?btn('预览','playHit',i):''}${map(ids.slice(0,3),oid=>btn(icon('graph',14)+esc(oid),'node',oid))}</div>
 <label class="pick"><input type="checkbox" name="gold" value="${esc(h.evidence_id)}">正确依据</label></div></div>`
}
function labelConfig(c){
 return `${modeNames[c.mode]} · K ${c.top_k} · 关键词 ${c.keyword}% · ${c.rerank?'重排':'原序'} · ${esc(c.spaces.join(' / ')||currentSpace.name)}`
}
function comparison(a,b){
 const summary=(r,name)=>`<section><h3>${name}</h3><small>${labelConfig(r.config)}</small>
 ${map(r.hits,h=>`<div class="item">${h.rank}. ${esc(h.locator)}<small>${esc(h.title)} · ${valueScore(h.score)}${h.cited?' · 引用':''}</small></div>`)}</section>`
 return card(`<h2>两次检索对比</h2><div class="cols equal">${summary(a,'上一次')+summary(b,'本次')}</div>`)
}

function renderResult(r){
 activeTrace=r
 lastRef=r.query_reference_id
 const statuses={...state,retrieved:'已召回'}
 const citations=s=>s.citations.map(n=>btn(n,'locateHit',n,'refnum')).join('')
 const body=r.sentences.map(s=>`<p class="answer">${esc(s.text)}${citations(s)}</p>`).join('')
 const trace=map(r.stages,s=>`<div class="traceStep"><div class="between"><b>${esc(s.name)} · ${s.count}</b><small>${s.ms} ms</small></div><small>${esc(s.detail)}</small></div>`)
 const links=map(r.relations,l=>`<div class="item">${btn(esc(l.source_id),'node',l.source_id)} → ${esc(relNames[l.relation_type]||l.relation_type)} → ${btn(esc(l.target_id),'node',l.target_id)} ${badge(l.review_status)}</div>`)
 const result=card(`<div class="between"><h2>${icon('book')}${r.standard?'知识检索快照':r.sentences.length?'知识回答':'检索结果'}</h2>
 ${tag(statuses[r.status]||r.status,['retrieved','answered'].includes(r.status)?'green':'amber')}</div>
 <div class="meta">${esc(r.query)} · ${r.standard?'原始查询':labelConfig(r.config)} ${r.elapsed_ms==null?'':' · '+r.elapsed_ms+' ms'}</div>
 ${r.status==='candidates'?'<div class="callout warn space">仅为候选原因，需结合现场证据核实。</div>':''}
 ${body||(!r.hits.length?'<p class="empty">没有匹配依据，请调整问题或筛选范围。</p>':'')}
 <div class="row space">${btn('已保存引用 ↗','ref',r.query_reference_id)}${btn('复制引用 ID','copyId',r.query_reference_id)}
 ${r.hits.length&&r.status!=='conflict'?btn('在线模型对比','compareModels'):''}</div>
 ${trace?`<details><summary>检索 Trace · ${r.stages.length} 个阶段</summary>${trace}<small>${esc(r.trace_id)}</small></details>`:''}
 ${links?`<details><summary>对象关系 · ${r.relations.length} 条</summary>${links}</details>`:''}`)
 const fragments=r.hits.length?card(`<div class="between"><h2>召回片段 ${tag(r.hits.length,'gray')}</h2>
 ${btn('保存为测试问题','saveCase','','soft sm')}</div>${map(r.hits,evidenceItem)}`):''
 $('#labResults').innerHTML=`<div class="gap">${baseline?comparison(baseline,r):''}${result}${fragments}</div>`
}

function captionEditor(p,locators){
 const lines=p.body.split('\n')
 return `<h3 class="space">校对媒体说明</h3><small>逐段核对后保存。修改后的文字将用于检索，原件和时间位置保留。保存草稿后可重新核对提取的对象。</small>
 <div class="scroll">${map(locators,(loc,i)=>`<div class="space">${btn(icon('library',14)+esc(loc),'previewCaption',parseFloat(loc)||0)}
 <input class="captionText" aria-label="第 ${i+1} 段说明" maxlength="20000" value="${esc(lines[i])}"></div>`)}</div>`
}
function entityForm(items,p){
 if(!items.length)return ''
 return `<div class="callout space"><b>自动提取的本体对象 · 勾选后随资料发布</b>${map(items,(o,i)=>`<label class="pick"><input type="checkbox" name="entity" value="${i}" ${p.entities?.some(x=>x.kind===o.kind&&x.name===o.name)?'checked':''}>${esc(o.kind)} · ${esc(o.name)} ${btn('原文','draftEv',o.evidence_id)}</label>`)}</div>`
}

function metric(title,value,note=''){
 return `<div class="metric"><small>${title}</small><strong>${esc(value)}</strong><small>${esc(note)}</small></div>`
}
function reportPanel(r){
 if(!r)return card('<h2>评测结果</h2><p class="empty">运行一轮评测后，查看命中和漏召回的依据。</p>')
 const all=labInfo.reports
 const previous=all[all.findIndex(x=>x.id===r.id)+1]
 const same=previous&&JSON.stringify(previous.rows.map(x=>[x.id,x.expected]))===JSON.stringify(r.rows.map(x=>[x.id,x.expected]))
 const change=k=>same&&previous[k]!=null&&r[k]!=null?'上次 '+fmt(previous[k]):''
 return card(`<div class="between"><h2>评测报告</h2>${tag(r.rows.length+' 题')}</div>
 <p class="sub space">${time(r.created_at)} · ${labelConfig(r.config)}</p>
 <div class="metrics">${map([['recall','召回率'],['precision','检索准确率'],['citation_accuracy','引用准确率'],['hit_rate','问题命中率']],([k,title])=>metric(title,fmt(r[k]),change(k)))}</div>
 <small>按标注片段计算。未产生引用时不计算引用准确率。问题命中率按至少命中一项正确依据计算。</small>
 ${map(r.rows,i=>`<details><summary>${tag(i.matched.length+' / '+i.expected.length,i.matched.length===i.expected.length?'green':'amber')}　${esc(i.query)}</summary>
 <p>遗漏依据　${esc(i.expected.filter(id=>!i.matched.includes(id)).join('、')||'无')}</p><p>引用正确　${i.correct} / ${i.citations.length}</p>
 <small>已召回　${esc(i.returned.join('、')||'无')}</small></details>`)}
 <details><summary>参评资料版本</summary><pre>${esc(JSON.stringify(r.versions,null,2))}</pre></details>`)
}
async function qualityPage(config){
 const ticket=epoch,info=await getLab('overview')
 if(ticket!==epoch)return
 labInfo=info
 main.innerHTML=head('quality','用人工标记的正确依据检验检索和引用。每道题沿用标注时的知识空间和筛选范围。',btn('添加测试问题','studio','','primary'))+
 `<div class="labGrid"><div class="gap">${card(`<h2>批量评测</h2><form id="evaluation">${settingsForm(config||defaults(),1)}<button class="primary wide" type="submit">运行 ${info.cases.length} 个问题</button></form>`)}
 ${card(`<h2>历史报告</h2>${map(info.reports,r=>btn(time(r.created_at)+`<small>召回 ${fmt(r.recall)} · 引用 ${fmt(r.citation_accuracy)}</small>`,'report',r.id,'item block'))||'<p class="sub space">暂无已完成的评测</p>'}`)}</div>
 <div class="gap"><div id="report">${reportPanel(info.reports[0])}</div>
 ${card(`<h2>测试集 ${tag(info.cases.length)}</h2>${map(info.cases,i=>`<div class="item between"><div>${btn(esc(i.query),'useCase',i.id)}<small>${esc(i.expected.join('、'))}</small></div>${btn('移除','removeCase',i.id,'danger sm')}</div>`)}`)}</div></div>`
 bindWeights()
 $('#evaluation').onsubmit=async e=>{
   e.preventDefault()
   const b=e.target.querySelector('button')
   b.disabled=true;b.textContent='正在评测…'
   try{const r=await postLab('evaluate',parameters());if(ticket===epoch)await qualityPage(r.config)}
   catch(err){say(err.message);b.disabled=false;b.textContent='重新评测'}
 }
}

async function usagePage(){
 const ticket=epoch,info=await getLab('overview')
 if(ticket!==epoch)return
 labInfo=info
 const cfg=info.settings,day=new Date().toISOString().slice(0,10)
 const used=info.usage.find(x=>x.date===day)?.count||0
 const cost=info.usage.reduce((n,x)=>n+x.amount,0)
 main.innerHTML=head('usage','本机调试额度与内部成本估算。按 UTC 自然日和自然月统计，不产生实际扣费。')+
 `<div class="metrics">${metric('当日请求',used+' / '+cfg.daily)}${metric('本月估算','¥ '+cost.toFixed(4))}${metric('已发布知识页',info.pages)}${metric('知识片段',info.chunks)}</div>
 <div class="cols equal space">${card(`<h2>资源规格</h2><form id="limits">
 ${map([['max_k','Top K 上限',2,50],['batch','单批评测题数上限',1,100],['daily','每日调试次数',1,100000],['price','每次估算单价（元）',0,10000],['monthly_budget','月度预算（元，0 为不限）',0,10000000]],([key,label,min,max])=>`<label>${label}<input name="${key}" required type="number" min="${min}" max="${max}" step="${min?1:.000001}" value="${cfg[key]}"></label>`)}
 <button class="primary space">保存规格</button></form>`)}
 <div class="gap">${card(`<h2>模型连接</h2>${map(['A','B'],slot=>{const m=info.models.find(i=>i.slot===slot);return `<div class="item">模型 ${slot}　${m?esc(m.name)+' · '+esc(m.host):tag('未配置','gray')}</div>`})}
 <p class="sub space">在服务端设置 KNOWHUB_A_URL、KNOWHUB_A_MODEL 和可选的 KNOWHUB_A_KEY。B 组同理。重启后可从调试结果发起对比。</p>`)}
 ${card(`<h2>用量明细</h2><p class="sub space">每次调试检索、每道评测题各计一次，模型对比计两次。日常知识检索和流程排查不占用调试额度。</p>
 ${map(info.usage.reverse(),u=>`<div class="item between">${esc(u.date)}<b>${u.count} 次</b>¥ ${u.amount.toFixed(4)}</div>`)}`)}</div></div>`
 $('#limits').onsubmit=async e=>{
   e.preventDefault()
   try{await postLab('settings',Object.fromEntries([...new FormData(e.target)].map(([k,v])=>[k,+v])))
       say('规格已生效');if(page==='usage')await usagePage()}catch(err){say(err.message)}
 }
}

async function fileData(f){
 if(!f||f.size>5242880)throw Error('请选择 5 MB 以内的文件')
 return new Promise((resolve,reject)=>{
   const reader=new FileReader()
   reader.onload=()=>resolve(reader.result.split(',')[1])
   reader.onerror=()=>reject(Error('文件读取失败'))
   reader.readAsDataURL(f)
 })
}
async function libraryPage(){
 const ticket=epoch,info=await api('/knowledge/pages')
 if(ticket!==epoch)return
 const items=info.items
 main.innerHTML=head('library','把现场资料和已发布知识整理成可检索的草稿，经人工核对后发布。',btn('审核队列','review','','secondary'))+
 `<div class="cols equal"><div class="gap">${card(`<h2>${icon('library')}导入图片或音视频</h2>
 <form id="mediaForm"><label>原始文件 · 最大 5 MB，音视频最多 10 分钟<input required type="file" id="asset" accept=".png,.webp,.jpg,.jpeg,.wav,.mp3,.m4a,.ogg,.mov,.webm,.mp4"></label>
 <label>知识空间<input id="mediaSpace" readonly value="${esc(currentSpace.name)}" maxlength="48" required></label>
 <label>图片说明或字幕<textarea id="caption" maxlength="20000" placeholder="可填写设备、工序或异常现象。字幕每行以 00:12 这样的时间开头。"></textarea></label>
 <label class="pick"><input id="asr" type="checkbox">本机转写中文音轨（需要离线语音模型）</label>
 <div class="actions"><button class="primary">生成草稿</button>${btn('以图搜图','similar','','secondary')}</div></form><div id="similarList"></div>`)}</div>
 <div class="gap">${card(`<h2>${icon('book')}生成专题 Wiki</h2>
 <form id="wikiForm"><label>专题名称<input required maxlength="120" id="topic" placeholder="例如，极柱表面"></label>
 <p class="sub space">从 1 至 8 份已发布资料中抽取相关原文，保留版本和引文位置。</p>
 <div class="scroll">${map(items.filter(p=>p.page_type!=='wiki'),p=>`<label class="pick"><input type="checkbox" name="parent" value="${esc(p.page_id)}">${esc(p.title)} · v${esc(p.version)}</label>`)}</div>
 <button class="primary space">生成 Wiki 草稿</button></form>`)}
 ${card(`<h2>已发布的媒体与专题</h2>${map(items.filter(p=>p.media||p.page_type==='wiki'),p=>`<div class="item between">${btn(esc(p.title),'doc',p.page_id)}${p.media?btn('预览','previewAsset',p.source_hash):tag('Wiki')}</div>`)||'<p class="sub space">发布后可从这里预览原件。</p>'}`)}</div></div>`
 const make=async(e,create)=>{
   e.preventDefault()
   const b=e.target.querySelector('button'),label=b.textContent
   b.disabled=true;b.textContent='正在整理资料…'
   try{
     const r=await create()
     if(ticket!==epoch)return
     if(r.duplicate)return say('相同资料已存在，请查看审核队列或知识版本')
     await openDraft(r.page_id)
   }catch(err){say(err.message)}finally{b.disabled=false;b.textContent=label}
 }
 $('#mediaForm').onsubmit=e=>make(e,async()=>{
   const f=$('#asset').files[0]
   const data={source_name:f.name,space:$('#mediaSpace').value,caption:$('#caption').value,transcribe:$('#asr').checked}
   data.base64=await fileData(f)
   return api('/admin/import',data)
 })
 $('#wikiForm').onsubmit=e=>make(e,()=>api('/admin/assets/wiki',{topic:$('#topic').value,pages:checked('parent')}))
}

async function openDraft(pid){
 await go('review')
 if(page==='review'&&draft?.page_id!==pid)await reviewPage(pid)
}
async function previewAsset(id,seconds=0,sid){
 const ticket=epoch,s=await api((sid?'/knowledge/assets/':'/admin/source/')+id,null,'GET',sid)
 if(ticket!==epoch)return
 const kind={image:'img',video:'video',audio:'audio'}[s.media]
 if(!kind)return say('没有可预览媒体')
 if(assetURL)URL.revokeObjectURL(assetURL)
 const bytes=Uint8Array.from(atob(s.raw),c=>c.charCodeAt(0))
 assetURL=URL.createObjectURL(new Blob([bytes]))
 show(s.source_name,`<${kind} class="assetView" controls src="${assetURL}" ${kind==='img'?'alt="现场资料"':''}>${kind==='img'?'':'</'+kind+'>'}`)
 if(seconds&&kind!=='img')$('.assetView').currentTime=seconds
 modal.addEventListener('close',()=>{URL.revokeObjectURL(assetURL);modal.innerHTML=''},{once:true})
}
async function loadInput(config){
 if(modal.open)modal.close()
 labInput=config;activeTrace=null;baseline=null
 await go('studio')
}
const studioActions={
 debugQuery:()=>loadInput({query:question,context:scope,mode:'answer',spaces:[],top_k:5,keyword:55,rerank:true}),
 resetLab:()=>loadInput(defaults()),
 useCase:id=>{
   const c=labInfo.cases.find(x=>x.id===id)
   return loadInput({...defaults(),query:c.query,context:c.context,spaces:c.spaces})
 },
 compareLab:()=>execute(true),
 locateHit:n=>{const hit=$('#frag-'+n);if(hit){hit.scrollIntoView({block:'center'});hit.animate([{background:'#d7e7ff'},{background:'white'}],1200)}},
 saveCase:async()=>{
   const expected=checked('gold')
   if(!expected.length)return say('请先勾选至少一条正确依据')
   await postLab('case',{trace_id:activeTrace.trace_id,expected})
   say('测试问题已保存')
   if(page==='studio'){labInput=readLab();await studioPage()}
 },
 removeCase:async id=>{
   if(!confirm('确定从测试集中移除这道题？已生成报告仍然保留。'))return
   await postLab('remove',{id});if(page==='quality')await qualityPage()
 },
 report:id=>{$('#report').innerHTML=reportPanel(labInfo.reports.find(x=>x.id===id))},
 traces:async()=>{
   const ticket=epoch,info=await getLab('overview')
   if(ticket!==epoch)return
   labInfo=info
   show('查询历史',`<p class="sub">保留最近 150 次查询。载入条件后可重新检索当前版本。</p>${historyList()}`)
 },
 snapshot:async id=>{
   modal.close()
   const ticket=epoch,r=await getLab('trace/'+id)
   if(ticket!==epoch)return
   await loadInput({...r.config,query:r.query})
   if(page==='studio')renderResult(r)
 },
 reloadQuery:id=>{
   const r=labInfo.history.find(x=>x.trace_id===id)
   return loadInput({...r.config,query:r.query})
 },
 restSample:()=>{
   const body=JSON.stringify(readLab()).replaceAll("'","'\\''")
   const command=`curl -X POST '${location.origin}/api/v1/knowledge/search' \\
 -H "X-KnowHub-Space: ${currentSpace.id}" \\
 -H "Authorization: Bearer $KNOWHUB_TOKEN" \\
 -H 'Content-Type: application/json' \\
 --data '${body}'`
   show('REST 调用示例',`<small>在 Bash 中设置 KNOWHUB_TOKEN 后执行。使用外部应用的独立凭据。</small><pre id="command">${esc(command)}</pre>${btn('复制命令','copyCmd','','primary')}`)
 },
 copyCmd:async()=>{await navigator.clipboard.writeText($('#command').textContent);modal.close();say('命令已复制')},
 previewAsset:id=>previewAsset(id),
 previewCaption:seconds=>previewAsset(draft.source_hash,+seconds),
 playHit:async i=>{
   const h=activeTrace.hits[i],p=await api('/knowledge/pages/'+h.page_id,null,'GET',h.space_id)
   return previewAsset(p.source_hash,parseFloat(h.locator)||0,h.space_id)
 },
 similar:async()=>{
   const ticket=epoch,data=await fileData($('#asset').files[0])
   const {items}=await api('/admin/assets/similar',{base64:data})
   if(ticket!==epoch)return
   $('#similarList').innerHTML=`<p class="sub space">按缩略图颜色与布局相似度排序</p>${map(items,i=>`<div class="item between">${btn(esc(i.title),'doc',i.page_id)}${tag(fmt(i.similarity))}</div>`)||'暂无已发布图片'}`
 },
 compareModels:async()=>{
   const names=labInfo.models.map(m=>m.name+' @ '+m.host).join('、')
   if(labInfo.models.length<2)return show('在线模型对比','<p>尚未配置两组端点。配置方法见「资源与用量」。</p>')
   if(!confirm('将把本次问题和前 '+Math.min(8,activeTrace.hits.length)+' 条片段发送到 '+names+'。可能产生供应商费用，确认资料允许发送并继续？'))return
   const ticket=epoch,trace_id=activeTrace.trace_id
   const {items}=await postLab('models',{trace_id,confirm:true})
   if(ticket!==epoch||activeTrace?.trace_id!==trace_id)return
   show('同一证据下的模型回答',`<p class="sub">模型输出仅用于测试，引用需人工核对。</p><div class="cols equal space">${map(items,m=>`<div><b>${esc(m.model)}</b><p class="doc">${esc(m.answer||m.error)}</p><small>${m.ms!=null?m.ms+' ms':''}</small></div>`)}</div>`)
 }
}
