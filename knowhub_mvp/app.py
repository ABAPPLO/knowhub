"""KnowHub single-space local edition. Run with python knowhub_mvp/app.py."""
import base64
import json
import os
import re
import secrets
import sqlite3
import traceback
from datetime import datetime, timezone, timedelta
from decimal import Decimal
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit
import yaml
from content import extract, digest, retrieve
from common import now, new, dump, Problem, require, text, exists, fingerprint
import studio
import assets

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = Path(os.getenv('KNOWHUB_DB', ROOT / 'knowhub_mvp/data/knowhub.sqlite3'))
API = '/api/v1'
SAMPLE = 'NC-WT-02'


def check_time(t):
    try:
        require(datetime.fromisoformat(text(t).replace('Z','+00:00')).tzinfo is not None)
    except ValueError:
        raise Problem(422,'invalid_time','时间须为带时区的 ISO 8601 格式')


class Store:
    def __init__(self,path):
        self.sql = sqlite3.connect(path,timeout=15,check_same_thread=False)
        self.actor = 'system'
        self.rid = new('req')
        self.sql.execute('BEGIN IMMEDIATE')

    def get(self,b,k):
        row = self.sql.execute('SELECT value FROM items WHERE bucket=? AND id=?',(b,k)).fetchone()
        return json.loads(row[0]) if row else None

    def put(self,b,k,obj):
        self.sql.execute('INSERT OR REPLACE INTO items VALUES(?,?,?)',(b,k,dump(obj)))

    def drop(self,b,k):
        self.sql.execute('DELETE FROM items WHERE bucket=? AND id=?',(b,k))

    def items(self,b):
        return {k:json.loads(v) for k,v in self.sql.execute('SELECT id,value FROM items WHERE bucket=? ORDER BY rowid DESC',(b,))}

    def audit(self,action,oid='',note=''):
        self.sql.execute('INSERT INTO history VALUES(?,?,?,?,?,?)',(now(),self.actor,action,oid,note,self.rid))

    @property
    def flow(self):
        return self.get('config','flow')

    @property
    def actions(self):
        return self.get('config','actions')

    def relation(self,src,kind,dst,eids,status='confirmed'):
        key = 'rel-'+fingerprint([src,kind,dst])[-16:]
        self.put('rel',key,dict(relation_id=key,source_id=src,target_id=dst,relation_type=kind,
                                evidence_ids=eids,review_status=status,production_eligible=False))

    def seed(self):
        self.sql.execute('CREATE TABLE IF NOT EXISTS items(bucket TEXT,id TEXT,value TEXT,PRIMARY KEY(bucket,id))')
        self.sql.execute('CREATE TABLE IF NOT EXISTS history(stamp TEXT,actor TEXT,action TEXT,object_id TEXT,note TEXT,request_id TEXT)')
        if self.flow:
            return
        y = yaml.safe_load((ROOT/'KnowHub-NC-WT-02对象映射.yaml').read_text(encoding='utf-8-sig'))
        flow = dict(y['ProcessDefinition'],nodes=y['ProcessStep'],edges=y['TRANSITIONS_TO'],
                    hit_bindings={s['step_id']:s['on_hit'] for s in y['ProcessStep'] if 'on_hit' in s},
                    title=y['Procedure']['title'],production_eligible=False)
        self.put('config','flow',flow)
        self.put('config','actions',y['ActionDescriptor'])
        version = flow['version_id']
        for e in y['Evidence']:
            self.put('ev',e['evidence_id'],dict(e,page_id=SAMPLE,source_version=version,visibility_scope='sandbox',production_eligible=False))
        first = y['Evidence'][0]
        ids = [first['evidence_id']]
        filters = dict(factory_id='F-DEMO',line_id='L-DEMO',equipment_id='eq-demo-01',alarm_code='WELD-DEMO')
        page = dict(page_id=SAMPLE,version='1.0.0',title=flow['title'],body=first['excerpt'],scope='F-DEMO / EQ-DEMO-01',
                    aliases=y['Procedure']['triggers'],filters=filters,owner='制造工艺组',updated_at=now(),page_type='procedure',
                    evidence_ids=[e['evidence_id'] for e in y['Evidence']],status='published',production_eligible=False)
        self.put('live',SAMPLE,page)
        self.put('versions',version,page)

        def obj(oid,kind,name,summary,eids,status='confirmed'):
            self.put('obj',oid,dict(object_id=oid,object_type=kind,name=name,summary=summary,evidence_ids=eids,status=status,
                                    version_id=version,scope=filters,production_eligible=False))

        obj(SAMPLE,'Procedure',flow['title'],page['body'],ids)
        obj(version,'ProcedureVersion','偏焊手册 · v1.0.0',page['body'],ids)
        obj(flow['process_id'],'ProcessDefinition','偏焊排查流程',page['body'],ids)
        obj('eq-demo-01','Equipment','焊接设备 EQ-DEMO-01','隔离空间合成设备',[])
        self.relation(version,'APPLIES_TO','eq-demo-01',[],'candidate')
        for kind in ('FaultMode','Symptom','RootCause'):
            for x in y[kind]:
                obj(x['id'],kind,x['name'],x.get('description') or self.get('ev',x['evidence_ids'][0])['excerpt'],x['evidence_ids'],
                    'candidate' if kind=='RootCause' else 'confirmed')
                if kind=='FaultMode':
                    self.relation(SAMPLE,'DESCRIBES',x['id'],x['evidence_ids'])
        for x in flow['nodes']:
            obj(x['step_id'],'ProcessStep',x['title'],x['description'],x['evidence_ids'])
            if x.get('lane_id'):
                self.relation('sym-'+x['lane_id'],'CHECKED_BY',x['step_id'],x['evidence_ids'])
        rule = y['DecisionRule'][0]
        obj(rule['rule_id'],'DecisionRule',rule['name'],'两条原文在 0.5 mm 处重叠，待人工核实。',rule['evidence_ids'],'disputed')
        for r in y['relations']:
            self.relation(r['source'],r['relation'],r['target'],r['source_evidence_ids'],
                          {'MAY_HAVE_ROOT_CAUSE':'candidate','USES_RULE':'disputed'}.get(r['relation'],'confirmed'))
        self.put('draft','draft-review',dict(page,page_id='draft-review',title='偏焊排查 · 现场核对要点',
            body='记录设备、告警与异常现象。根据焊缝偏移或巴片偏移选择排查分支。',status='in_review',
            page_type='document',version='0.1-draft',evidence_ids=ids,links=['NC-WT-02'],revision=1))
        self.put('alarm','alarm-demo-01',dict(alarm_id='alarm-demo-01',source_system='monitoring-demo',source_event_id='demo-01',
            event_time=now(),received_at=now(),ingest_status='accepted',production_eligible=False,**filters))
        inst = initial(flow,dict(filters,alarm_event_id='alarm-demo-01'),'pi-demo-01')
        self.put('instance',inst['instance_id'],inst)
        for i,op in enumerate([None,'opt_group_A','opt_A1',None],1):
            event = dict(event_id='seed-'+str(i),source_system='knowhub-local-ui',event_time=now(),expected_state_version=i,
                         idempotency_key='seed-'+str(i),step_id=inst['current_step_id'],payload=dict(outcome='select',option_id=op) if op else dict(outcome='pass'))
            advance(self,inst,event)
        self.audit('初始化样例',SAMPLE)

    def neighbors(self,oid,q):
        exists(self.get('obj',oid))
        depth = q.get('depth',['1'])[0]
        require(depth in ('1','2'),'只支持一至两层关系')
        kind = q.get('relation_type',[None])[0]
        records,seen,frontier = [],set(),{oid}
        relations = self.items('rel').values()
        for level in range(1,int(depth)+1):
            following = set()
            for r in relations:
                if r['relation_id'] in seen or (kind and kind!=r['relation_type']):
                    continue
                a,b = r['source_id'],r['target_id']
                if a not in frontier and b not in frontier:
                    continue
                target = b if a in frontier else a
                other = self.get('obj',target)
                if other:
                    seen.add(r['relation_id'])
                    following.add(target)
                    records.append(dict(r,object=other,level=level,direction='outgoing' if target==b else 'incoming'))
            frontier = following
        return dict(object_id=oid,neighbors=records,depth=int(depth),production_eligible=False)


def initial(flow,ctx,iid):
    return dict(instance_id=iid,process_id=flow['process_id'],process_version=flow['version_id'],state_version=1,
                current_step_id=flow['entry_step_id'],visited_path=[flow['entry_step_id']],context=ctx,status='in_progress',
                updated_at=now(),pending_rule_id=None,production_eligible=False)


def advance(db,inst,d):
    flow = db.flow
    cur = inst['current_step_id']
    iid = inst['instance_id']
    require(type(d.get('expected_state_version')) is int and d['expected_state_version']==inst['state_version'],
            '状态已变更，请刷新实例','state_conflict',409,current_state_version=inst['state_version'])
    payload = d.get('payload')
    require(isinstance(payload,dict) and d.get('step_id')==cur and inst['status'] in ('in_progress','awaiting_input'),
            '步骤不匹配或流程已停止','invalid_transition')
    op = payload.get('outcome')
    if inst['pending_rule_id']:
        val = payload.get('gap_mm')
        require(op=='measurement' and payload.get('unit')=='mm' and isinstance(val,str) and re.fullmatch(r'\d{1,8}(\.\d{1,8})?',val),
                '请记录有效的毫米测量值','invalid_transition')
        inst['status']='awaiting_human_review'
        inst['blocked_reason']='rule_conflict' if Decimal(val)==Decimal('0.5') else 'human_signoff_required'
        inst['evidence_ids']=db.get('obj','gap_rework')['evidence_ids']
    elif op=='uncertain':
        inst['status']='awaiting_input'
    elif op=='hit' and cur in flow['hit_bindings']:
        binding = flow['hit_bindings'][cur]
        inst.update(status='awaiting_input',pending_rule_id=binding['rule_id'],candidate_cause_ids=[binding['candidate_id']])
    else:
        edge = next((e for e in flow['edges'] if e['source']==cur and e['outcome']==op and e.get('option_id')==payload.get('option_id')),None)
        require(edge,'当前节点不接受该结果','invalid_transition')
        target = edge['target']
        inst.update(current_step_id=target,status='awaiting_human_review' if target==flow['escalate_step_id'] else 'in_progress')
        inst['visited_path'].append(target)
    inst.update(state_version=inst['state_version']+1,updated_at=now())
    event = {k:d[k] for k in ('event_id','idempotency_key','step_id','source_system','event_time','payload','expected_state_version')}
    event.update(instance_id=iid,received_at=inst['updated_at'],status=inst['status'],state_version=inst['state_version'],current_step_id=inst['current_step_id'])
    db.put('instance',iid,inst)
    db.put('event',event['event_id'],event)
    db.audit('流程观察',iid,cur+' → '+inst['current_step_id'])
    return inst


def replay(db,key,d,create):
    key = fingerprint([db.actor,key,text(d.get('idempotency_key'))])
    old = db.get('receipt',key)
    if old:
        require(old['hash']==fingerprint(d),'同一幂等键对应不同内容','idempotency_conflict',409)
        return 200,dict(old['result'],duplicate=True)
    status,result = create()
    db.put('receipt',key,dict(hash=fingerprint(d),result=result))
    return status,result


def intake(db,d):
    name = text(d.get('source_name'))
    if 'base64' in d:
        raw = base64.b64decode(text(d['base64'],8_000_000),validate=True)
    else:
        raw = text(d.get('text'),200000).encode()
    require(0<len(raw)<=5*1024*1024,'文件需在 5 MB 以内')
    sid = digest(raw)
    if assets.media_type(name):
        sid=fingerprint([sid,d.get('caption',''),bool(d.get('transcribe'))])
    source = db.get('source',sid)
    if source and not source.get('error'):
        return 200,dict(page_id=source['page_id'],duplicate=True,title=source['source_name'])
    pid = source['page_id'] if source else new('doc')
    source = dict(source_name=name,page_id=pid,raw=base64.b64encode(raw).decode(),updated_at=now(),source_id=sid)
    media=assets.media_type(name)
    if media:
        db.sql.commit()
    try:
        if media:
            title,body,chunks,info = assets.describe(name,raw,d)
            source.update(info)
        else:
            title,body,chunks = extract(name,raw)
    except Exception as exc:
        msg = str(exc) if type(exc)==ValueError else '解析失败，请检查编码、格式及文件完整性'
        source['error']=msg
    if media:
        db.sql.execute('BEGIN IMMEDIATE')
        existing=db.get('source',sid)
        if existing and not existing.get('error'):
            return 200,dict(page_id=existing['page_id'],duplicate=True,title=existing['source_name'])
    if 'error' in source:
        if media:
            source['retry']={k:d[k] for k in ('caption','space','transcribe') if k in d}
        db.put('source',sid,source)
        db.audit('解析失败',pid,msg)
        return 422,dict(error='parse_failed',message=msg,page_id=pid)
    db.put('source',sid,source)
    eids = []
    for loc,excerpt in chunks:
        eid = new('ev')
        db.put('ev',eid,dict(evidence_id=eid,page_id=pid,source_id=name,source_version=sid[7:19],locator=loc,
                             excerpt=excerpt,content_hash=digest(excerpt.encode()),visibility_scope='sandbox',production_eligible=False))
        eids.append(eid)
    links = [oid for oid,o in db.items('obj').items() if o['status']=='confirmed' and
             any(token.lower() in body.lower() for token in (o['name'],oid))][:8]
    page = dict(page_id=pid,title=title,body=body,page_type='document',owner='知识管理组',status='draft',
                version='0.1-draft',filters={},scope='演示空间',evidence_ids=eids,source_name=name,source_hash=sid,
                updated_at=now(),production_eligible=False,links=links,revision=1)
    if source.get('media'):
        page.update(media=source['media'],page_type=source['media'])
    page['space']=text(d.get('space','综合资料'),48)
    db.put('draft',pid,page)
    db.audit('导入资料',pid,name)
    return 201,page


def unlink(db,pid):
    db.drop('obj',pid)
    for k,r in db.items('rel').items():
        if pid in (r['source_id'],r['target_id']):
            db.drop('rel',k)


def manage(db,method,path,d):
    if method=='GET':
        if path=='/admin/reviews':
            return 200,dict(items=list(db.items('draft').values()),failed=[{k:v for k,v in s.items() if k!='raw'}
                             for s in db.items('source').values() if s.get('error')])
        if path=='/admin/history':
            rows = db.sql.execute('SELECT * FROM history ORDER BY rowid DESC LIMIT 300')
            return 200,dict(audit=[dict(zip(('time','actor','action','object_id','note','request_id'),row)) for row in rows],
                            versions=[{k:p[k] for k in ('page_id','title','updated_at','version','owner')} for p in db.items('versions').values()])
        if path.startswith('/admin/pages/'):
            key=unquote(path.split('/')[-1])
            return 200,exists(db.get('draft',key))
        if path.startswith('/admin/source/'):
            return 200,exists(db.get('source',path.split('/')[-1]))
        if path.startswith('/admin/versions/'):
            return 200,exists(db.get('versions',path.split('/')[-1]))
        if path.startswith('/admin/evidence/'):
            return 200,exists(db.get('ev',path.split('/')[-1]))
    if method=='POST' and path=='/admin/import':
        return intake(db,d)
    match = re.fullmatch('/admin/pages/([^/]+)(?:/(publish|return|withdraw|revise))?',path)
    require(match,'管理接口不存在','not_found',404)
    pid,act = match.groups()
    require(pid!=SAMPLE,'内置流程样例只读','protected',409)
    require(method==('POST' if act else 'PUT'))
    note = text(d.get('note','人工核实'),500)
    live = db.get('live',pid)
    draft = db.get('draft',pid)
    if act=='withdraw':
        exists(live)
        assets.invalidate(db,pid)
        db.drop('live',pid)
        unlink(db,pid)
        db.audit('撤回',pid,note)
        return 200,dict(status='withdrawn')
    if act=='revise':
        require(not draft,'已有草稿，请先完成审核','draft_exists',409)
        parent = exists(db.get('versions',pid+'@'+text(d['version'])) if 'version' in d else live)
        draft = dict(parent,status='draft',revision=1,updated_at=now())
        db.put('draft',pid,draft)
        db.audit('创建修订',pid,parent['version']+' '+note)
        return 201,draft
    require(draft,'草稿不存在或已发布','no_draft',409)
    require(d.get('revision',draft['revision'])==draft['revision'],'草稿已变更，请刷新','state_conflict',409)
    draft.update(updated_at=now(),revision=draft['revision']+1)
    if act=='publish':
        require(draft['evidence_ids'] and all(db.get('ev',e) for e in draft['evidence_ids']),'请核实证据')
        require(all(db.get('obj',oid) for oid in draft['links']),'关联对象已撤回，请更新关联')
        if live:
            for oid in draft['links']:
                linked=db.get('obj',oid)
                owner=linked.get('source_page',oid)
                require(owner!=pid and pid not in (db.get('live',owner) or {}).get('parents',{}),
                        '请移除依赖本资料的专题或对象关联，再重新发布')
        assets.validate_sources(db,draft)
        if live:
            assets.invalidate(db,pid)
        num = 1+sum(v['page_id']==pid for v in db.items('versions').values())
        draft.update(status='published',version=f'{num}.0.0',reviewer=db.actor)
        draft.pop('return_note',None)
        db.put('versions',pid+'@'+draft['version'],draft)
        db.put('live',pid,draft)
        db.drop('draft',pid)
        db.put('obj',pid,dict(object_id=pid,object_type='Document',name=draft['title'],summary=draft['body'][:250],
             evidence_ids=draft['evidence_ids'],status='confirmed',scope=draft['filters'],version_id=pid+'@'+draft['version'],production_eligible=False))
        for k,r in db.items('rel').items():
            if r['source_id']==pid:
                db.drop('rel',k)
        for oid in draft['links']:
            obj = db.get('obj',oid)
            eid = next((e for e in draft['evidence_ids'] if any(w.lower() in db.get('ev',e)['excerpt'].lower() for w in (oid,obj['name']))),draft['evidence_ids'][0])
            db.relation(pid,'REFERENCES',oid,[eid])
        assets.publish_entities(db,draft)
        db.audit('发布',pid,draft['version']+' '+note)
    else:
        if act=='return':
            draft.update(status='draft',return_note=note)
            db.audit('退回',pid,note)
        else:
            old_body=draft['body']
            for field,limit in [('title',200),('body',200000),('owner',100)]:
                draft[field]=text(d.get(field,draft[field]),limit)
            draft['space']=text(d.get('space',draft.get('space','综合资料')),48)
            if 'entities' in d:
                draft['entities']=assets.accept_entities(db,draft,d['entities'])
            if draft.get('media') and draft['body']!=old_body:
                selected={(e['kind'],e['name']) for e in draft.get('entities',[])}
                assets.revise_captions(db,draft,draft['body'])
                draft['entities']=[e for e in assets.proposals(db,draft) if (e['kind'],e['name']) in selected]
            filters = d.get('filters',draft['filters'])
            require(isinstance(filters,dict) and set(filters)<=set(['factory_id','line_id','equipment_id','alarm_code']))
            draft['filters']={k:text(v,100) for k,v in filters.items() if v}
            draft['scope']=' / '.join(draft['filters'].values()) or '演示空间'
            links = d.get('links',draft['links'])
            require(isinstance(links,list) and len(links)<=30 and all(isinstance(s,str) and s!=pid and db.get('obj',s) for s in links))
            draft.update(links=links,aliases_text=str(d.get('aliases_text',draft.get('aliases_text','')))[:300],status='in_review')
            db.audit('保存草稿',pid)
        db.put('draft',pid,draft)
    return 200,draft


def save_ref(db,d):
    rid = new('qr')
    obj = d.get('object_ids',[])
    ev = d.get('evidence_ids',[])
    require(isinstance(obj,list) and isinstance(ev,list) and len(obj)+len(ev)<500)
    versions = {text(k):exists(db.get('obj',k))['version_id'] for k in obj}
    for eid in ev:
        page = exists(db.get('live',exists(db.get('ev',text(eid)))['page_id']))
        require(eid in page['evidence_ids'],'依据已更新或尚未发布','not_found',404)
        versions[page['page_id']]=page['page_id']+'@'+page['version']
    ctx = d.get('context',{})
    require(isinstance(ctx,dict))
    ref = dict(reference_id=rid,object_ids=obj,evidence_ids=ev,version_id=d.get('version_id'),versions=versions,
               context={k:text(v) for k,v in ctx.items() if k in ('equipment_id','factory_id','line_id','alarm_event_id','alarm_code') and v},
               result_status=text(d.get('result_status','answered')),actor=db.actor,created_at=now(),production_eligible=False)
    db.put('ref',rid,ref)
    return ref


def route(db,m,path,d,q):
    get = m=='GET'
    post = m=='POST'
    if path.startswith('/admin/'):
        require(db.actor=='console','仅限本机知识管理员','not_authorized',403)
        if path.startswith('/admin/studio/'):
            return studio.manage(db,m,path.removeprefix('/admin/studio/'),d,save_ref)
        if path.startswith('/admin/assets/'):
            return assets.manage(db,m,path.removeprefix('/admin/assets/'),d)
        return manage(db,m,path,d)
    if path=='/knowledge/search' and post:
        return 200,studio.run(db,d,save_ref)
    if path=='/knowledge/query' and post:
        text(d.get('query'),1000)
        require(isinstance(d.get('context',{}),dict))
        result = retrieve(db,d)
        ref = save_ref(db,dict(object_ids=[result['object_id']] if result.get('object_id') else [],
                       evidence_ids=[e['evidence_id'] for e in result['evidence']],version_id=result.get('version_id'),
                       context=d.get('context',{}),result_status=result['result_status']))
        result['query_reference_id']=ref['reference_id']
        studio.log_standard(db,d,result)
        db.audit('知识检索',ref['reference_id'],result['result_status'])
        return 200,result
    if path=='/knowledge/pages' and get:
        return 200,dict(items=[{k:v for k,v in p.items() if k not in ('body','evidence_ids')} for p in db.items('live').values()])
    if path.startswith('/knowledge/pages/') and get:
        return 200,exists(db.get('live',path.split('/')[-1]))
    if path.startswith('/knowledge/evidence/') and get:
        e = exists(db.get('ev',path.split('/')[-1]))
        p=exists(db.get('live',e['page_id']))
        require(e['evidence_id'] in p['evidence_ids'],'依据已更新或尚未发布','not_found',404)
        return 200,e
    if path=='/ontology/objects' and get:
        return 200,dict(items=list(db.items('obj').values()),relations=list(db.items('rel').values()))
    if path=='/ontology/actions' and get:
        return 200,dict(items=db.actions,execution_mode='description_only')
    match = re.fullmatch('/ontology/objects/([^/]+)(/neighbors)?',path)
    if match and get:
        oid = match[1]
        return 200,db.neighbors(oid,q) if match[2] else exists(db.get('obj',oid))
    if path=='/agent-memory/query-references' and post:
        ref = save_ref(db,d)
        db.audit('保存引用',ref['reference_id'])
        return 201,ref
    if path.startswith('/agent-memory/query-references/') and get:
        ref = exists(db.get('ref',path.split('/')[-1]))
        require(ref['actor']==db.actor,'无法访问其他应用的引用','not_authorized',403)
        require(ref['created_at']>(datetime.now(timezone.utc)-timedelta(days=90)).isoformat(),'引用已过期','expired',410)
        for key,version in ref['versions'].items():
            require((db.get('obj',key) or {}).get('version_id')==version,'引用来源已撤回或已更新','stale_reference',410)
        return 200,ref
    flow = db.flow
    if get and path==f"/process-definitions/{flow['process_id']}/versions/{flow['version_id']}":
        return 200,flow
    if path=='/process-instances':
        if get:
            return 200,dict(items=list(db.items('instance').values()))
        if post:
            def create():
                require(d.get('process_id')==flow['process_id'] and d.get('process_version')==flow['version_id'],'找不到指定版本','unknown_process',404)
                ctx=d.get('context')
                require(isinstance(ctx,dict))
                if ctx.get('alarm_event_id'):
                    alarm = exists(db.get('alarm',text(ctx['alarm_event_id'])))
                    require(all(str(ctx[k]).lower()==str(alarm[k]).lower() for k in ('equipment_id','factory_id','line_id','alarm_code') if k in ctx and k in alarm),'告警上下文不符')
                inst=initial(flow,ctx,new('pi'))
                db.put('instance',inst['instance_id'],inst)
                db.audit('新建流程',inst['instance_id'])
                return 201,inst
            return replay(db,'create',d,create)
    match = re.fullmatch('/process-instances/([^/]+)(?:/(events|timeline|transition))?',path)
    if match:
        iid,sub = match.groups()
        inst = exists(db.get('instance',iid))
        if get and not sub:
            return 200,inst
        if get and sub=='timeline':
            events = [e for e in db.items('event').values() if e['instance_id']==iid]
            return 200,dict(instance_id=iid,events=sorted(events,key=lambda e:e['state_version']))
        if post and sub in ('events','transition'):
            def submit():
                require(d.get('source_system')==('knowhub-local-ui' if db.actor=='console' else db.actor),'事件来源与调用身份不符','not_authorized',403)
                check_time(d.get('event_time'))
                require(not db.get('event',text(d.get('event_id'))),'事件 ID 已使用','idempotency_conflict',409)
                return 200,advance(db,inst,d)
            return replay(db,iid,d,submit)
    if path=='/ingestion/alarms' and post:
        require(db.actor in ('console','monitoring-demo') and d.get('source_system')=='monitoring-demo','请使用监控应用身份和对应来源','not_authorized',403)
        for k in ('source_event_id','idempotency_key','alarm_code','equipment_id'):
            text(d.get(k))
        check_time(d.get('event_time'))
        h = fingerprint({k:v for k,v in d.items() if k!='idempotency_key'})
        existing = next((a for a in db.items('alarm').values() if a.get('idempotency_key')==d['idempotency_key'] or a['source_event_id']==d['source_event_id']),None)
        if existing:
            require(existing.get('source_payload_hash')==h,'相同告警标识对应不同内容','idempotency_conflict',409)
            return 202,dict(existing,ingest_status='duplicate')
        alarm = dict(d,alarm_id=new('alarm'),received_at=now(),production_eligible=False,source_payload_hash=h,ingest_status='accepted')
        db.put('alarm',alarm['alarm_id'],alarm)
        db.audit('接收告警',alarm['alarm_id'])
        return 202,alarm
    if path.startswith('/alarms/') and get:
        return 200,exists(db.get('alarm',path.split('/')[-1]))
    raise Problem(404,'not_found','接口不存在')


class Handler(BaseHTTPRequestHandler):
    def send(self,status,data,mime='application/json',cookie=None):
        raw = data if isinstance(data,bytes) else dump(data).encode()
        self.send_response(status)
        self.send_header('Content-Type',mime+'; charset=utf-8')
        self.send_header('Content-Length',str(len(raw)))
        self.send_header('Cache-Control','no-store')
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('X-Frame-Options','DENY')
        self.send_header('Content-Security-Policy',"default-src 'self'; img-src 'self' data: blob:; media-src 'self' blob:; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'; object-src 'none'")
        self.send_header('X-Request-ID',self.rid)
        if cookie:
            self.send_header('Set-Cookie',f'kh={cookie}; HttpOnly; SameSite=Strict; Path=/')
        self.end_headers()
        self.wfile.write(raw)

    def serve(self):
        self.rid = new('req')
        host = self.headers.get('Host','')
        origin = self.headers.get('Origin')
        port = self.server.server_port
        allowed = getattr(self.server,'allowed_hosts',set())
        if host not in allowed or (origin and origin not in {'http://'+h for h in allowed}):
            return self.send(403,dict(error='invalid_origin'))
        url = urlsplit(self.path)
        p = unquote(url.path)
        if self.command=='GET':
            if p in ('/','/index.html','/KnowHub-MVP.html'):
                return self.send(200,(ROOT/'KnowHub-MVP.html').read_bytes(),'text/html',self.server.session)
            if p in ('/ui.js','/ui.css','/studio.js','/studio.css'):
                return self.send(200,(ROOT/'knowhub_mvp'/p[1:]).read_bytes(),'text/javascript' if p.endswith('js') else 'text/css')
            if p==API+'/health':
                return self.send(200,dict(status='ok',mode='local-demo',product='KnowHub',production_eligible=False))
        if not p.startswith(API+'/'):
            return self.send(404,dict(error='not_found'))
        db = Store(self.server.path)
        db.rid = self.rid
        db.actor = 'anonymous'
        try:
            auth = self.headers.get('Authorization')
            cookie = SimpleCookie(self.headers.get('Cookie','')).get('kh')
            if auth:
                db.actor = self.server.users.get(auth,'anonymous')
            elif cookie and cookie.value==self.server.session:
                db.actor = 'console'
            require(db.actor!='anonymous','需要有效的应用身份','unauthorized',401)
            path = p[len(API):]
            if db.actor=='mes-demo':
                require(self.command=='GET' and path.startswith(('/knowledge/','/ontology/','/agent-memory/')) or path in ('/knowledge/query','/knowledge/search'), '仅允许知识读取','not_authorized',403)
            if db.actor=='monitoring-demo':
                require(path=='/ingestion/alarms' or path.startswith('/alarms/'),'监控应用仅能访问告警','not_authorized',403)
            d = {}
            if self.command!='GET':
                require(self.headers.get_content_type()=='application/json','请求须为 JSON')
                n = int(self.headers.get('Content-Length','0'))
                require(0<=n<=8000000,'请求过大','too_large',413)
                d = json.loads(self.rfile.read(n) or b'{}')
                require(isinstance(d,dict))
                dump(d).encode()
            status,result = route(db,self.command,path,d,parse_qs(url.query))
            if self.command=='GET' and not path.startswith('/admin'):
                db.audit('读取',path[:240])
            db.sql.commit()
        except Problem as ex:
            db.sql.rollback()
            status,result = ex.status,ex.body
            db.audit('拒绝请求',p[:200],result['error'])
            db.sql.commit()
        except (ValueError,TypeError,KeyError,RecursionError):
            db.sql.rollback()
            status,result = 400,dict(error='invalid_request',message='请检查请求格式')
        except Exception:
            db.sql.rollback()
            traceback.print_exc()
            status,result = 500,dict(error='internal_error',message='服务异常，请检查日志')
        finally:
            db.sql.close()
        self.send(status,result)

    do_GET = do_POST = do_PUT = serve


def build(path,port=0,host=None):
    path.parent.mkdir(parents=True,exist_ok=True)
    db = Store(path)
    try:
        db.seed()
        db.sql.commit()
    finally:
        db.sql.close()
    keys = path.with_suffix('.keys.json')
    if not keys.exists():
        keys.write_text(json.dumps({a:secrets.token_urlsafe(32) for a in ('troubleshoot-agent','monitoring-demo','mes-demo')},indent=2))
    host = host or os.getenv('KNOWHUB_HOST','127.0.0.1')
    server = ThreadingHTTPServer((host,port),Handler)
    server.path = path
    bound_host = server.server_address[0]
    configured_hosts = {f'127.0.0.1:{server.server_port}',f'localhost:{server.server_port}',
                        f'{bound_host}:{server.server_port}'}
    public_host = os.getenv('KNOWHUB_PUBLIC_HOST','').strip()
    if public_host:
        configured_hosts.add(f'{public_host}:{server.server_port}')
    server.allowed_hosts = configured_hosts
    server.users = {'Bearer '+key:name for name,key in json.loads(keys.read_text()).items()}
    server.session = secrets.token_urlsafe(32)
    return server


if __name__=='__main__':
    host = os.getenv('KNOWHUB_HOST','127.0.0.1')
    with build(DB_PATH,int(os.getenv('KNOWHUB_PORT','8766')),host) as http:
        display_host = os.getenv('KNOWHUB_PUBLIC_HOST',host)
        if display_host in ('0.0.0.0','::'):
            display_host = '127.0.0.1'
        print(f'KnowHub | http://{display_host}:{http.server_port} | {DB_PATH}',flush=True)
        try:
            http.serve_forever()
        except KeyboardInterrupt:
            pass
