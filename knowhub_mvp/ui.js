'use strict'
const $=s=>document.querySelector(s), esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]))
const map=(list,fn)=>list.map(fn).join(''), time=t=>new Date(t).toLocaleString('zh-CN',{hour12:false})
const names={spaces:'知识空间',...studioNames,search:'知识检索',graph:'知识图谱',ontology:'本体建设',openui:'OpenUI 应用',app:'内嵌应用',flow:'流程进度',review:'导入与审核',manage:'知识版本',history:'审计记录',api:'API 调试'}
const paths={spaces:'M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z',...studioIcons,search:'M20 20l-5-5 M17 10.5a6.5 6.5 0 1 1-13 0 6.5 6.5 0 0 1 13 0',graph:'M9 5h6v5H9zM2 16h6v5H2zM16 16h6v5h-6zM12 10v3H5v3m7-3h7v3',ontology:'M4 8h6v6H4zM14 4h6v6h-6zM14 14h6v6h-6zM10 11l4-4M10 11l4 3',openui:'M3 4h18v12H3zM9 20h6M12 16v4M7 9h4M7 12h7',app:'M4 4h7v7H4zM13 4h7v7h-7zM4 13h7v7H4zM13 13h7v7h-7z',flow:'M3 3h7v6H3zM14 15h7v6h-7zM6 9v7q0 2 2 2h6M14 6h6m-3-3 3 3-3 3',review:'M5 3h10l4 4v14H5zM14 3v5h5M8 14l3 3 5-6',manage:'M2 7l10-5 10 5-10 5zM2 12l10 5 10-5M2 17l10 5 10-5',history:'M3 10a9 9 0 1 1 2 8M3 4v6h6M12 7v6l4 2',api:'M7 6l-6 6 6 6m10-12 6 6-6 6M14 3l-4 18',filter:'M2 7h5m4 0h11M2 17h12m4 0h4M7 4h4v6H7zM14 14h4v6h-4z',menu:'M3 5h18M3 12h18M3 19h18',book:'M12 6q-5-4-10-2v15q6-2 10 2 4-4 10-2V4q-5-2-10 2v15',arrow:'M4 12h16m-6-6 6 6-6 6',ok:'M3 12l6 6L21 5'}
const icon=(n,w=18)=>`<svg width="${w}" height="${w}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round" stroke-linecap="round"><path d="${paths[n]}"/></svg>`
const tag=(s,c='')=>`<span class="tag ${c}">${esc(s)}</span>`, card=s=>`<article class="panel">${s}</article>`
const btn=(label,a,v='',cls='link')=>`<button type="button" class="${cls}" data-do="${a}" data-v="${esc(v)}">${label}</button>`
const head=(p,sub,act='')=>`<div class="between heading"><div><h1>${names[p]}</h1><div class="sub">${sub}</div></div><div class="row">${act}</div></div>`
const art=`<svg class="art" viewBox="0 0 380 220" fill="none"><defs><linearGradient id="glass" x2="1" y2="1"><stop stop-color="#fff"/><stop offset="1" stop-color="#83b6ff"/></linearGradient><linearGradient id="base" x2=".3" y2="1"><stop stop-color="#77cfff"/><stop offset="1" stop-color="#1f58ea"/></linearGradient></defs><g stroke="#8ab9ff"><path d="M12 150L200 35l161 92-180 101zM155 16l200 118M93 194L356 44M118 66L360 197" stroke-dasharray="4 4"/><path d="M100 172l37-22v-46l90-50 66 37v60l56 30M139 105L85 72l-40 25M288 103l45-26V40"/></g><g transform="translate(210 65)"><path d="M-88 75v12l88 51 88-51V75" fill="#5e92ff"/><path d="M-88 75L0 24l88 51-88 51z" fill="url(#glass)" stroke="white"/><path d="M-76 48v15l76 44 76-44V48" fill="#2d64dc"/><path d="M-76 48L0 4l76 44-76 44Z" fill="url(#base)" stroke="white"/><path d="M-76 19v10L0 73l76-44V19" fill="#6897fe"/><path d="M-76 19l76-44 76 44L0 63Z" fill="url(#glass)" stroke="white" stroke-width="2"/><path d="M-45 15l35-20 42 24-35 20zm16 0L-9 4m-10 17L1 10M-9 27L11 16" stroke="#548bf6" stroke-width="3" stroke-linejoin="round"/></g><g fill="#447bff" stroke="#fff" stroke-width="3"><circle cx="84" cy="72" r="6"/><circle cx="332" cy="40" r="6"/><circle cx="349" cy="181" r="6"/><circle cx="100" cy="172" r="6"/></g></svg>`
let page,timer,focusId='',instanceId=sessionStorage.getItem('knowhub.instance')||'',draft,flow,inst,graphData,question='',lastRef='',scope={},epoch=0
const main=$('#main'),modal=$('#modal')
const requestId=()=>Array.from(crypto.getRandomValues(new Uint8Array(16)),b=>b.toString(16).padStart(2,'0')).join('')
function say(t){const el=$('#toast');el.textContent=t;el.classList.add('show');clearTimeout(timer);timer=setTimeout(()=>el.classList.remove('show'),3500)}
async function api(path,data,method,sid){
 const r=await fetch('/api/v1'+path,{method:method||(data?'POST':'GET'),headers:{...(sid?{'X-KnowHub-Space':sid}:spaceHeader()),'Content-Type':'application/json'},body:data?JSON.stringify(data):undefined})
 const b=await r.json()
 if(!r.ok)throw Object.assign(Error((b.message||b.error)+' · HTTP '+r.status),{status:r.status})
 return b
}
function show(title,body){modal.innerHTML=`<div class="between"><h2>${esc(title)}</h2>${btn('✕','close','','icon')}</div>${body}`;modal.showModal();modal.scrollTop=0}
const state={answered:'已找到依据',conflict:'规则冲突',insufficient_evidence:'证据不足',not_found:'未找到',candidates:'候选原因',candidate:'候选',confirmed:'已核实',disputed:'有争议',in_progress:'进行中',awaiting_input:'等待输入',awaiting_human_review:'待人工复核',draft:'草稿',in_review:'待审核'}
const badge=s=>tag(state[s]||s,['answered','confirmed','in_progress'].includes(s)?'green':'amber')
const evCard=(e,i)=>`<div class="ev"><div class="between"><div class="line"><span class="num">${i+1}</span><div><b>${esc(e.source_id)}</b><small>　${esc(e.locator)}</small></div></div>${btn('查看来源 ↗','ev',e.evidence_id)}</div><p>${esc(e.excerpt)}</p></div>`
const relNames={MENTIONS:'提及',HAS_STEP:'包含步骤',DESCRIBES:'描述',SUPPORTED_BY:'依据',ASSOCIATED_WITH:'关联现象',CHECKED_BY:'检查项',USES_RULE:'引用规则',MAY_HAVE_ROOT_CAUSE:'可能原因',DEFINES:'定义流程',HAS_VERSION:'手册版本',APPLIES_TO:'适用设备',REFERENCES:'引用'}
const typeNames={Entity:'本体对象',RootCause:'候选原因',FaultMode:'故障模式',Procedure:'排查手册',ProcessStep:'检查步骤',ProcedureVersion:'版本',ProcessDefinition:'流程',Document:'知识页',DecisionRule:'判定规则',Symptom:'异常现象',Equipment:'设备'}
function network(o,neighbors,mini=false){
 const shown=neighbors.slice(0,mini?4:8), w=mini?340:620,h=mini?222:410,x=w/2,y=h/2-4
 const points=shown.map((r,i)=>{const angle=(i/Math.max(1,shown.length))*Math.PI*2+Math.PI/4;return [Math.cos(angle)*x*.64+x,Math.sin(angle)*y*.69+y,r.object]})
 function node(a,b,t,center=false){
  const color=t.status!=='confirmed'?'#de9023':center?'#245fe8':t.object_type==='Symptom'?'#00a590':'#778ce9'
  let name=t.object_type==='ProcessStep'?t.object_id:t.name
  const len=mini?8:11
  return `<g class="node" role="button" tabindex="0" data-do="node" data-v="${esc(t.object_id)}" transform="translate(${a},${b})"><title>${esc(t.name)}</title><circle r="${center?23:16}" fill="${color}" opacity=".13"/><circle r="${center?16:10}" fill="${color}" stroke="#fff" stroke-width="2"/><text y="${center?34:27}" font-size="${mini?12:14}" text-anchor="middle" fill="#26385b" font-weight="550">${esc(name.length>len?name.slice(0,len-1)+'…':name)}</text></g>`
 }
 return `<div class="graphBox"><svg viewBox="0 0 ${w} ${h}">${map(points,([a,b,t])=>`<path d="M${x} ${y} L${a} ${b}" stroke="${t.status==='candidate'?'#e6ad56':'#9cb7ef'}" stroke-width="1.6" ${t.status==='confirmed'?'':'stroke-dasharray="5 3"'}/>`)}${map(points,([a,b,t])=>node(a,b,t))}${node(x,y,o,true)}</svg></div><div class="row legend">${map([['#245fe8','当前对象'],['#00a590','现象'],['#778ce9','关联对象'],['#de9023','待核实']],([c,l])=>`<span><i style="background:${c}"></i>${l}</span>`)}</div>`
}
async function searchPage(){
 main.innerHTML=`<section class="hero">${art}<div class="heroCopy"><h1>知识检索</h1><div class="sub">在「${esc(currentSpace.name)}」中检索已发布资料，查看原文与版本。</div>
 <form class="query" id="sf">${icon('search',21)}<input id="q" aria-label="检索问题" value="${esc(question)}" maxlength="1000" required placeholder="输入问题、关键词或对象编码">${btn(icon('filter'),'filters','','icon')}<button class="primary">检索</button></form>
 <div id="filters" ${Object.keys(scope).length?'':'hidden'}>${filters(scope)}</div>
 <div class="row examples">${map(currentSpace.examples||[],q=>btn(esc(q),'query',q,''))}</div></div></section><div id="results"></div>`
 $('#sf').onsubmit=e=>{e.preventDefault();run().catch(e=>say(e.message))}
 $('#sf .icon').title='按空间字段筛选'
 $('#sf .icon').hidden=!fields.length
 if(question)return run()
 const items=(await api('/knowledge/pages')).items
 if(!$('#results'))return
 $('#results').innerHTML=card(items.length?'<h2>已发布资料</h2>'+map(items.slice(0,12),p=>btn(esc(p.title)+'<small>'+esc(p.scope)+'</small>','doc',p.page_id,'item block')):
 '<div class="empty"><h3>这个空间还没有已发布资料</h3><p>发布后，可以在这里检索正文并核对引用。</p>'+(canEdit()?btn('导入第一份资料','review','','primary space'):'')+'</div>')
}
async function run(){
 const box=$('#results'),ticket=++epoch
 question=$('#q').value.trim();scope=readFilters()
 if(!question)return say('请输入问题')
 box.innerHTML='<div class="empty">正在检索已发布知识…</div>'
 const r=await api('/knowledge/query',{query:question,context:scope,include_graph:true})
 if(ticket!==epoch)return
 lastRef=r.query_reference_id
 if(!r.page_id){box.innerHTML=card(`<div class="empty"><h3>未找到匹配的已发布知识</h3><p>试试缩短关键词或清除范围筛选。</p><div class="space">${btn('清空筛选','reset','','soft')}　${(canPublish()?btn('查看知识版本','manage'):'')}</div></div>`);return}
 const [o,n]=await Promise.all([api('/ontology/objects/'+r.object_id),api('/ontology/objects/'+r.object_id+'/neighbors')])
 if(ticket!==epoch)return
 const a=card(`<div class="between"><h2>${icon('book',20)}知识回答</h2>${badge(r.result_status)}</div><p class="answer">${esc(r.answer)}${btn('1','ev',r.evidence[0].evidence_id,'refnum')}</p>
 ${map(r.candidate_causes,c=>`<div class="callout warn"><b>候选原因 · 需现场核实</b>${esc(c.name)}</div>`)}
 <div class="meta">${btn(icon('review',15)+esc(r.title),'doc',r.page_id,'line')}<span>v${esc(r.matches[0].version)}</span>${btn('查看查询引用 ↗','ref',lastRef)+(account.admin?' '+btn('在调试台打开','debugQuery'):'')}</div>`)
 const ev=card(`<div class="between"><h2>${icon('review',19)}原文证据 ${tag(r.evidence.length,'gray')}</h2>${btn('查看知识页','doc',r.page_id)}</div>${map(r.evidence,evCard)}`)
 const g=card(`<div class="between"><h2>${icon('graph')}关联图谱</h2>${btn('展开图谱 '+icon('arrow',15),'node',r.object_id)}</div>${network(o,n.neighbors,true)}`)
 let other=''
 if(r.process_id){
 const {items}=await api('/process-instances')
 items.sort((a,b)=>b.updated_at.localeCompare(a.updated_at))
 const i=items.find(x=>x.current_step_id===r.matched_step_id)||items[0]
 other=card(`<div class="between"><h2>${icon('flow')}排查进度</h2>${badge(i.status)}</div><h3 class="space">${esc(r.title)}</h3><small>最近相关实例　${esc(i.instance_id)}</small><div class="track">${map(i.visited_path,(_,k)=>`${k?'<i class="done"></i>':''}<span class="${k===i.visited_path.length-1?'current':'done'}"></span>`)}</div><div class="between"><small>当前节点　<b>${esc(i.current_step_id)}</b></small>${btn('查看流程 '+icon('arrow',14),'instance',i.instance_id)}</div>`)
 }
 const more=r.matches.length>1?card('<h2>其他相关知识</h2>'+map(r.matches.slice(1),p=>btn(esc(p.title),'doc',p.page_id,'item block'))):''
 if(ticket===epoch)box.innerHTML=`<div class="cols"><div class="gap">${a}${ev}${more}</div><div class="gap">${g}${other}</div></div>`
}
async function graphPage(){
 const ticket=epoch,data=await api('/ontology/objects')
 if(ticket!==epoch)return
 if(!data.items.length){main.innerHTML=head("graph","查看已发布知识及其关联。")+card('<div class="empty">暂无可浏览的知识对象</div>');return}
 graphData=data
 main.innerHTML=head('graph','从一个对象查看直接关联，选择节点继续探索。')+`<div class="cols"><div class="gap">${card('<div class="between"><h2>对象关系</h2>'+tag(graphData.items.length+' 个对象 · '+graphData.relations.length+' 条关系')+'</div><div id="network"></div>')}${card('<h2>对象目录</h2><input class="space" id="filter" placeholder="按名称、类型或编码筛选"><div class="scroll" id="objs"></div>')}</div><div id="detail"></div></div>`
 function list(){const q=$('#filter').value.toLowerCase();$('#objs').innerHTML=map(graphData.items.filter(o=>(o.name+o.object_id+typeNames[o.object_type]).toLowerCase().includes(q)),o=>btn(esc(o.name)+`<small>${esc(o.entity_type||typeNames[o.object_type])} · ${esc(o.object_id)}</small>`,'node',o.object_id,'item block'))||'没有匹配对象'}
 $('#filter').oninput=list;list();await detail(focusId)
}
async function detail(id){
 const o=graphData.items.find(x=>x.object_id===id)||graphData.items[0]
 focusId=o.object_id
 const n=await api('/ontology/objects/'+focusId+'/neighbors')
 if(!$('#network')||o.object_id!==focusId)return
 $('#network').innerHTML=network(o,n.neighbors)+`<p class="sub space">图中展示 ${Math.min(n.neighbors.length,8)} 条直接关系，完整列表共 ${n.neighbors.length} 条。</p>`
 $('#detail').innerHTML=card(`<div class="between"><h2>${esc(o.name)}</h2>${badge(o.status)}</div><small>${esc(o.entity_type||typeNames[o.object_type])} · ${esc(o.object_id)}</small><p class="pad">${esc(o.summary)}</p>${o.evidence_ids.length?btn('查看原文','ev',o.evidence_ids[0]):'合成数据'}<hr><h2>关联对象</h2>${map(n.neighbors,r=>`<div class="item">${btn(esc(r.object.name),'node',r.object.object_id)}<div class="between"><small>${r.direction==='incoming'?'←':'→'} ${esc(relNames[r.relation_type]||r.relation_type)} · ${state[r.review_status]}</small>${r.evidence_ids.length?btn('证据','ev',r.evidence_ids[0]):''}</div></div>`)}`)
}
const outcomes={pass:'确认通过',select:'选择分支',miss:'未命中',hit:'命中候选项',uncertain:'暂不确定',measurement:'记录间隙'}
let definitionPath
// NC-WT-02: pin the six lanes for visual stability across instance updates.
// All step IDs, transitions and hit bindings come from the versioned definition.
const checkTitles={
 A1_02:'检查极柱表面',A1_03:'验证寻址圆心',A1_04:'检查寻址防呆',A1_05:'核对纠偏基准',
 A2_02:'检查视场畸变',A2_03:'核对轨迹坐标',
 A3_02:'检查治具定位',A3_03:'检查相机支架',A3_04:'验证标定精度',A3_05:'核对程序版本',
 B1_01:'电芯堆叠错位',B2_01:'巴片放置偏移',B3_01:'巴片来料偏移'
}
function flowChart(def,record,events){
 if(def.process_id!=='flow-NC-WT-02')return genericFlowChart(def,record)
 const next=id=>def.edges.filter(e=>e.source===id)
 const entry=def.entry_step_id,root=next(entry)[0].target,stop=def.escalate_step_id
 const positions=new Map(), lines=[],captions=[],nodes=[],hits=[]
 const visited=new Set(record.visited_path)
 const traced=new Set(record.visited_path.slice(1).map((v,i)=>record.visited_path[i]+'>'+v))
 const hitIds=new Set(events.filter(e=>e.payload.outcome==='hit').map(e=>e.step_id))
 const pos=(id,x,y,w,h,shape,title,code='')=>positions.set(id,{id,x,y,w,h,shape,title,code})
 pos(entry,500,31,194,42,'pill','开始偏焊排查')
 pos(root,500,113,230,84,'diamond','偏移类型？')
 pos(stop,500,822,264,46,'pill','转交设备 / 工艺工程师')
 const cols=[[108,296,484],[653,790,927]]
 next(root).forEach((group,g)=>{
   const xs=cols[g]
   pos(group.target,xs[1],218,208,90,'diamond',group.label.split('·').pop().trim(),g?'B 组':'A 组')
   next(group.target).forEach((branch,j)=>{
     let id=branch.target, row=0
     while(id&&id!==stop&&!positions.has(id)){
       const gate=def.nodes.find(n=>n.step_id===id).step_type==='branch_gate'
       if(gate){
         const [code,title]=branch.label.split('·').map(s=>s.trim())
         pos(id,xs[j],356,160,90,'diamond',title.replace('同一焊点固定偏焊','固定焊点偏焊'),code+' 确认')
       }else{
         pos(id,xs[j],g?356:462+row++*84,g?122:136,56,'box',checkTitles[id]||id,id)
       }
       id=next(id).find(e=>e.outcome===(gate?'pass':'miss'))?.target
     }
   })
 })
 function label(x,y,s,cls=''){
   captions.push(`<text class="edgeLabel ${cls}" x="${x}" y="${y}">${esc(s)}</text>`)
 }
 function line(d,active,kind='',key='',arrow=true){
   const style=active?'traced':kind||'normal'
   lines.push({active,markup:`<path class="route ${style}" data-route="${esc(key)}" d="${d}" ${arrow?`marker-end="url(#arr-${style})"`:''}/>`})
 }
 const coords=(a,b)=>'M'+a+' '+b
 for(const e of def.edges){
   const a=positions.get(e.source),b=positions.get(e.target)
   if(!a||!b)continue
   const key=a.id+'>'+b.id,active=traced.has(key),style=active?'traced':''
   const {x,y,w,h}=a, bottom=y+h/2,top=b.y-b.h/2
   let d=coords(x,bottom)
   if(a.id===root){
     d=coords(x+Math.sign(b.x-x)*w/2,y)+`H${b.x}V${top-3}`
     label(b.x,149,b.x<500?'焊缝偏移':'巴片偏移',style)
   }else if(e.outcome==='select'){
     d+=`V293H${b.x}V${top-3}`
   }else if(b.id===stop){
     if(x>580){
       d=coords(x+w/2,y)+`H${x+67}V449H994V779H500V${top-3}`
     }else{
       d+=`V779H500V${top-3}`
     }
   }else if(e.outcome==='miss'&&a.shape==='diamond'){
     // The small bridge crosses the outgoing stem without joining it.
     const back=x-89
     d=coords(x-w/2,y)+`H${back}V273`+(back>296?'H303Q296 259 289 273':'')+'H19V218H189'
     line(d,active,'back',key);continue
   }else{
     d+='V'+(top-3)
     if(a.shape==='diamond')label(x,418,'通过',style)
   }
   line(d,active,'',key)
 }
 label(104,207,'未通过 · 返回选择','back')
 label(807,436,'未命中','normal')
 label(298,770,'本支路未命中','normal')
 for(const a of positions.values()){
   const {x,y,w,h,id,shape,code,title}=a
   const node=def.nodes.find(n=>n.step_id===id)
   const current=record.current_step_id===id
   const status=current?'current':visited.has(id)?'past':'future'
   const outline=shape==='diamond'?`<path class="shape" d="M0 ${-h/2} L${w/2} 0 0 ${h/2} ${-w/2} 0Z"/>`:
     `<rect class="shape" x="${-w/2}" y="${-h/2}" width="${w}" height="${h}" rx="${shape==='pill'?h/2:10}"/>`
   nodes.push(`<g transform="translate(${x} ${y})" class="node chartStep ${status} ${shape}" tabindex="0" role="button" data-do="step" data-v="${esc(id)}" aria-label="${esc(id+' '+title+(current?' 当前步骤':''))}" ${current?'aria-current="step"':''}>
    <title>${esc(id+' · '+node.description)}</title>${outline}
    ${code?`<text class="stepCode" y="-6">${esc(code)}</text>`:''}
    <text class="stepTitle" y="${code?15:6}">${esc(title)}</text>
   </g>`)
   if(!def.hit_bindings[id])continue
   const vertical=x>580,hx=vertical?x:x+94,hy=vertical?y+48:y,seen=hitIds.has(id)
   line(vertical?`M${x} ${y+28}v4`:`M${x+68} ${y}h10`,seen,'hit',id+'>hit',false)
   hits.push(`<g data-hit="${esc(id)}" class="hitPort ${seen?'seen':''}" transform="translate(${hx} ${hy})"><circle r="16"/><text y="4">命中</text></g>`)
 }
 const markers=map(['normal','traced','back','hit','preview'],s=>`<marker id="arr-${s}" viewBox="0 0 10 10" markerWidth="9" markerHeight="9" refX="8" refY="5" markerUnits="userSpaceOnUse" orient="auto"><path d="M0 0L10 5 0 10Z" class="tip ${s}"/></marker>`)
 const rule=`<g class="hitKey" transform="translate(604 497)">
  <rect width="358" height="230" rx="14" fill="#fffbf2" stroke="#edd6a7" stroke-width="1.4"/>
  <g class="hitPort" transform="translate(36 33)"><circle r="17"/><text y="4">命中</text></g>
  <text x="64" y="39" class="keyTitle">记录候选原因</text>
  <path d="M20 64H338" stroke="#e8d6b7"/>
  <text x="22" y="95">A 组 · 记录焊缝间隙（mm）</text>
  <path d="M32 106v21" class="route hit" marker-end="url(#arr-hit)"/>
  <text x="22" y="152">交由人工复核</text>
  <path d="M20 174H338" stroke="#e8d6b7"/>
  <text x="22" y="206">B 组 · 等待补充观察</text></g>`
 const svg=`<svg id="flowMap" viewBox="0 0 1012 862" width="1012" height="862" role="group" aria-label="偏焊排查流程，点击步骤查看原文"><defs>${markers}</defs>
 ${map(lines.sort((a,b)=>Number(a.active)-Number(b.active)),l=>l.markup)}${captions.join('')}${nodes.join('')}${hits.join('')}${rule}</svg>`
 const tool=(s,k,title)=>`<button type="button" class="chartTool" data-chart="${k}" title="${title}" aria-label="${title}">${s}</button>`
 return `<div class="chartBar"><div class="row chartLegend"><span><i></i>当前节点</span><span><i></i>已走路径</span><span><i></i>未经过</span></div>
 <div class="chartTools">${tool('−','out','缩小')}${tool('<span id="flowScale"></span>','fit','适应宽度')}${tool('＋','in','放大')}${tool('定位','locate','定位当前节点')}${tool('展开','wide','展开流程图')}</div></div>
 <div id="flowViewport" tabindex="0">${svg}</div><p class="chartHint">点击节点查看手册，拖动画布查看其他分支。虚线蓝色箭头表示待提交路径。</p>`
}
function genericFlowChart(def,record){
 const nodes=def.nodes||def.steps||[], idOf=n=>n.id||n.step_id
 const byId=new Map(nodes.map(n=>[idOf(n),n])), levels=new Map([[def.entry_step_id,0]]), queue=[def.entry_step_id]
 while(queue.length){
   const id=queue.shift(),level=levels.get(id)
   for(const edge of def.edges.filter(e=>e.source===id))if(!levels.has(edge.target)){
     levels.set(edge.target,level+1);queue.push(edge.target)
   }
 }
 const groups=new Map()
 for(const node of nodes){const level=levels.get(idOf(node))||0;if(!groups.has(level))groups.set(level,[]);groups.get(level).push(node)}
 const maxRows=Math.max(1,...Array.from(groups.values(),g=>g.length)),height=Math.max(520,maxRows*112+110),width=Math.max(1012,(Math.max(...groups.keys())+1)*250+120)
 const pos=new Map()
 for(const [level,group] of groups.entries())group.forEach((node,i)=>pos.set(idOf(node),{x:75+level*250,y:(height-group.length*112)/2+56+i*112}))
 const visited=new Set(record.visited_path||[]), lines=[],cards=[]
 for(const edge of def.edges){const a=pos.get(edge.source),b=pos.get(edge.target);if(!a||!b)continue
   const active=(record.visited_path||[]).some((id,i,path)=>id===edge.source&&path[i+1]===edge.target)
   lines.push(`<path class="route ${active?'traced':'normal'}" d="M${a.x+190} ${a.y}H${b.x-18}V${b.y}" marker-end="url(#arr-${active?'traced':'normal'})"/>`)
   lines.push(`<text class="edgeLabel" x="${(a.x+b.x)/2+36}" y="${(a.y+b.y)/2-6}">${esc(edge.label||edge.outcome||'')}</text>`)
 }
 for(const node of nodes){const id=idOf(node),p=pos.get(id);if(!p)continue
   const state=record.current_step_id===id?'current':visited.has(id)?'past':'future'
   cards.push(`<g class="node chartStep ${state} box" transform="translate(${p.x} ${p.y})" tabindex="0" role="button" data-do="step" data-v="${esc(id)}" aria-label="${esc(node.title||node.label||id)}"><rect class="shape" x="0" y="-34" width="190" height="68" rx="10"/><text class="stepTitle" y="5">${esc(node.title||node.label||id)}</text><text class="stepCode" y="23">${esc(id)}</text></g>`)
 }
 const svg=`<svg id="flowMap" viewBox="0 0 ${width} ${height}" width="${width}" height="${height}" role="group" aria-label="流程定义图"><defs><marker id="arr-normal" viewBox="0 0 10 10" markerWidth="9" markerHeight="9" refX="8" refY="5" markerUnits="userSpaceOnUse" orient="auto"><path d="M0 0L10 5 0 10Z" class="tip normal"/></marker><marker id="arr-traced" viewBox="0 0 10 10" markerWidth="9" markerHeight="9" refX="8" refY="5" markerUnits="userSpaceOnUse" orient="auto"><path d="M0 0L10 5 0 10Z" class="tip traced"/></marker></defs>${lines.join('')}${cards.join('')}</svg>`
 return `<div class="chartBar"><div class="row chartLegend"><span><i></i>当前节点</span><span><i></i>已走路径</span><span><i></i>未经过</span></div></div><div id="flowViewport" tabindex="0">${svg}</div><p class="chartHint">流程图由当前发布版本的节点与连线生成。</p>`
}
function mountFlowChart(saved){
 const vp=$('#flowViewport'),svg=$('#flowMap'),panel=vp.closest('.panel'),wide=panel.querySelector('[data-chart=wide]')
 let scale=1,auto=true
 const baseW=svg.viewBox.baseVal.width||1012,baseH=svg.viewBox.baseVal.height||862
 function resize(factor,fit=false){
   const x=(vp.scrollLeft+vp.clientWidth/2)/scale,y=(vp.scrollTop+vp.clientHeight/2)/scale
   auto=fit;scale=fit?Math.min(1.4,vp.clientWidth/baseW):Math.min(2.2,Math.max(.28,factor))
   svg.style.width=(baseW*scale)+'px';svg.style.height=(baseH*scale)+'px'
   $('#flowScale').textContent=Math.round(100*scale)+'%'
   vp.scrollLeft=fit?0:x*scale-vp.clientWidth/2;vp.scrollTop=fit?0:y*scale-vp.clientHeight/2
 }
 function locate(zoom=true){
   if(zoom&&scale<.81)resize(.9)
   const a=svg.querySelector('.current').getBoundingClientRect(),b=vp.getBoundingClientRect()
   vp.scrollBy({left:a.left+a.width/2-b.left-b.width/2,top:a.top+a.height/2-b.top-b.height/2})
 }
 function expand(){
   const on=panel.classList.toggle('wideChart')
   wide.textContent=on?'收起':'展开'
   wide.title=on?'收起流程图':'展开流程图';wide.setAttribute('aria-label',wide.title)
   resize(1,true);wide.focus({preventScroll:true})
 }
 panel.querySelectorAll('[data-chart]').forEach(b=>b.onclick=()=>({
   in:()=>resize(scale*1.2),out:()=>resize(scale/1.2),fit:()=>resize(1,true),locate,wide:expand
 })[b.dataset.chart]())
 panel.onkeydown=e=>{if(e.key==='Escape'&&panel.classList.contains('wideChart'))expand()}
 const observer=new ResizeObserver(()=>{if(auto&&vp.isConnected)resize(1,true)})
 observer.observe(vp)
 const cleanup=new MutationObserver(()=>{if(!vp.isConnected){observer.disconnect();cleanup.disconnect()}})
 cleanup.observe(main,{childList:true})
 // Keep manual zoom when the same instance advances.
 if(saved&&!saved.auto)resize(saved.scale)
 else if(vp.clientWidth<660)resize(.86)
 else resize(1,true)
 if(!auto||vp.scrollHeight>vp.clientHeight)locate(false)
 let drag
 vp.onpointerdown=e=>{
   if(e.pointerType!=='mouse'||e.button!==0||e.target.closest('.chartStep')||e.target===vp)return
   drag={x:e.clientX+vp.scrollLeft,y:e.clientY+vp.scrollTop}
   vp.setPointerCapture(e.pointerId)
   vp.classList.add('panning')
 }
 vp.onpointermove=e=>{
   if(drag)vp.scrollTo(drag.x-e.clientX,drag.y-e.clientY)
 }
 vp.onlostpointercapture=()=>{drag=null;vp.classList.remove('panning')}
 return ()=>({auto,scale})
}

const stepName=id=>({ESCALATE_ME:'转交设备或工艺工程师',DECISION_ROOT:'判断偏移类型',ENTRY:'开始偏焊排查'})[id]||checkTitles[id]||flow.nodes.find(n=>(n.id||n.step_id)===id)?.title||id

let chartState
function choices(id){
 const node=flow.nodes.find(n=>(n.id||n.step_id)===id)||{}
 const gate=node.step_type==='branch_gate'
 const options=flow.edges.filter(e=>e.source===id).map(e=>({
   outcome:e.outcome,option_id:e.option_id,target:e.target,
   label:e.label||(gate&&e.outcome==='miss'?'未通过':outcomes[e.outcome]||e.outcome),
   effect:stepName(e.target)
 }))
 const binding=(flow.hit_bindings||{})[id]
 if(binding)options.push({outcome:'hit',label:'命中候选项',effect:binding.rule_id?'记录焊缝间隙':'等待补充观察'})
 options.push({outcome:'uncertain',label:'暂不确定',effect:'保留当前节点'})
 return options
}

function highlightChoice(id,option){
 const svg=$('#flowMap')
 svg.querySelectorAll('.chartStep.preview, .hitPort.preview').forEach(el=>el.classList.remove('preview'))
 const key=id+'>'+(option?.target||option?.outcome)
 for(const route of svg.querySelectorAll('[data-route]')){
   const show=route.dataset.route===key
   route.classList.toggle('preview',show)
   if(route.hasAttribute('marker-end')){
     const base=route.classList[1]
     route.setAttribute('marker-end',`url(#arr-${show?'preview':base})`)
   }
 }
 for(const el of svg.querySelectorAll('.chartStep,[data-hit]')){
   const isTarget=option?.target&&el.dataset.v===option.target
   const isHit=option?.outcome==='hit'&&el.dataset.hit===id
   if(isTarget||isHit)el.classList.add('preview')
 }
}

function observationForm(record,options){
 if(record.status==='awaiting_human_review'){
   const message=record.blocked_reason==='rule_conflict'?'0.50 mm 同时落入两条规则，请对照原文人工复核。':'请由设备或工艺人员复核，系统仅记录结果。'
   return `<div class="callout warn space"><b>等待人工复核</b>${message}
     <div class="row">${map(record.evidence_ids||[],(id,j)=>btn('规则依据 '+(j+1),'ev',id))}</div></div>`
 }
 const node=flow.nodes.find(n=>(n.id||n.step_id)===record.current_step_id)||{}
 const dynamic=(node.form_fields||[]).map(id=>{const f=flow.field_schema?.[id]||{id,label:id,type:'string'}
   const kind=f.type==='enum'||f.type==='boolean'?'select':f.type==='number'?'number':f.type==='date'?'date':'text'
   const required=f.required===false?'':'required'
   return `<label>${esc(f.label||id)}${f.unit?' · '+esc(f.unit):''}${required?'（必填）':'（选填）'}</label>`+
     (kind==='select'?`<select data-field="${esc(id)}" data-kind="${esc(f.type)}" ${required}><option value="">请选择</option>${map(f.type==='boolean'?[true,false]:f.options||[],v=>`<option value="${esc(v)}">${esc(v===true?'是':v===false?'否':v)}</option>`)}</select>`:
       `<input data-field="${esc(id)}" data-kind="${esc(f.type)}" type="${kind}" ${required} ${kind==='number'?'step="any"':''}>`)
 }).join('')
 const input=record.pending_rule_id?`<label for="mm">焊缝与台阶间隙（mm）</label>
   <input id="mm" required inputmode="decimal" autocomplete="off" placeholder="请输入实测值" maxlength="17">`:
   `${dynamic}<fieldset><legend>${options[0]?.outcome==='select'?'选择排查分支':'观察结果'}</legend>
   ${map(options,(o,i)=>`<label class="choice"><input type="radio" name="outcome" value="${i}" required>
    <span>${esc(o.label)}</span>${o.outcome==='select'?'':`<small>${esc(o.effect)}</small>`}</label>`)}
   </fieldset>`
 return `<form id="event">${input}
   <input id="note" maxlength="300" aria-label="补充观察记录" placeholder="补充观察记录（选填）">
   <div id="nextHint" role="status"></div><button type="submit" class="primary" disabled>提交观察结果</button>
   <div id="eventError" role="alert" hidden></div></form>`
}

function timeline(events){
 return `<div class="between"><h2>${icon('history')}排查记录</h2>${tag(events.length+' 条','gray')}</div>
 <div class="timeline">${map(events.slice().reverse(),e=>{
   const {outcome,note,gap_mm,option_id}=e.payload
   const choice=choices(e.step_id).find(o=>o.outcome===outcome&&o.option_id===option_id)
   const result=outcome==='measurement'?gap_mm+' mm':choice?.label||outcomes[outcome]
   return `<div>${btn(esc(stepName(e.step_id)),'step',e.step_id,'logStep')}
     <p>${esc(result)}${e.step_id!==e.current_step_id?' → '+esc(e.current_step_id):''}</p>
     ${note?`<p class="logNote">${esc(note)}</p>`:''}<small>${time(e.event_time)} · v${e.state_version}</small></div>`
 })}</div>`
}

async function flowPage(){
 const ticket=++epoch
 const [data,definitions]=await Promise.all([api('/process-instances'),api('/process-definitions')])
 if(ticket!==epoch)return
 const list=data.items.sort((a,b)=>b.updated_at.localeCompare(a.updated_at))
 if(!list.length){
   const items=definitions.items||[]
   main.innerHTML=head('flow','选择已发布的流程定义，创建独立的流程实例。')+
     (items.length?`<div class="cols">${map(items,d=>card(`<h2>${esc(d.title||d.name||d.process_id)}</h2><p class="sub">${esc(d.process_id)} · ${esc(d.version_id)}</p><p>${esc(d.description||'')}</p>${btn('创建实例','startProcess',d.process_id+'|'+d.version_id,'primary')}`))}</div>`:
       `<section class="panel"><h2>当前空间还没有已发布流程</h2><p class="sub">流程定义由知识管理员通过领域包导入。</p></section>`)
   return
 }
 const selected=list.find(i=>i.instance_id===instanceId)||list[0]
 const iid=selected.instance_id,cur=selected.current_step_id
 const definitionPathForInstance=`/process-definitions/${encodeURIComponent(selected.process_id)}/versions/${encodeURIComponent(selected.process_version)}`
 const definition=await api(definitionPathForInstance)
 const t=await api('/process-instances/'+iid+'/timeline')
 if(ticket!==epoch)return
 const saved=inst?.instance_id===iid?chartState?.():null
 flow=definition;inst=selected;instanceId=iid
 sessionStorage.setItem('knowhub.instance',iid)
 const n=flow.nodes.find(x=>(x.id||x.step_id)===cur)||{},options=choices(cur)
 const diagram=`<div class="between"><h2>${icon('flow')}${esc(flow.title||flow.name||flow.process_id)}</h2>${tag(flow.version||flow.version_id)}</div>
   <select id="instances" aria-label="选择流程实例" class="listselect">
   ${map(list,i=>`<option ${iid===i.instance_id?'selected':''} value="${esc(i.instance_id)}">${esc(i.instance_id)} · ${esc(i.current_step_id)} · ${state[i.status]}</option>`)}</select>
   ${flowChart(flow,inst,t.events)}`
 const info=`<div class="between"><span class="stepLabel">当前节点 · ${esc(cur)}</span>${badge(inst.status)}</div>
   <h2 id="stepHeading" tabindex="-1">${esc(stepName(cur))}</h2><p>${esc(n.description)}</p>
   <div class="stepLinks">${map(n.evidence_ids,k=>btn(icon('book',15)+'手册原文','ev',k))}
   ${btn(icon('graph',15)+'关联图谱','node',cur)}</div>
   ${canObserve()?observationForm(inst,options):tag('只读')}`
 main.innerHTML=head('flow','选择观察结果，预览排查路径。提交后更新当前节点。',btn('刷新','flow','','secondary')+(canEdit()?btn('＋ 新建实例','create','','primary'):''))+
   `<div class="cols flowLayout"><div class="gap">${card(diagram)}</div>
   <div class="gap" id="progressPanel">${card(info)}${card(t.events.length?timeline(t.events):'<h2>排查记录</h2><p class="sub space">提交首次观察后将在这里显示。</p>')}</div></div>`
 chartState=mountFlowChart(saved)
 $('#instances').onchange=e=>act('instance',e.target.value).catch(err=>say(err.message))
 if($('#event'))bindObservation(inst,options)
}

function bindObservation(record,options){
 const form=$('#event'),submit=form.querySelector('button'),mm=$('#mm'),note=$('#note')
 const iid=record.instance_id,cur=record.current_step_id,version=record.state_version
 const key='knowhub.observation.'+iid
 const saved=JSON.parse(sessionStorage.getItem(key)||'null')
 if(saved?.version===version){
   note.value=saved.note
   if(mm)mm.value=saved.mm
   for(const field of form.querySelectorAll('[data-field]'))if(saved.fields?.[field.dataset.field]!=null)field.value=saved.fields[field.dataset.field]
   else if(saved.index!=null)form.elements.outcome.value=saved.index
 }
 let pending=false,locked=false
 const choice=()=>form.querySelector(':checked')?.value
 const valid=()=>/^\d{1,8}(?:\.\d{1,8})?$/.test(mm.value.trim())
 function update(){
   const index=choice(),option=options[index]
   const fields=Object.fromEntries([...form.querySelectorAll('[data-field]')].map(f=>[f.dataset.field,f.value]))
   sessionStorage.setItem(key,JSON.stringify({version,note:note.value,index,mm:mm?.value,fields}))
   highlightChoice(cur,option)
   submit.disabled=locked||pending||(mm?!valid():!option)||!form.checkValidity()
   const hint=mm?(!mm.value?'记录后交由人工复核':!valid()?'请输入非负数，整数和小数各最多 8 位':Number(mm.value)===.5?'两条规则在此处重叠，需人工复核':'提交后等待人工复核'):
     option?'提交后 · '+option.effect:'请选择一项，确认后再提交'
   $('#nextHint').textContent=hint
 }
 form.oninput=update
 update()
 form.onsubmit=async e=>{
   e.preventDefault()
   if(submit.disabled||pending||locked)return
   const option=options[choice()]
   const fields=Object.fromEntries([...form.querySelectorAll('[data-field]')].filter(f=>f.value!=='').map(f=>[
     f.dataset.field,f.dataset.kind==='number'?Number(f.value):f.dataset.kind==='boolean'?f.value==='true':f.value]))
   const payload=mm?{outcome:'measurement',gap_mm:mm.value.trim(),unit:'mm'}:{outcome:option.outcome,option_id:option.option_id,...fields}
   payload.note=note.value.trim()
   const id=requestId(),error=$('#eventError')
   pending=true;error.hidden=true
   for(const el of form.elements)el.disabled=true
   submit.textContent='正在记录…'
   try{
     const updated=await api('/process-instances/'+iid+'/events',{step_id:cur,event_id:id,expected_state_version:version,idempotency_key:id,source_system:'knowhub-local-ui',event_time:new Date().toISOString(),payload})
     locked=true
     sessionStorage.removeItem(key)
     if(!form.isConnected)return
     await flowPage()
     if(page!=='flow'||instanceId!==iid||!$('#stepHeading'))return
     $('#stepHeading').focus({preventScroll:true})
     if(matchMedia('(max-width:1000px)').matches)$('#progressPanel').scrollIntoView({block:'start'})
     say('已记录 · '+(updated.status==='in_progress'?stepName(updated.current_step_id):state[updated.status]))
   }catch(err){
     if(!form.isConnected)return
     const message=locked?'观察已保存，刷新后查看进度。':err.status===409?'其他人已更新流程，请刷新后核对当前节点。':err.message
     locked=locked||err.status===409
     error.textContent=message;error.hidden=false
     if(locked)error.insertAdjacentHTML('beforeend',btn('刷新进度','flow'))
     for(const el of form.elements)el.disabled=false
     pending=false;submit.textContent=locked?'请先刷新进度':'提交观察结果';update()
   }
 }
}
async function upload(name,base64,options={}){
 try{
 const res=await api('/admin/import',{source_name:name,base64,...options})
 say(res.duplicate?'文件已导入，请查看审核队列或版本记录':'已生成草稿')
 await reviewPage(res.page_id)
 }catch(e){say(e.message);await reviewPage()}
}
async function reviewPage(id){
 const ticket=epoch,d=await api('/admin/reviews')
 if(ticket!==epoch||page!=='review')return
 draft=d.items.find(p=>p.page_id===id)||d.items[0]
 main.innerHTML=head('review','支持 PDF、DOCX、TXT、Markdown、HTML 和 YAML，单个文件上限 5 MB。',btn('图片、音视频与 Wiki','library','','secondary')+btn('＋ 导入资料','upload','','primary')+'<input hidden type="file" id="upload" accept=".txt,.pdf,.docx,.md,.markdown,.htm,.html,.yml,.yaml">')+`<div class="cols"><div id="edit"></div><div class="gap">${card(`<h2>审核队列 ${tag(d.items.length)}</h2>${map(d.items,p=>btn(esc(p.title)+`<small>${state[p.status]} · ${time(p.updated_at)}</small>`,'draft',p.page_id,'item block '+(draft===p?'selected':'')))||'<p class="empty">暂无待审资料</p>'}${map(d.failed,p=>`<div class="callout warn space"><b>${esc(p.source_name)}</b>${esc(p.error)}<div class="row">${btn('重试','retry',p.source_id)}${btn('下载原件','download',p.source_id)}</div></div>`)}`)}<div id="source"></div></div></div>`
 $('#upload').onchange=e=>{
 const f=e.target.files[0];if(!f)return
 if(f.size>5242880)return say('单个文件不得超过 5 MB')
 const reader=new FileReader()
 reader.onload=()=>upload(f.name,reader.result.split(',')[1]);reader.readAsDataURL(f)
 }
 if(!draft){$('#edit').innerHTML=card('<p class="empty">导入文件后，可在此编辑并核对原文。</p>');return}
 const p=draft,[catalog,suggested]=await Promise.all([api('/ontology/objects'),api('/admin/assets/entities/'+draft.page_id)])
 if(page!=='review'||draft!==p)return
 const objs=catalog.items.filter(o=>o.source_page!==p.page_id)
 $('#edit').innerHTML=card(`<div class="between"><h2>${icon('review')}审阅知识页</h2>${badge(p.status)}</div>${p.return_note?`<div class="callout warn space">退回原因　${esc(p.return_note)}</div>`:''}
 <label>标题<input id="title" value="${esc(p.title)}"></label>${p.media?captionEditor(p,suggested.locators):`<label>正文<textarea id="body" ${p.parents?'readonly':''}>${esc(p.body)}</textarea></label>`}
 <div class="filters"><label>责任团队<input id="owner" value="${esc(p.owner)}"></label><label>检索别名<input id="aliases" value="${esc(p.aliases_text)}"></label></div>
 <label>知识空间<input id="spaceName" readonly value="${esc(p.space)}"></label>
 ${filters(p.filters)}${entityForm(suggested.items,p)}<label>关联对象 · 取消勾选可移除建议</label>
 <div class="scroll" style="max-height:148px">${map(objs.filter(o=>o.status==='confirmed'&&o.object_id!==p.page_id).sort((a,b)=>Number(p.links.includes(b.object_id))-Number(p.links.includes(a.object_id))),o=>`<label class="check"><input type="checkbox" name="link" value="${esc(o.object_id)}" ${p.links.includes(o.object_id)?'checked':''}>${esc(o.name)}</label>`)}</div>
 <div class="actions">${canPublish()?btn('核实并发布','publish','','primary'):''}${btn('保存草稿','save','','secondary')}${btn('退回补充','return')}</div>`)
 const refs=await Promise.all(p.evidence_ids.slice(0,4).map(k=>api('/admin/evidence/'+k)))
 if(page!=='review'||draft!==p)return
 $('#source').innerHTML=card(`<h2>原始资料</h2><small>${esc(p.source_name||(p.parents?'专题引用':'手册'))} · ${p.evidence_ids.length} 个片段</small><div class="scroll">${map(refs,(e,i)=>evCard(e,i).replace('data-do="ev"','data-do="draftEv"'))}</div>${p.media&&canEdit()?btn('预览媒体','previewAsset',p.source_hash,'soft sm'):''} ${p.source_hash&&canEdit()?btn('下载完整原件','download',p.source_hash):''}`)
}
async function save(action){
 const pid=draft.page_id,path='/admin/pages/'+pid
 let note
 if(action==='return'){note=prompt('请填写退回原因');if(!note?.trim())return}
 if(action==='publish'&&!confirm('确认已核对原文、适用范围及关联对象，并发布到当前空间？'))return
 if(draft.media&&Array.from(document.querySelectorAll('.captionText')).some(e=>!e.value.trim()))return say('请填写每段媒体说明')
 const d=await api(path,{revision:draft.revision,space:$('#spaceName').value,entities:Array.from(document.querySelectorAll('[name=entity]:checked'),x=>+x.value),title:$('#title').value,body:draft.media?Array.from(document.querySelectorAll('.captionText'),e=>e.value.trim()).join('\n'):$('#body').value,owner:$('#owner').value,aliases_text:$('#aliases').value,filters:readFilters(),links:Array.from(document.querySelectorAll('[name=link]:checked'),x=>x.value)},'PUT')
 draft=d
 if(action!=='save')await api(path+'/'+action,{revision:d.revision,note})
 await reviewPage(pid);say({publish:'已发布，可在知识检索中查询',return:'已退回并保存说明',save:'已保存至审核队列'}[action])
}
async function managePage(){
 const {versions}=await api('/admin/history'),{items}=await api('/knowledge/pages')
 main.innerHTML=head('manage','查看当前空间已发布资料和历史版本。',btn('导入与审核','review','','primary'))+card(`<h2>已发布知识 ${tag(items.length)}</h2>${map(items,p=>`<div class="item between"><div>${btn(esc(p.title),'doc',p.page_id)}<small>v${esc(p.version)} · ${esc(p.owner)} · ${esc(p.space)} · ${esc(p.scope)}</small></div><div class="row">${p.readonly?tag('样例'):btn('修订','revise',p.page_id,'secondary sm')+btn('撤回','withdraw',p.page_id,'danger sm')}</div></div>`)}`)+`<div class="space">${card('<h2>版本历史</h2>'+map(versions,p=>`<div class="item between"><div>${esc(p.title)} · v${esc(p.version)}<small>${time(p.updated_at)} · ${esc(p.page_id)}</small></div><div class="row">${btn('查看','version',p.page_id+'@'+p.version)}${p.readonly?'':btn('恢复为草稿','restore',p.page_id+'@'+p.version)}</div></div>`))}</div>`
}
async function historyPage(){
 const {audit}=await api('/admin/history')
 main.innerHTML=head('history','最近 300 条记录，支持按操作、请求 ID、应用或对象筛选。',btn('刷新','history','','secondary'))+card('<input id="auditFilter" placeholder="搜索审计记录"><div id="audit"></div>')
 function draw(){const q=$('#auditFilter').value.toLowerCase();$('#audit').innerHTML=map(audit.filter(a=>JSON.stringify(a).toLowerCase().includes(q)),a=>`<div class="item"><div class="between"><b>${esc(a.action)} · ${esc(a.object_id)}</b><small>${time(a.time)}</small></div><small>${esc(a.actor)}　${esc(a.note)}　${esc(a.request_id)}</small></div>`)||'暂无记录'}
 $('#auditFilter').oninput=draw;draw()
}
async function apiPage(){
 const tests=[['/knowledge/query',{query:question||'请输入检索问题',context:scope,include_graph:true}],['/ontology/objects'],[definitionPath||'/knowledge/pages'],['/process-instances'],['/ontology/actions'],['/agent-memory/query-references/'+lastRef],['/knowledge/search',labInput||{query:question,context:scope,mode:'answer',keyword:55,rerank:true}]]
 main.innerHTML=head('api','使用本机控制台身份发起真实请求。外部应用可使用独立的 Bearer 令牌。')+`<div class="cols equal">${card(`<h2>请求</h2><select class="listselect" id="preset">${map(['知识检索','对象列表',definitionPath?'流程定义':'知识页列表','实例列表','Action 描述','查询引用','调试检索'],(x,i)=>`<option value="${i}">${x}</option>`)}</select><label id="method"></label><input id="path"><textarea id="json" class="code space"></textarea><div class="actions">${btn('发送请求','send','','primary')}</div>`)}${card(`<div class="between"><h2 id="http">响应</h2>${btn('复制 JSON','copy')}</div><pre id="output">等待请求</pre>`)}</div>`
 $('#preset').onchange=()=>{const [path,data]=tests[$('#preset').value];$('#path').value=path;$('#method').textContent=(data?'POST':'GET')+' /api/v1';$('#json').hidden=!data;$('#json').value=JSON.stringify(data,null,2)||''}
 $('#preset').onchange()
}
const pages={spaces:spacesPage,...studioPages,...builderPages,search:searchPage,graph:graphPage,flow:flowPage,review:reviewPage,manage:managePage,history:historyPage,api:apiPage}
async function go(p){
 if(!authorizedPages.includes(p))p=currentSpace?'search':'spaces'
 page=p;epoch++;window.scrollTo(0,0)
 history.replaceState(null,'',location.pathname+(p==='search'?'':'#'+p))
 $('#rail').classList.remove('open');$('#crumb').textContent=names[p]
 $('#nav').innerHTML=map([['知识消费','search','graph','flow'],['知识生产','review','library'],['知识建模','ontology','openui','app'],['知识治理','manage','quality','usage','history'],['开发者','studio','api'],['平台管理','spaces']].map(([g,...keys])=>[g,...keys.filter(k=>authorizedPages.includes(k))]).filter(group=>group.length>1),([group,...keys])=>`<div class="group">${group}</div>`+map(keys,k=>btn(icon(k,19)+names[k],k,'',page===k?'active':'')))
 main.innerHTML='<div class="empty">读取中…</div>'
 await pages[p]()
}
async function act(a,v){
 if(Object.hasOwn(spaceActions,a))return spaceActions[a](v)
 if(Object.hasOwn(studioActions,a))return studioActions[a](v)
 if(Object.hasOwn(appActions,a))return appActions[a](v)
 if(a==='close')return modal.close()
 if(a==='menu')return $('#rail').classList.toggle('open')
 if(a==='filters')return $('#filters').hidden=!$('#filters').hidden
 if(a==='reset'){scope={};return go('search')}
 if(a==='query'){$('#q').value=v;return run()}
 if(a==='ev'||a==='draftEv'){
 const sid=a==='ev'&&page==='studio'?activeTrace?.hits.find(h=>h.evidence_id===v)?.space_id:null
 const e=await api((a==='ev'?'/knowledge/evidence/':'/admin/evidence/')+v,null,'GET',sid)
 return show('原文证据',`<b>${esc(e.source_id)}</b><p class="sub">${esc(e.locator)} · ${esc(e.source_version)}</p><hr>${e.corrected_from?tag('人工校对','green'):''}<p class="doc">${esc(e.excerpt)}</p><hr><small>${esc(e.content_hash)}</small>`)
 }
 if(a==='doc'||a==='version'){
 const p=await api((a==='doc'?'/knowledge/pages/':'/admin/versions/')+v)
 return show(p.title,`<small>v${esc(p.version)} · ${esc(p.owner)} · ${esc(p.space)} · ${esc(p.scope)}</small><hr><p class="doc">${esc(p.body)}</p><hr>${p.media&&canEdit()?btn('预览媒体','previewAsset',p.source_hash,'soft sm'):''} ${p.source_hash&&canEdit()?btn('下载原件','download',p.source_hash):''}<div class="scroll">${map(p.evidence_ids,id=>btn(esc(id),a==='doc'?'ev':'draftEv',id,'item block'))}</div>`)
 }
 if(a==='ref'){
 const r=await api('/agent-memory/query-references/'+v)
 return show('已保存的查询引用',`<b>${esc(v)}</b><p class="sub">仅当前应用可读 · 来源版本变更后失效</p><pre>${esc(JSON.stringify(r,null,2))}</pre>${btn('复制引用 ID','copyId',v,'primary')}`)
 }
 if(a==='copyId'){await navigator.clipboard.writeText(v);modal.close();return say('已复制')}
 if(a==='node'&&page==='studio'){
   const sid=activeTrace?.hits.find(h=>h.objects.includes(v))?.space_id||activeTrace?.relations.find(r=>[r.source_id,r.target_id].includes(v))?.space_id
   if(sid&&sid!==currentSpace.id){sessionStorage.setItem('knowhub.focus',v);return switchSpace(sid,'#graph')}
 }
 if(a==='node'){focusId=v;if(page==='graph'){window.scrollTo(0,0);return detail(v)}return go('graph')}
 if(a==='instance'){instanceId=v;return go('flow')}
 if(a==='step'){
 const n=flow.nodes.find(x=>(x.id||x.step_id)===v)||{}
 const current=v===inst.current_step_id
 const status=current?'当前节点':inst.visited_path.includes(v)?'已走过':'未经过'
 const options=choices(inst.current_step_id)
 const index=options.findIndex(o=>o.target===v)
 const canSelect=index>=0&&$('#event input[type=radio]:enabled')&&!$('#eventError:not([hidden])')
 return show(stepName(v),`<div class="meta">${tag(status)}${esc(v)}</div><p class="space">${esc(n.description)}</p>
   ${n.check_methods?`<p class="sub space">检查方法 · ${esc(n.check_methods.join('、'))}</p>`:''}
   ${map(n.evidence_ids,k=>btn('查看手册原文 ↗','ev',k))}<hr>
   ${v===flow.escalate_step_id?'请交由人工复核。':map(choices(v),o=>`<p class="between"><b>${esc(o.label)}</b><span>${esc(o.effect)}</span></p>`)}
   ${canSelect?btn('预选「'+esc(options[index].label)+'」','pick',index,'primary space'):''}
   ${btn(current?'返回当前步骤':'仅查看，返回流程图','close','','secondary space')}`)
 }
 if(a==='pick'){
   modal.close()
   if($('.wideChart'))$('[data-chart=wide]').click()
   const input=$('#event input[name=outcome][value="'+v+'"]')
   if(input){input.click();input.focus();input.scrollIntoView({block:'center'})}
   return
 }
 if(a==='create'){
 const ticket=epoch
 const r=await api('/process-instances',{process_id:flow.process_id,process_version:flow.version_id,context:{},idempotency_key:requestId()})
 if(ticket===epoch)return act('instance',r.instance_id)
 }
 if(a==='startProcess'){
   const [process_id,process_version]=v.split('|')
   const r=await api('/process-instances',{process_id,process_version,context:{},idempotency_key:requestId()})
   instanceId=r.instance_id
   return go('flow')
 }
 if(a==='draft')return reviewPage(v)
 if(a==='upload')return $('#upload').click()
 if(a==='download'||a==='retry'){
 const s=await api('/admin/source/'+v)
 if(a==='retry')return upload(s.source_name,s.raw,s.retry)
 const link=document.createElement('a');link.href='data:application/octet-stream;base64,'+s.raw;link.download=s.source_name;link.click();return
 }
 if(['publish','save','return'].includes(a))return save(a)
 if(a==='withdraw'){
 const note=prompt('撤回后将停止检索，历史引用会失效。请填写撤回原因')
 if(note?.trim()){await api('/admin/pages/'+v+'/withdraw',{note});await managePage()}return
 }
 if(a==='revise'||a==='restore'){
 const [id,version]=v.split('@')
 await api('/admin/pages/'+id+'/revise',{version,note:'管理员发起修订'})
 await go('review');return
 }
 if(a==='send'){
 const data=$('#json').hidden?null:JSON.parse($('#json').value)
 const path=$('#path').value
 if(!/^\/(knowledge|ontology|process-definitions|process-instances|agent-memory)\//.test(path)&&path!=='/process-instances')throw Error('请选择知识或流程接口')
 if(data&&!['/knowledge/query','/knowledge/search'].includes(path))throw Error('仅允许调用查询接口')
 const r=await fetch('/api/v1'+path,{method:data?'POST':'GET',headers:{...spaceHeader(),'Content-Type':'application/json'},body:data?JSON.stringify(data):undefined})
 $('#http').textContent='HTTP '+r.status
 $('#output').textContent=JSON.stringify(await r.json(),null,2);return
 }
 if(a==='copy'){await navigator.clipboard.writeText($('#output').textContent);return say('已复制')}
 if(Object.hasOwn(pages,a))return go(a)
}
document.addEventListener('click',async e=>{
 const b=e.target.closest('[data-do]')
 if(!b)return
 if(b.disabled)return
 if(b.tagName==='BUTTON')b.disabled=true
 try{await act(b.dataset.do,b.dataset.v)}catch(error){say(error.message)}finally{b.disabled=false}
})
document.addEventListener('keydown',e=>{const target=e.target.closest('.node');if(target&&['Enter',' '].includes(e.key)){e.preventDefault();target.dispatchEvent(new MouseEvent('click',{bubbles:true}))}})
$('#menu').innerHTML=icon('menu');$('#menu').dataset.do='menu'
boot().catch(e=>{main.innerHTML=card(esc(e.message)+' · 请刷新重试')})
