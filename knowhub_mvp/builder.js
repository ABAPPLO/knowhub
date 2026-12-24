'use strict'
let selectedAppId=''
let appBuilderContext=''
const typeLabel=t=>t?.label||t||''

async function ontologySchema(){
 return api('/ontology/model')
}

async function saveSchema(mutate){
 const catalog=await api('/admin/domain-packages')
 const modelPackage=JSON.parse(JSON.stringify(catalog.item||{version:'1.0.0'}))
 modelPackage.package_id=modelPackage.package_id||('ontology-'+currentSpace.id)
 modelPackage.name=modelPackage.name||(currentSpace.name+' 本体')
 modelPackage.description=modelPackage.description||'知识建模器维护的声明式本体。'
 const semver=/^(\d+)\.(\d+)\.(\d+)/.exec(modelPackage.version||'1.0.0')
 modelPackage.version=semver?`${semver[1]}.${semver[2]}.${Number(semver[3])+1}`:'1.0.0'
 modelPackage.object_types=modelPackage.object_types||[]
 modelPackage.relationship_types=modelPackage.relationship_types||[]
 mutate(modelPackage.object_types,modelPackage.relationship_types)
 await api('/admin/domain-packages',{package:modelPackage,expected_current_version:catalog.item?.version})
 return ontologySchema()
}

function propertyRows(properties=[]){
 return properties.map(p=>`
  <div class="builderRow" data-property>
   <input data-prop-id required pattern="[A-Za-z][A-Za-z0-9_]*" maxlength="40" value="${esc(p.id||'')}" placeholder="英文键">
   <input data-prop-label required maxlength="60" value="${esc(p.label||'')}" placeholder="属性名称">
   <select data-prop-type>${map(['string','text','number','boolean','enum'],x=>`<option value="${x}" ${p.type===x?'selected':''}>${{string:'文本',text:'长文本',number:'数字',boolean:'布尔',enum:'枚举'}[x]}</option>`)}</select>
   <label class="check"><input type="checkbox" data-prop-required ${p.required?'checked':''}>必填</label>
   <input data-prop-options value="${esc((p.options||[]).join(','))}" placeholder="枚举选项">
   <button type="button" class="icon" data-remove>✕</button>
  </div>`).join('')
}

function editObjectType(old){
 show(old?'编辑对象类型':'新建对象类型',`<form id="objectTypeForm" onsubmit="event.preventDefault()">
  <label>英文键<input id="typeId" required pattern="[A-Za-z][A-Za-z0-9_.-]*" maxlength="80" value="${esc(old?.id||'')}" ${old?'readonly':''} placeholder="Equipment"></label>
  <label>显示名称<input id="typeLabel" required maxlength="80" value="${esc(old?.label||'')}" placeholder="设备"></label>
  <label>建模说明<textarea id="typeDescription" class="short">${esc(old?.description||'')}</textarea></label>
  <div class="between"><h3>属性</h3>${btn('＋ 添加属性','addProperty','','soft')}</div>
  <div id="propertyRows">${propertyRows(old?.properties||[])}</div>
  <button class="primary space" type="button" data-save>保存对象类型</button></form>`)
 document.querySelectorAll('#objectTypeForm [data-remove]').forEach(b=>b.onclick=()=>b.closest('.builderRow').remove())
 $('#objectTypeForm').addEventListener('click',e=>{
   if(e.target.closest('[data-do=addProperty]')){
     $('#propertyRows').insertAdjacentHTML('beforeend',propertyRows([{}]) )
     $('#propertyRows [data-remove]').forEach(b=>b.onclick=()=>b.closest('.builderRow').remove())
   }
 })
 $('#objectTypeForm [data-save]').addEventListener('click',async e=>{
   e.preventDefault()
   const properties=Array.from($('#propertyRows').querySelectorAll('[data-property]'),row=>({
     id:row.querySelector('[data-prop-id]').value.trim(),
     label:row.querySelector('[data-prop-label]').value.trim(),
     type:row.querySelector('[data-prop-type]').value,
     required:row.querySelector('[data-prop-required]').checked,
     options:row.querySelector('[data-prop-options]').value.split(/[,，]/).map(x=>x.trim()).filter(Boolean)
   }))
   const item={id:$('#typeId').value.trim(),label:$('#typeLabel').value.trim(),description:$('#typeDescription').value.trim(),properties}
   try{
     await saveSchema(types=>{
       const index=types.findIndex(x=>x.id===item.id)
       if(index>=0)types[index]=item
       else types.push(item)
     })
     modal.close();say('对象类型已保存并映射到图谱 schema');await ontologyPage()
   }catch(err){say(err.message)}
 })
}

function editRelationType(old,objectTypes){
 show(old?'编辑关系类型':'新建关系类型',`<form id="relationTypeForm" onsubmit="event.preventDefault()">
  <label>英文键<input id="relationId" required pattern="[A-Za-z][A-Za-z0-9_.-]*" maxlength="80" value="${esc(old?.id||'')}" ${old?'readonly':''} placeholder="APPLIES_TO"></label>
  <label>显示名称<input id="relationLabel" required maxlength="80" value="${esc(old?.label||'')}" placeholder="适用于"></label>
  <label>起点对象类型<select id="sourceType">${map(objectTypes,t=>`<option value="${esc(t.id)}" ${old?.source_type===t.id?'selected':''}>${esc(t.label)}</option>`)}</select></label>
  <label>终点对象类型<select id="targetType">${map(objectTypes,t=>`<option value="${esc(t.id)}" ${old?.target_type===t.id?'selected':''}>${esc(t.label)}</option>`)}</select></label>
  <button class="primary space" type="button" data-save>保存关系类型</button></form>`)
 $('#relationTypeForm [data-save]').addEventListener('click',async e=>{
   e.preventDefault()
   const item={id:$('#relationId').value.trim(),label:$('#relationLabel').value.trim(),
     source_type:$('#sourceType').value,target_type:$('#targetType').value}
   try{
     await saveSchema((_,relations)=>{
       const index=relations.findIndex(x=>x.id===item.id)
       if(index>=0)relations[index]=item
       else relations.push(item)
     })
     modal.close();say('关系类型已保存');await ontologyPage()
   }catch(err){say(err.message)}
 })
}

async function editObject(old,preselected={}){
 const model=await ontologySchema(),pages=(await api('/knowledge/pages')).items
 if(!model.object_types.length)return say('请先创建对象类型')
 show(old?'编辑本体对象':'新建本体对象',`<form id="objectForm" onsubmit="event.preventDefault()">
  <label>对象类型<select id="objectType">${map(model.object_types,t=>`<option value="${esc(t.id)}" ${(old||preselected).object_type===t.id?'selected':''}>${esc(t.label)}</option>`)}</select></label>
  <label>名称<input id="objectName" required maxlength="180" value="${esc(old?.name||preselected.name||'')}" placeholder="如 CAM-X22"></label>
  <label>摘要<textarea id="objectSummary" class="short">${esc(old?.summary||preselected.summary||'')}</textarea></label>
  <label>状态<select id="objectStatus">${map(['candidate','confirmed','disputed'],x=>`<option value="${x}" ${(old?.status||preselected.status||'candidate')===x?'selected':''}>${state[x]}</option>`)}</select></label>
  <label>来源资料<select id="sourcePage"><option value="">不绑定资料</option>${map(pages,p=>`<option value="${esc(p.page_id)}" ${old?.source_page===p.page_id?'selected':''}>${esc(p.title)}</option>`)}</select></label>
  <label>证据 ID（可选，逗号分隔）<input id="objectEvidence" value="${esc((old?.evidence_ids||preselected.evidence_ids||[]).join(','))}"></label>
  <button class="primary space" type="button" data-save>保存并映射到图谱</button></form>`)
 $('#objectForm [data-save]').addEventListener('click',async e=>{
   e.preventDefault()
   const body={object_id:old?.object_id,object_type:$('#objectType').value,name:$('#objectName').value.trim(),
     summary:$('#objectSummary').value.trim(),status:$('#objectStatus').value,
     source_page:$('#sourcePage').value,properties:old?.properties||{}}
   const evidence=$('#objectEvidence').value.split(/[,，]/).map(x=>x.trim()).filter(Boolean)
   if(evidence.length)body.evidence_ids=evidence
   try{await api('/admin/ontology/objects',body);modal.close();say('对象已映射到知识图谱');await ontologyPage()}
   catch(err){say(err.message)}
 })
}

async function editRelation(old){
 const model=await ontologySchema(),objects=model.objects
 if(model.relationship_types.length&&!objects.length)return say('请先创建两个本体对象')
 show(old?'编辑关系':'新建图谱关系',`<form id="relationForm" onsubmit="event.preventDefault()">
  <label>关系类型<select id="relationKind">${map(model.relationship_types,k=>`<option value="${esc(k.id)}" ${old?.relation_type===k.id?'selected':''}>${esc(k.label)}</option>`)}</select></label>
  <label>起点对象<select id="relationSource">${map(objects,o=>`<option value="${esc(o.object_id)}" ${old?.source_id===o.object_id?'selected':''}>${esc(o.name)}</option>`)}</select></label>
  <label>终点对象<select id="relationTarget">${map(objects,o=>`<option value="${esc(o.object_id)}" ${old?.target_id===o.object_id?'selected':''}>${esc(o.name)}</option>`)}</select></label>
  <label>评审状态<select id="relationStatus">${map(['candidate','confirmed','disputed'],x=>`<option value="${x}" ${(old?.review_status||'candidate')===x?'selected':''}>${state[x]}</option>`)}</select></label>
  <label>证据 ID（逗号分隔）<input id="relationEvidence" value="${esc((old?.evidence_ids||[]).join(','))}"></label>
  <button class="primary space" type="button" data-save>保存关系</button></form>`)
 $('#relationForm [data-save]').addEventListener('click',async e=>{
   e.preventDefault()
   const body={relation_id:old?.relation_id,relation_type:$('#relationKind').value,source_id:$('#relationSource').value,
     target_id:$('#relationTarget').value,review_status:$('#relationStatus').value}
   const evidence=$('#relationEvidence').value.split(/[,，]/).map(x=>x.trim()).filter(Boolean)
   if(evidence.length)body.evidence_ids=evidence
   try{await api('/admin/ontology/relations',body);modal.close();say('关系已保存');await ontologyPage()}
   catch(err){say(err.message)}
 })
}

async function ontologyPage(){
 const ticket=epoch,[model,pagesResponse]=await Promise.all([ontologySchema(),api('/knowledge/pages')])
 const pages=pagesResponse.items
 if(ticket!==epoch)return
 const editable=canEdit()
 window.__ontologyModel=model
 const actions=editable?btn('＋ 对象类型','newObjectType','','primary')+btn('＋ 关系类型','newRelationType','','secondary'):''
 main.innerHTML=head('ontology','维护对象类型、关系类型，并把文档证据映射为图谱对象和关系。',actions)+
 `<div class="cols"><div class="gap">
   <section class="panel"><div class="between"><h2>对象类型 ${tag(model.object_types.length)}</h2>${editable?btn('从文档建图','docGraph','','soft'):''}</div>
    ${map(model.object_types,t=>`<div class="item between"><div><b>${esc(t.label)}</b><small>${esc(t.id)} · ${t.object_count||0} 个对象${t.properties.length?' · '+t.properties.length+' 个属性':''}</small></div>
      <div class="row">${editable?btn('编辑','editObjectType',t.id,'secondary sm'):''}</div></div>`)||'<div class="empty">先定义对象类型，再把文档证据映射为图谱节点。</div>'}</section>
   <section class="panel"><h2>关系类型 ${tag(model.relationship_types.length)}</h2>
    ${map(model.relationship_types,k=>`<div class="item between"><div><b>${esc(k.label)}</b><small>${esc(k.source_type||'*')} → ${esc(k.target_type||'*')} · ${k.relation_count||0} 条关系</small></div>
      <div class="row">${editable?btn('编辑','editRelationType',k.id,'secondary sm'):''}</div></div>`)||'<p class="sub">关系类型会把两个对象类型连接为图谱边。</p>'}</section>
   <section class="panel"><div class="between"><h2>文档图谱对象 ${tag(model.objects.length)}</h2>${btn('在知识图谱中查看','graph','','secondary')}</div>
    ${map(model.objects.slice(0,15),o=>`<div class="item between"><div><b>${esc(o.name)}</b><small>${esc(o.entity_type||o.object_type)} · ${state[o.status]}</small></div>${o.evidence_ids.length?btn('证据','ev',o.evidence_ids[0],'secondary sm'):''}</div>`)||'<p class="sub">还没有自定义图谱对象。</p>'}</section>
  </div>
  <div class="gap">
   ${card(`<div class="between"><h2>建模结果</h2>${btn('刷新','ontology','','secondary')}</div>
     <div class="kpiGrid"><div class="kpi"><b>${model.objects.length}</b><span>图谱对象</span></div><div class="kpi"><b>${model.relations.length}</b><span>图谱关系</span></div><div class="kpi"><b>${model.object_types.length}</b><span>类型</span></div></div>`)}
   ${card(`<h2>发布资料</h2>${map(pages.slice(0,8),p=>btn(esc(p.title),'doc',p.page_id,'item block'))||'<p class="sub">先导入并发布资料，再绑定证据。</p>'}${editable?'<hr>'+btn('新建图谱对象','newObject','','primary'):''}`)}
  </div></div>`
}

async function docGraph(){
 const model=await ontologySchema(),pages=(await api('/knowledge/pages')).items
 if(!model.object_types.length)return say('请先创建对象类型')
 if(!pages.length)return say('请先发布资料')
 show('从文档建图',`<div class="between"><h2>选择资料和证据</h2>${btn('关闭','close','','icon')}</div>
  <label>资料<select id="docSelect">${map(pages,p=>`<option value="${esc(p.page_id)}">${esc(p.title)}</option>`)}</select></label>
  <div id="docEvidence" class="space">读取中…</div><hr>
  <form id="graphObjectForm" onsubmit="event.preventDefault()"><label>对象类型<select id="docObjectType">${map(model.object_types,t=>`<option value="${esc(t.id)}">${esc(t.label)}</option>`)}</select></label>
   <label>名称<input id="docName" required maxlength="180"></label>
   <label>摘要<input id="docSummary" maxlength="1000"></label>
   <label>证据<select id="docEvidenceId"></select></label>
   <button class="primary space" type="button" data-save>创建图谱对象</button></form>
  <form id="graphRelationForm" class="space" onsubmit="event.preventDefault()"><h3>连接对象</h3>
   <label>关系类型<select id="docRelation">${map(model.relationship_types,k=>`<option value="${esc(k.id)}">${esc(k.label)}</option>`)}</select></label>
   <label>起点<select id="docSource">${map(model.objects,o=>`<option value="${esc(o.object_id)}">${esc(o.name)}</option>`)}</select></label>
   <label>终点<select id="docTarget">${map(model.objects,o=>`<option value="${esc(o.object_id)}">${esc(o.name)}</option>`)}</select></label>
   <label>证据<select id="docRelationEvidence"></select></label>
   <button class="secondary space" type="button" data-save>创建关系</button></form>`)
 async function loadDoc(){
   const page=await api('/knowledge/pages/'+$('#docSelect').value)
   const evidences=await Promise.all(page.evidence_ids.map(id=>api('/knowledge/evidence/'+id)))
   $('#docEvidence').innerHTML=map(evidences,e=>`<div class="item"><b>${esc(e.locator)}</b><p class="sub">${esc(e.excerpt.slice(0,180))}</p></div>`)||'<p class="sub">这份资料没有证据片段。</p>'
   $('#docEvidenceId').innerHTML=map(page.evidence_ids,id=>`<option value="${esc(id)}">${esc(id)}</option>`)
   $('#docRelationEvidence').innerHTML=$('#docEvidenceId').innerHTML
 }
 $('#docSelect').onchange=loadDoc;await loadDoc()
 $('#graphObjectForm [data-save]').addEventListener('click',async e=>{
   e.preventDefault()
   try{await api('/admin/ontology/objects',{object_type:$('#docObjectType').value,name:$('#docName').value,
     summary:$('#docSummary').value,status:'confirmed',source_page:$('#docSelect').value,
     evidence_ids:[$('#docEvidenceId').value]});modal.close();say('已创建并映射对象');await ontologyPage()}
   catch(err){say(err.message)}
  })
 $('#graphRelationForm [data-save]').addEventListener('click',async e=>{
   e.preventDefault()
   try{await api('/admin/ontology/relations',{relation_type:$('#docRelation').value,source_id:$('#docSource').value,
     target_id:$('#docTarget').value,review_status:'confirmed',evidence_ids:[$('#docRelationEvidence').value].filter(Boolean)});
     modal.close();say('已创建图谱关系');await ontologyPage()}
   catch(err){say(err.message)}
  })
}

const componentTypes={kpi:'指标',objects:'本体对象',graph:'知识图谱',documents:'资料列表',processes:'流程与实例',query:'知识问答',markdown:'说明文本'}
function componentRow(item={}){
 const row=document.createElement('div')
 row.className='builderCard';row.dataset.component=''
 row.innerHTML=`<div class="between"><b>组件</b><button type="button" class="icon" data-remove>✕</button></div>
  <div class="builderGrid">
   <label>类型<select data-c-type>${map(Object.entries(componentTypes),([k,v])=>`<option value="${k}" ${item.type===k?'selected':''}>${v}</option>`)}</select></label>
   <label>标题<input data-c-title required maxlength="80" value="${esc(item.title||'')}"></label>
   <label>宽度<input data-c-width type="number" min="3" max="12" value="${item.width||12}"></label>
   <label>数量<input data-c-limit type="number" min="1" max="50" value="${item.limit||8}"></label>
   <label data-object hidden>对象类型<input data-c-object maxlength="80" value="${esc(item.object_type||'')}" placeholder="留空显示全部"></label>
   <label data-relation hidden>关系类型<input data-c-relation maxlength="80" value="${esc(item.relation_type||'')}"></label>
   <label data-placeholder hidden>问题占位文本<input data-c-placeholder maxlength="120" value="${esc(item.placeholder||'')}"></label>
  </div>
  <label data-text hidden>说明文本<textarea data-c-markdown class="short">${esc(item.text||'')}</textarea></label>`
 row.querySelector('[data-remove]').onclick=()=>row.remove()
 row.querySelector('[data-c-type]').onchange=e=>{
   const kind=e.target.value
   row.querySelector('[data-object]').hidden=!['objects','graph'].includes(kind)
   row.querySelector('[data-relation]').hidden=kind!=='graph'
   row.querySelector('[data-placeholder]').hidden=kind!=='query'
   row.querySelector('[data-text]').hidden=kind!=='markdown'
 }
 return row
}

function appBuilder(old,after){
 appBuilderContext={old,after}
 show(old?'编辑 OpenUI 应用':'新建 OpenUI 应用',`<form id="appForm" onsubmit="event.preventDefault()">
  <div class="builderGrid"><label>应用名称<input id="appTitle" required maxlength="80" value="${esc(old?.title||'')}"></label>
   <label>英文标识<input id="appId" ${old?'readonly':''} required pattern="[A-Za-z][A-Za-z0-9_-]*" maxlength="80" value="${esc(old?.app_id||'')}" placeholder="field_quick_view"></label></div>
  <label>说明<input id="appDescription" maxlength="300" value="${esc(old?.description||'')}"></label>
  <div class="between space"><h3>组件</h3>${btn('＋ 添加组件','addComponent','','soft')}</div>
  <div id="appComponents"></div>
  <button class="primary space" type="button" data-do="saveApp">保存应用</button></form>`)
 const container=$('#appComponents')
 ;(old?.components||[{type:'kpi',title:'知识概览'},{type:'graph',title:'本体图谱'}]).forEach(item=>container.append(componentRow(item)))
 document.querySelectorAll('#appForm [data-remove]').forEach(b=>b.onclick=()=>b.closest('[data-component]').remove())
 $('#appForm').addEventListener('click',async e=>{
   if(e.target.closest('[data-do=addComponent]'))return $('#appComponents').append(componentRow())
 })
}

function appGraph(component,data){
 const graph=Array.isArray(data?.objects)?data:component
 const nodes=(graph.objects||[]).slice(0,24),ids=new Map(nodes.map((o,i)=>[o.object_id,i]))
 const size=520,cx=size/2,cy=size/2,r=Math.min(190,100+nodes.length*7)
 const pos=i=>[cx+Math.cos(i/Math.max(1,nodes.length)*Math.PI*2)*r,cy+Math.sin(i/Math.max(1,nodes.length)*Math.PI*2)*r]
 const lines=map((graph.relations||[]).filter(x=>ids.has(x.source_id)&&ids.has(x.target_id)),x=>{
   const [a,b]=[ids.get(x.source_id),ids.get(x.target_id)],[x1,y1]=pos(a),[x2,y2]=pos(b)
   return `<line x1="${x1}" y1="${y1}" x2="${x2}" y2="${y2}" class="${x.review_status==='confirmed'?'ok':'review'}"/>`
 })
 const cards=map(nodes,(o,i)=>{const [x,y]=pos(i);return `<g class="appNode" data-object="${esc(o.object_id)}" transform="translate(${x},${y})"><circle r="9"/><text y="-13">${esc(String(o.name).slice(0,10))}</text></g>`})
 return `<div class="appGraph"><svg viewBox="0 0 ${size} ${size}">${lines}${cards}</svg></div>`
}

function componentHTML(component,data){
 if(component.type==='kpi')return `<div class="kpiGrid">${map(component.metrics,m=>`<div class="kpi"><b>${m.value}</b><span>${esc(m.label)}</span></div>`)}</div>`
 if(component.type==='markdown')return `<p class="doc">${esc(component.text)}</p>`
 if(component.type==='objects')return map(component.items,o=>`<div class="item between"><div><button class="link" data-do="showAppObject" data-v="${esc(o.object_id)}">${esc(o.name)}</button><small>${esc(o.entity_type||o.object_type)} · ${state[o.status]}</small></div>${o.evidence_ids.length?btn('证据','ev',o.evidence_ids[0],'secondary sm'):''}</div>`)||'<p class="sub">没有匹配对象。</p>'
 if(component.type==='graph')return appGraph(component,data)
 if(component.type==='documents')return map(component.items,p=>`<div class="item">${btn(esc(p.title),'doc',p.page_id)}<small>${esc(p.scope||'')}</small></div>`)||'<p class="sub">暂无资料。</p>'
 if(component.type==='processes')return map(component.items,d=>`<div class="item"><b>${esc(d.title||d.process_id)}</b><small>${esc(d.version_id)}</small></div>`)||'<p class="sub">暂无流程。</p>'
 if(component.type==='query')return `<form class="query space" data-app-query><input aria-label="知识问答" placeholder="${esc(component.placeholder||'输入问题')}"><button class="primary">查询</button></form><div class="queryResult space"></div>`
 return ''
}

async function openUiAppPage(){
 if(!selectedAppId)selectedAppId=sessionStorage.getItem('knowhub.app')||''
 if(!selectedAppId)return openUiPage()
 const ticket=epoch,data=await api('/openui/apps/'+encodeURIComponent(selectedAppId)+'/data')
 if(ticket!==epoch)return
 const app=data.app
 main.innerHTML=head('app',app.description||'基于本体和知识图谱的内嵌应用。',btn('返回应用列表','openui','','secondary')+btn('复制嵌入代码','embedApp',app.app_id,'secondary'))+
  `<section class="panel"><div class="between"><h2>${esc(app.title)}</h2>${tag('v'+app.revision,'green')}</div>
   <div class="appGrid space">${map(data.components,c=>`<section class="appCard" style="grid-column:span ${Math.min(12,c.width)}"><h2>${esc(c.title)}</h2>${componentHTML(c,data)}</section>`)}</div></section>`
 document.querySelectorAll('[data-app-query]').forEach(form=>{
   form.onsubmit=async e=>{
     e.preventDefault();const box=form.parentNode.querySelector('.queryResult')
     box.innerHTML='<p class="sub">正在查询…</p>'
     try{const r=await api('/knowledge/query',{query:form.querySelector('input').value.trim(),include_graph:true});
       box.innerHTML=`<div class="callout"><b>${state[r.result_status]}</b>${esc(r.answer||'')}</div>${map(r.evidence,x=>btn('证据 ↗','ev',x.evidence_id,'secondary sm'))}`
     }catch(err){box.textContent=err.message}
   }
 })
 document.querySelectorAll('.appNode').forEach(n=>n.onclick=()=>act('showAppObject',n.dataset.object))
}

async function showAppObject(id){
 const model=await ontologySchema(),o=model.objects.find(x=>x.object_id===id)
 if(!o)return say('对象不存在')
 const relations=model.relations.filter(x=>[x.source_id,x.target_id].includes(id))
 show(o.name,`<div class="meta">${tag(o.entity_type||o.object_type)}${badge(o.status)}</div><p>${esc(o.summary)}</p>
  ${Object.keys(o.properties||{}).length?'<hr>'+map(o.properties,(v,k)=>`<div class="between"><b>${esc(k)}</b><span>${esc(v)}</span></div>`):''}
  <hr><h2>关系 ${relations.length}</h2>${map(relations,r=>{const other=model.objects.find(x=>x.object_id===(r.source_id===id?r.target_id:r.source_id));return `<div class="item">${esc(other?.name||r.source_id)} · ${esc(r.relation_type)}</div>`})||'<p class="sub">暂无关系。</p>'}
  <div class="actions">${map(o.evidence_ids,x=>btn('证据 ↗','ev',x,'secondary'))}</div>`)
}

async function openUiPage(){
 const ticket=epoch,apps=(await api('/openui/apps')).items
 if(ticket!==epoch)return
 const editable=canEdit()
 main.innerHTML=head('openui','选择本体对象、图谱、资料、流程和问答组件，组合为可嵌入应用。',editable?btn('＋ 新建应用','newApp','','primary'):'')+
 (apps.length?`<div class="appList">${map(apps,a=>`<section class="panel"><div class="between"><h2>${esc(a.title)}</h2>${tag('v'+a.revision,'green')}</div>
   <p class="sub">${esc(a.description||'')}</p><small>${esc(a.app_id)} · ${a.components.length} 个组件</small>
   <div class="actions">${btn('打开','viewApp',a.app_id,'primary')}${editable?btn('编辑','editApp',a.app_id,'secondary'):''}</div></section>`)}</div>`:
  card(`<div class="empty"><h3>还没有内嵌应用</h3><p>从组件库创建一个应用，绑定本体对象和图谱。</p>${editable?btn('创建第一个应用','newApp','','primary'):''}</div>`))
}

window.builderPages={ontology:ontologyPage,openui:openUiPage,app:openUiAppPage}
window.appActions={
 newObjectType:()=>editObjectType(),
 editObjectType:id=>{const m=window.__ontologyModel;const t=m?.object_types.find(x=>x.id===id);if(t)editObjectType(t)},
 newRelationType:async()=>{const m=await ontologySchema();editRelationType(null,m.object_types)},
 editRelationType:async id=>{const m=await ontologySchema();editRelationType(m.relationship_types.find(x=>x.id===id),m.object_types)},
 newObject:()=>editObject(),
 docGraph,
 newApp:async()=>appBuilder(null,async()=>go('openui')),
 saveApp:async()=>{
   const {old,after}=appBuilderContext||{}
   const components=Array.from($('#appComponents').querySelectorAll('[data-component]'),row=>({
     id:'c'+Array.from(row.parentNode.children).indexOf(row),
     type:row.querySelector('[data-c-type]').value,title:row.querySelector('[data-c-title]').value,
     width:Number(row.querySelector('[data-c-width]').value),limit:Number(row.querySelector('[data-c-limit]').value),
     object_type:row.querySelector('[data-c-object]').value,relation_type:row.querySelector('[data-c-relation]').value,
     placeholder:row.querySelector('[data-c-placeholder]').value,text:row.querySelector('[data-c-markdown]').value
   }))
   const body={app_id:$('#appId').value,revision:old?.revision,title:$('#appTitle').value,description:$('#appDescription').value,components}
   const saved=await api('/admin/openui/apps',body)
   modal.close();say('应用已保存');await after(saved)
 },
 editApp:async id=>{const app=await api('/openui/apps/'+encodeURIComponent(id));appBuilder(app,async()=>go('openui'))},
 viewApp:id=>{selectedAppId=id;return go('app')},
 embedApp:id=>show('嵌入代码',`<p class="sub">将代码粘贴到门户、MES 工作台或内部页面。</p><pre>&lt;iframe src="${esc(location.origin+location.pathname)}#app" width="100%" height="720" style="border:0;border-radius:12px"&gt;&lt;/iframe&gt;&lt;script&gt;sessionStorage.setItem('knowhub.app','${esc(id)}')&lt;/script&gt;</pre>${btn('复制','copyEmbed',id,'primary')}`),
 copyEmbed:id=>{const app_id=id||selectedAppId;navigator.clipboard.writeText(`<iframe src="${location.origin+location.pathname}#app" width="100%" height="720" style="border:0;border-radius:12px"></iframe><script>sessionStorage.setItem('knowhub.app','${app_id}')</script>`);modal.close();say('已复制')},
 showAppObject
}
