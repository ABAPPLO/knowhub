'use strict'
let account, currentSpace, fields=[], authorizedPages=[]
const roles={reader:'只读',editor:'编辑',publisher:'发布',admin:'平台管理员'}
const fieldKinds={text:'文本',number:'数字',enum:'枚举'}
const spaceHeader=()=>currentSpace?{'X-KnowHub-Space':currentSpace.id}:{}
const activeKey=()=> 'knowhub.space.'+account.actor
const canPublish=()=>account.admin||currentSpace?.role==='publisher'
const canEdit=()=>!currentSpace?.sample&&(canPublish()||currentSpace?.role==='editor')
const canObserve=()=>account.admin||currentSpace?.role==='publisher'||currentSpace?.role==='editor'
const filterInput=(f,v)=>{
 const value=esc(v)
 if(f.type==='enum')return `<select name="${f.key}"><option value="">不限</option>${map(f.options,x=>`<option ${x===v?'selected':''}>${esc(x)}</option>`)}</select>`
 return `<input name="${f.key}" ${f.type==='number'?'type="number" step="any"':''} placeholder="不限" value="${value}">`
}
const filters=data=>`<div class="filters">${map(fields,f=>`<label>${esc(f.label)}${filterInput(f,data[f.key])}</label>`)}</div>`
const readFilters=()=>Object.fromEntries(fields.map(f=>[f.key,document.querySelector('.filters [name="'+f.key+'"]')?.value.trim()]).filter(x=>x[1]))
const spaceChoices=()=>map(account.items,s=>`<option value="${s.id}" ${s.id===currentSpace?.id?'selected':''}>${esc(s.name)}</option>`)
function switchSpace(id,view=''){
 if(typeof view!=='string')view=''
 sessionStorage.setItem(activeKey(),id)
 history.replaceState(null,'',location.pathname+view)
 location.reload()
}
function login(){
 $('#nav').innerHTML=''
 $('#recent').hidden=true
 main.innerHTML=`<section class="welcome">${art}<h1>登录 KnowHub</h1><p>使用管理员分配的个人凭据访问已授权空间。</p>
 <form id="login"><label>个人凭据<input type="password" autocomplete="current-password" required></label>
 <button class="primary space">进入知识平台</button></form></section>`
 $('#login').onsubmit=async e=>{
   e.preventDefault()
   const r=await fetch('/api/v1/session',{method:'POST',headers:{Authorization:'Bearer '+$('#login input').value.trim(),'Content-Type':'application/json'},body:'{}'})
   if(r.ok)location.reload()
   else say('凭据无效，请使用个人凭据')
 }
}
async function boot(){
 try{account=await api('/spaces')}catch(e){if(e.status===401)return login();throw e}
 currentSpace=account.items.find(x=>x.id===sessionStorage.getItem(activeKey()))||account.items[0]
 fields=currentSpace?.fields||[]
 definitionPath=currentSpace?.definition_path
 const examples=currentSpace?.examples||[]
 focusId=sessionStorage.getItem('knowhub.focus')||''
 sessionStorage.removeItem('knowhub.focus')
 question=examples[0]||''
 $('.user').textContent=account.name
 $('.avatar').textContent=account.name[0]
 $('.rail-foot').innerHTML=`<div class="line"><i class="light"></i><b>${esc(roles[currentSpace?.role]||account.name)}</b></div><small>${account.shared?'共享服务':'本机模式'} · v0.2</small>`
 $('#recent').innerHTML=account.shared?'退出登录':'空间管理'
 $('#recent').dataset.do=account.shared?'signOut':'spaces'
 if(currentSpace){
   $('#switcher').innerHTML=spaceChoices()
   $('#switcher').hidden=false
   $('#switcher').onchange=e=>switchSpace(e.target.value)
 }
 authorizedPages=['spaces']
 if(currentSpace){
   authorizedPages.push('search','graph','ontology','openui','app','api')
   if(definitionPath)authorizedPages.push('flow')
   if(canEdit())authorizedPages.push('review','library')
   if(canPublish())authorizedPages.push('manage','history')
   if(account.admin)authorizedPages.push('studio','quality','usage')
 }
 const navigate=()=>go(location.hash.slice(1)||'search').catch(e=>say(e.message))
 window.addEventListener('hashchange',navigate)
 await navigate()
}
function addField(form){
 const div=document.createElement('div')
 div.className='schemaRow'
 div.innerHTML=`<input required maxlength="48" placeholder="字段名称" aria-label="字段名称">
 <input required pattern="[A-Za-z][A-Za-z0-9_]*" maxlength="40" aria-label="字段键" placeholder="英文键，如 version">
 <select aria-label="字段类型">${map(Object.keys(fieldKinds),k=>`<option value="${k}">${fieldKinds[k]}</option>`)}</select>
 <button type="button" aria-label="移除字段">✕</button>
 <input hidden placeholder="选项以逗号分隔" aria-label="枚举选项">`
 div.querySelector('button').onclick=()=>div.remove()
 div.querySelector('select').onchange=e=>{
   div.lastElementChild.hidden=e.target.value!=='enum'
   div.lastElementChild.required=!div.lastElementChild.hidden
 }
 form.querySelector('.schema').append(div)
 div.firstElementChild.focus()
}
function editSpace(create){
 show(create?'新建知识空间':'追加元数据字段',`<form id="spaceForm">
 ${create?'<label>空间名称<input id="newName" required maxlength="48" placeholder="如 研发资料"></label>':''}
 <p class="sub space">字段用于标注资料和筛选检索结果。英文键供外部应用调用，保存后固定。</p>
 <div class="schema"></div><div class="actions">${btn('＋ 添加字段','addField','','soft')}
 <button class="primary">${create?'创建并进入':'保存字段'}</button></div></form>`)
 const form=$('#spaceForm')
 if(!create)addField(form)
 form.onsubmit=async e=>{
   e.preventDefault()
   const added=Array.from(form.querySelectorAll('.schemaRow'),r=>{
     const [label,key,type,,options]=r.children
     return {label:label.value,key:key.value,type:type.value,options:options.value.split(/[,，]/)}
   })
   try{
     const result=create?await api('/spaces',{name:$('#newName').value,fields:added}):
       await api('/spaces/'+currentSpace.id,{fields:[...fields,...added]},'PUT')
     switchSpace(result.id)
   }catch(err){say(err.message)}
 }
}
let members=[]
function accessForm(id){
 const member=members.find(m=>m.id===id)
 show(member?'编辑空间授权':'创建访问身份',`<form id="accessForm">
 ${member?`<h3>${esc(member.name)}</h3>`:`<label>身份名称<input id="memberName" required maxlength="60"></label>
 <label>身份类型<select id="kind"><option value="user">用户</option><option value="application">应用 / 外部 Agent</option></select></label>`}
 <p class="sub space">只读可检索。编辑可导入、维护草稿和记录观察。发布可审核、发布和撤回。</p>
 ${map(account.items.filter(s=>!s.archive),s=>`<label class="between">${esc(s.name)}
 <select data-space="${s.id}"><option value="">无权限</option>${map(['reader','editor','publisher'],k=>`<option value="${k}" ${member?.grants[s.id]===k?'selected':''}>${roles[k]}</option>`)}</select></label>`)}
 <button class="primary space">保存授权</button></form>`)
 $('#accessForm').onsubmit=async e=>{
   e.preventDefault()
   const grants=Object.fromEntries(Array.from(document.querySelectorAll('[data-space]')).filter(el=>el.value).map(el=>[el.dataset.space,el.value]))
   try{
     const who=member?await api('/admin/identities/'+id,{grants},'PUT'):
       await api('/admin/identities',{grants,name:$('#memberName').value,kind:$('#kind').value})
     modal.close()
     if(who.token)show('访问凭据',`<p>请妥善保管，关闭后无法再次查看。</p><pre>${esc(who.token)}</pre>`)
     await spacesPage()
   }catch(err){say(err.message)}
 }
}
async function spacesPage(){
 const create=account.admin?btn('＋ 新建空间','newSpace','','primary'):''
 const sample=account.admin&&!account.items.some(s=>s.sample)?btn('安装偏焊样例','sample','','secondary'):''
 if(!currentSpace){
   main.innerHTML=`<section class="welcome">${art}<h1>${account.admin?'创建第一个知识空间':'暂无可访问空间'}</h1>
   <p>${account.admin?'从空白空间开始，按需要添加筛选字段、导入资料并邀请成员。也可以单独安装示例。':'请联系平台管理员分配空间权限。'}</p><div class="actions">${create}${sample}</div></section>`
   return
 }
 const s=currentSpace
 main.innerHTML=head('spaces','管理知识归属、检索字段与访问权限。',sample+create)+
 `<div class="cols"><div class="gap">${card(`<div class="between"><h2>${esc(s.name)}</h2>${tag(roles[s.role],'green')}</div>
 <small>空间 ID　${esc(s.id)}</small><hr>
 <div class="between"><h2>元数据字段 ${tag(fields.length)}</h2>${account.admin?btn('＋ 添加字段','moreFields'):''}</div>
 ${map(fields,f=>`<div class="between item"><div>${esc(f.label)}<small>${esc(f.key)}</small></div><div>${f.options?esc(f.options.join(' / ')):''} ${tag(fieldKinds[f.type])}</div></div>`)||'<p class="sub space">可直接导入文档，或添加字段用于精确筛选。</p>'}
 <div class="actions">${canEdit()?btn('导入资料','review','','primary'):''}${btn('进入检索','search','','secondary')}</div>`)}
 <div id="members"></div></div>${card(`<h2>我的空间 ${tag(account.items.length)}</h2>${map(account.items,x=>btn(esc(x.name)+`<small>${roles[x.role]} · ${x.fields.length} 个字段</small>`,'chooseSpace',x.id,'item block '+(s.id===x.id?'selected':'')))}`)}</div>`
 if(account.admin){
   members=(await api('/admin/identities')).items
   if($('#members'))$('#members').innerHTML=card(`<div class="between"><h2>用户与应用</h2>${btn('＋ 添加身份','identity')}</div>
    ${map(members,m=>`<div class="item between"><div>${esc(m.name)} <small>${m.kind==='user'?'用户':'应用'} · ${esc(m.id)}</small></div>${btn(roles[m.grants[s.id]]||'未授权','identity',m.id)}</div>`)||'<p class="sub space">为用户和外部应用分别分配授权。</p>'}`)
 }
}
const spaceActions={
 newSpace:()=>editSpace(true),moreFields:()=>editSpace(false),addField:()=>addField($('#spaceForm')),
 chooseSpace:switchSpace,identity:accessForm,
 sample:async()=>switchSpace((await api('/spaces/sample',{})).id),
 signOut:async()=>{await api('/session',null,'DELETE');sessionStorage.clear();history.replaceState(null,'',location.pathname);location.reload()}
}
