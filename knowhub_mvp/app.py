"""KnowHub multi-space knowledge service. Run with python knowhub_mvp/app.py."""
import base64
import json
import math
import os
import re
import secrets
import sqlite3
import traceback
from datetime import datetime, timezone, timedelta, date
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit
from content import extract, digest
import spaces
import time
from common import now, new, dump, Problem, require, text, exists, fingerprint
import studio
import assets
import domain_packages
import ontology
import openui

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.getenv('KNOWHUB_DATA_DIR', Path.home() / '.knowhub'))
DB_PATH = Path(os.getenv('KNOWHUB_DB', DATA_DIR / 'knowhub.sqlite3'))
API = '/api/v1'


def check_time(t):
    try:
        require(datetime.fromisoformat(text(t).replace('Z','+00:00')).tzinfo is not None)
    except ValueError:
        raise Problem(422,'invalid_time','时间须为带时区的 ISO 8601 格式')


class Store(spaces.Storage):
    @property
    def flow(self):
        legacy = self.get('config','flow')
        if legacy:
            return legacy
        package = self.get('config','domain_package') or {}
        return next(iter(package.get('processes', [])), None)

    @property
    def actions(self):
        legacy = self.get('config','actions')
        if legacy:
            return legacy
        package = self.get('config','domain_package') or {}
        return package.get('actions', [])

    def process_definitions(self):
        definitions = []
        legacy_flow = self.get('config','flow')
        if legacy_flow:
            definitions.append(dict(legacy_flow, definition_source='space_config'))
        history = self.get('config','domain_package_versions') or {}
        for snapshot in history.values():
            definitions.extend(snapshot.get('processes', []))
        package = self.get('config','domain_package') or {}
        definitions.extend(package.get('processes', []))
        for active in self.active_domain_packages():
            definitions.extend(active.get('processes', []))
        unique = {}
        for definition in definitions:
            unique.setdefault((definition.get('process_id'), definition.get('version_id')), definition)
        return list(unique.values())

    def domain_package_registry(self):
        registry = self.get('config','domain_package_registry') or {}
        current = self.get('config','domain_package')
        if current:
            registry.setdefault(current['package_id']+'@'+current['version'], current)
        return registry

    def active_domain_packages(self):
        current = self.get('config','domain_package')
        if not current:
            return []
        closure, missing = domain_packages.dependency_closure(current, self.domain_package_registry().values())
        require(not missing, '领域包依赖快照缺失', 'missing_dependency', 422)
        return closure

    def process_definition(self, process_id, version_id):
        return next((p for p in self.process_definitions()
                     if p.get('process_id') == process_id and p.get('version_id') == version_id), None)

    def relation(self,src,kind,dst,eids,status='confirmed'):
        key = 'rel-'+fingerprint([src,kind,dst])[-16:]
        self.put('rel',key,dict(relation_id=key,source_id=src,target_id=dst,relation_type=kind,
                                evidence_ids=eids,review_status=status,production_eligible=False))

    def install_sample(self):
        from sample import install_sample
        install_sample(self,ROOT,initial,advance)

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
                updated_at=now(),pending_rule_id=None,process_definition=flow,production_eligible=False)


def advance(db,inst,d):
    flow = inst.get('process_definition') or db.process_definition(inst['process_id'], inst['process_version']) or db.flow
    require(flow and flow.get('process_id') == inst['process_id'] and flow.get('version_id') == inst['process_version'],
            '流程定义快照不存在','unknown_process',404)
    cur = inst['current_step_id']
    iid = inst['instance_id']
    require(type(d.get('expected_state_version')) is int and d['expected_state_version']==inst['state_version'],
            '状态已变更，请刷新实例','state_conflict',409,current_state_version=inst['state_version'])
    payload = d.get('payload')
    require(isinstance(payload,dict) and d.get('step_id')==cur and inst['status'] in ('in_progress','awaiting_input'),
            '步骤不匹配或流程已停止','invalid_transition')
    step = next((node for node in flow.get('nodes', flow.get('steps', []))
                 if node.get('id', node.get('step_id')) == cur), {})
    schema = flow.get('field_schema', {})
    for field_id in step.get('form_fields', []):
        spec = schema.get(field_id, {})
        value = payload.get(field_id)
        if value is None or value == '':
            require(spec.get('required', True) is False,
                    f"请填写必填字段 {spec.get('label', field_id)}", 'invalid_transition')
            continue
        if spec.get('type') == 'enum':
            require(value in spec.get('options', []), f"字段 {spec.get('label', field_id)} 的选项无效", 'invalid_transition')
        elif spec.get('type') == 'number':
            require(isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value),
                    f"字段 {spec.get('label', field_id)} 必须是数值", 'invalid_transition')
        elif spec.get('type') == 'boolean':
            require(isinstance(value, bool), f"字段 {spec.get('label', field_id)} 必须是布尔值", 'invalid_transition')
        elif spec.get('type') == 'date':
            try:
                valid_date = isinstance(value, str) and date.fromisoformat(value).isoformat() == value
            except ValueError:
                valid_date = False
            require(valid_date, f"字段 {spec.get('label', field_id)} 必须是 YYYY-MM-DD 日期", 'invalid_transition')
        elif spec.get('type') == 'string':
            require(isinstance(value, str), f"字段 {spec.get('label', field_id)} 必须是文本", 'invalid_transition')
    rule_results = evaluate_declared_rules(flow, step, payload)
    op = payload.get('outcome')
    if inst['pending_rule_id']:
        rule=exists(db.get('rule',inst['pending_rule_id']))
        val = payload.get(rule['input_key'])
        require(op=='measurement' and payload.get('unit')==rule['unit'] and isinstance(val,str) and re.fullmatch(r'\d{1,8}(\.\d{1,8})?',val),
                '请记录有效的测量值及单位','invalid_transition')
        inst['status']='awaiting_human_review'
        inst['blocked_reason']='rule_conflict' if studio.overlap(rule,val) else 'human_signoff_required'
        inst['evidence_ids']=rule['evidence_ids']
    elif op=='uncertain':
        inst['status']='awaiting_input'
    elif op=='hit' and cur in flow.get('hit_bindings',{}):
        binding = flow['hit_bindings'][cur]
        inst.update(status='awaiting_input',pending_rule_id=binding['rule_id'],candidate_cause_ids=[binding['candidate_id']])
    else:
        edge = next((e for e in flow['edges'] if e['source']==cur and e['outcome']==op and e.get('option_id')==payload.get('option_id')),None)
        require(edge,'当前节点不接受该结果','invalid_transition')
        target = edge['target']
        end_steps = set(flow.get('end_step_ids', []))
        if not end_steps:
            end_steps = {n['id'] for n in flow.get('nodes', flow.get('steps', []))
                         if n.get('type') == 'end' or n.get('end') is True}
        status = ('completed' if target in end_steps else
                  'awaiting_human_review' if target == flow.get('escalate_step_id') else 'in_progress')
        inst.update(current_step_id=target,status=status)
        inst['visited_path'].append(target)
    if rule_results:
        inst['rule_results'] = rule_results
    inst.update(state_version=inst['state_version']+1,updated_at=now())
    event = {k:d[k] for k in ('event_id','idempotency_key','step_id','source_system','event_time','payload','expected_state_version')}
    event.update(instance_id=iid,received_at=inst['updated_at'],status=inst['status'],state_version=inst['state_version'],current_step_id=inst['current_step_id'])
    if rule_results:
        event['rule_results'] = rule_results
    db.put('instance',iid,inst)
    db.put('event',event['event_id'],event)
    db.audit('流程观察',iid,cur+' → '+inst['current_step_id'])
    return inst


def simulate_process(flow, decisions):
    """Read-only, bounded traversal of a published definition."""
    require(isinstance(decisions, list) and len(decisions) <= 500, '模拟决策须为最多 500 项的列表')
    current = flow['entry_step_id']
    path = [current]
    consumed = 0
    ends = set(flow.get('end_step_ids', []))
    while current not in ends and consumed < len(decisions):
        decision = decisions[consumed]
        require(isinstance(decision, dict), '模拟决策必须是对象')
        matches = [edge for edge in flow['edges'] if edge['source'] == current and
                   edge['outcome'] == decision.get('outcome') and
                   edge.get('option_id') == decision.get('option_id')]
        require(len(matches) == 1, f'步骤 {current} 的模拟决策无效', 'invalid_transition', 422)
        current = matches[0]['target']
        path.append(current)
        consumed += 1
    return dict(process_id=flow['process_id'], process_version=flow['version_id'], path=path,
                current_step_id=current, status='completed' if current in ends else 'awaiting_decision',
                decisions_consumed=consumed, decisions_remaining=len(decisions)-consumed)


def evaluate_declared_rules(flow, step, payload):
    results = []
    definitions = flow.get('rule_definitions', {})
    ids = step.get('rule_ids', []) + ([step['rule_id']] if step.get('rule_id') else [])
    for rule_id in ids:
        rule = definitions.get(rule_id)
        if not rule or not rule.get('input_key'):
            continue
        key, value = rule['input_key'], payload.get(rule['input_key'])
        if value is None:
            continue
        if rule.get('unit') and payload.get(key+'_unit', payload.get('unit', rule['unit'])) != rule['unit']:
            raise Problem(422, 'invalid_transition', f"规则 {rule_id} 的单位不匹配")
        number = float(value)
        matched = True
        if 'minimum' in rule:
            matched = matched and (number >= rule['minimum'] if rule.get('minimum_inclusive', True) else number > rule['minimum'])
        if 'maximum' in rule:
            matched = matched and (number <= rule['maximum'] if rule.get('maximum_inclusive', True) else number < rule['maximum'])
        results.append(dict(rule_id=rule_id, input_key=key, value=value, unit=rule.get('unit'),
                            matched=bool(matched), evidence_ids=rule.get('evidence_ids', []),
                            evaluation='matched' if matched else 'outside_declared_range'))
    return results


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
    require(d.get('space',db.current['name']) in (db.current['name'],db.sid),'请切换到目标空间')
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
                version='0.1-draft',filters={},scope='不限',evidence_ids=eids,source_name=name,source_hash=sid,
                updated_at=now(),production_eligible=False,links=links,revision=1)
    if source.get('media'):
        page.update(media=source['media'],page_type=source['media'])
    page['space']=db.current['name']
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
            rows = db.sql.execute('SELECT * FROM history WHERE space_id=? ORDER BY rowid DESC LIMIT 300',(db.sid,))
            return 200,dict(audit=[dict(zip(('time','actor','action','object_id','note','request_id'),row)) for row in rows],
                            versions=[{k:p.get(k) for k in ('page_id','title','updated_at','version','owner','readonly')} for p in db.items('versions').values()])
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
    require(not (db.get('live',pid) or {}).get('readonly'),'内置流程样例只读','protected',409)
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
        if not draft.get('parents'):
            # Never mutate evidence that has already been published.
            remap={}
            for old in draft['evidence_ids']:
                e=exists(db.get('ev',old))
                eid=new('ev') if e.get('published') or '@' in e['source_version'] or e['page_id']!=pid else old
                remap[old]=eid
                db.put('ev',eid,dict(e,page_id=pid,evidence_id=eid,source_version=pid+'@'+draft['version'],published=True))
            draft['evidence_ids']=list(remap.values())
            for entity in draft.get('entities',[]):
                entity['evidence_id']=remap[entity['evidence_id']]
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
            require(d.get('space',db.current['name']) in (db.current['name'],db.sid),'不能跨空间修改资料')
            draft['space']=db.current['name']
            if 'entities' in d:
                draft['entities']=assets.accept_entities(db,draft,d['entities'])
            if draft['body']!=old_body:
                require(not draft.get('parents'),'专题正文由来源生成，请重新生成专题')
                selected={(e['kind'],e['name']) for e in draft.get('entities',[])}
                if draft.get('media'):
                    assets.revise_captions(db,draft,draft['body'])
                else:
                    try:
                        _,_,chunks=extract('revision.txt',draft['body'].encode())
                    except ValueError as exc:
                        raise Problem(422,'invalid_revision',str(exc))
                    draft['evidence_ids']=[]
                    for loc,excerpt in chunks:
                        eid=new('ev')
                        db.put('ev',eid,dict(evidence_id=eid,page_id=pid,source_id='编辑稿 · '+draft['title'],
                              source_version='draft',locator=loc,excerpt=excerpt,content_hash=digest(excerpt.encode()),
                              production_eligible=False,visibility_scope=db.sid))
                        draft['evidence_ids'].append(eid)
                draft['entities']=[e for e in assets.proposals(db,draft) if (e['kind'],e['name']) in selected]
            filters = d.get('filters',draft['filters'])
            draft['filters']=spaces.validate(db,filters)
            draft['scope']=' / '.join(draft['filters'].values()) or '不限'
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
               context=spaces.validate(db,ctx),space_ids=db.read_ids,
               result_status=text(d.get('result_status','answered')),actor=db.actor,created_at=now(),production_eligible=False)
    db.put('ref',rid,ref)
    return ref


def active_schema(db):
    packages = [db.get('config','domain_package') or {}] + db.active_domain_packages()
    merged = {}
    for section in ('object_types','relationship_types','interfaces','actions'):
        values = {}
        for package in packages:
            for item in package.get(section, []):
                key = item['id']
                if key in values and values[key] != item:
                    raise Problem(422,'domain_conflict',f"{section} 中 {key} 在依赖包之间定义不一致")
                values[key] = item
        merged[section] = list(values.values())
    return merged


def route(db,m,path,d,q):
    get = m=='GET'
    post = m=='POST'
    delete = m=='DELETE'
    if path.startswith('/admin/'):
        if path == '/admin/domain-packages':
            if m == 'GET':
                current = db.get('config','domain_package')
                registry = db.domain_package_registry()
                return 200, dict(item=current,
                        items=([current] if current else [])+db.active_domain_packages(),
                        versions=[{'package_id':p.get('package_id'),
                    'version':p.get('version'),'name':p.get('name'),'fingerprint':p.get('fingerprint')}
                    for p in registry.values()])
            package = domain_packages.validate_package(d.get('package'))
            current = db.get('config','domain_package')
            history = db.get('config','domain_package_versions') or {}
            registry = db.domain_package_registry()
            for prior in history.values():
                registry.setdefault(prior['package_id']+'@'+prior['version'], prior)
            closure, missing = domain_packages.dependency_closure(package, registry.values())
            require(not missing, '依赖的领域包版本尚未导入', 'missing_dependency', 422,
                    missing_dependencies=missing)
            if current and package['package_id'] == current['package_id']:
                require(d.get('expected_current_version') == current['version'],
                        '领域包版本已变化，请刷新预览后重试','version_conflict',409,
                        current_version=current['version'])
                require(package['version'] != current['version'] or package['fingerprint'] == current['fingerprint'],
                        '内容变化时必须递增领域包版本')
                require(package['version'] not in history or
                        history[package['version']]['fingerprint']==package['fingerprint'],
                        '已发布的领域包版本不可覆盖','version_conflict',409)
                for prior in history.values():
                    old_by_id={p['version_id']:p for p in prior.get('processes',[])}
                    for process in package.get('processes',[]):
                        if process['version_id'] in old_by_id:
                            require(process==old_by_id[process['version_id']],
                                    f"流程版本 {process['version_id']} 已发布，不可覆盖","version_conflict",409)
                history[package['version']]=package
                db.put('config','domain_package_versions',history)
            elif not current:
                history[package['version']]=package
                db.put('config','domain_package_versions',history)
            published = registry.get(package['package_id']+'@'+package['version'])
            require(not published or published['fingerprint']==package['fingerprint'],
                    '已发布的领域包版本不可覆盖','version_conflict',409)
            registry[package['package_id']+'@'+package['version']]=package
            db.put('config','domain_package_registry',registry)
            db.put('config','domain_package',package)
            db.audit('导入领域包',package['package_id'],package['version'])
            same_package_update = current and package['package_id'] == current['package_id']
            return 201 if not same_package_update else 200, dict(item=package,
                    resolved_dependencies=[p['package_id']+'@'+p['version'] for p in closure])
        if path == '/admin/domain-packages/preview' and m == 'POST':
            package = domain_packages.validate_package(d.get('package'))
            current = db.get('config','domain_package')
            closure, missing = domain_packages.dependency_closure(package, db.domain_package_registry().values())
            require(not missing, '依赖的领域包版本尚未导入', 'missing_dependency', 422,
                    missing_dependencies=missing)
            return 200, dict(valid=True, preview=domain_packages.preview(package,current),
                    resolved_dependencies=[p['package_id']+'@'+p['version'] for p in closure])
        if path.startswith('/admin/studio/'):
            return studio.manage(db,m,path.removeprefix('/admin/studio/'),d,save_ref)
        if path.startswith('/admin/assets/'):
            return assets.manage(db,m,path.removeprefix('/admin/assets/'),d)
        if path.startswith('/admin/ontology/'):
            model = active_schema(db)
            if path == '/admin/ontology/objects' and post:
                existed = bool(d.get('object_id') and db.get('obj',text(d.get('object_id'),120)))
                return 200 if existed else 201, ontology.save_object(db,d,model)
            if path == '/admin/ontology/relations' and post:
                return 201, ontology.save_relation(db,d,model)
            object_match = re.fullmatch('/admin/ontology/objects/([^/]+)',path)
            relation_match = re.fullmatch('/admin/ontology/relations/([^/]+)',path)
            if delete and object_match:
                return 200,ontology.delete(db,'obj',unquote(object_match[1]),'删除本体对象')
            if delete and relation_match:
                return 200,ontology.delete(db,'rel',unquote(relation_match[1]),'删除本体关系')
            raise Problem(404,'not_found','本体接口不存在')
        if path.startswith('/admin/openui/'):
            if path == '/admin/openui/apps' and post:
                status,result = openui.save_app(db,d)
                return status,result
            app_match = re.fullmatch('/admin/openui/apps/([^/]+)',path)
            if app_match and delete:
                app_id = unquote(app_match[1])
                exists(db.get('config',openui.key(app_id)))
                db.drop('config',openui.key(app_id))
                db.audit('删除 OpenUI 应用',app_id)
                return 200,dict(deleted=app_id)
            raise Problem(404,'not_found','OpenUI 管理接口不存在')
        return manage(db,m,path,d)
    if path in ('/knowledge/query','/knowledge/search') and post:
        db.search_scope(d.get('spaces',[]))
        standard=path.endswith('/query')
        result=studio.run(db,d,save_ref,standard=standard)
        return 200,studio.answer(db,result,d) if standard else result
    if path == '/knowledge/schema' and get:
        merged = active_schema(db)
        return 200, dict(space_id=db.sid, fields=db.current.get('fields', []), **merged)
    if path == '/ontology/model' and get:
        model = active_schema(db)
        objects = list(db.items('obj').values())
        relations = list(db.items('rel').values())
        for index,kind in enumerate(model['object_types']):
            kind['object_count'] = sum(x.get('object_type') == kind['id'] for x in objects)
            model['object_types'][index]=dict(kind,properties=kind.get('properties',[]))
        for kind in model['relationship_types']:
            kind['relation_count'] = sum(x.get('relation_type') == kind['id'] for x in relations)
        return 200,dict(space_id=db.sid,object_types=model['object_types'],
                        relationship_types=model['relationship_types'],
                        interfaces=model['interfaces'],actions=model['actions'],
                        objects=objects,relations=relations)
    if path == '/openui/apps' and get:
        return 200,dict(items=openui.list_apps(db))
    if path == '/openui/apps' and post:
        # Kept beside the read endpoint for discoverability; writes stay under admin authorization.
        status,result = openui.save_app(db,d)
        return status,result
    app_match = re.fullmatch('/openui/apps/([^/]+)',path)
    if get and app_match:
        return 200,openui.get_app(db,unquote(app_match[1]))
    app_data_match = re.fullmatch('/openui/apps/([^/]+)/data',path)
    if get and app_data_match:
        return 200,openui.data(db,openui.get_app(db,unquote(app_data_match[1])))
    if path=='/knowledge/pages' and get:
        return 200,dict(items=[{k:v for k,v in p.items() if k not in ('body','evidence_ids')} for p in db.items('live').values()])
    if path.startswith('/knowledge/assets/') and get:
        key=path.split('/')[-1]
        live=next((p for p in db.items('live').values() if p.get('source_hash')==key),None)
        exists(live)
        source=exists(db.get('source',key))
        return 200,{k:v for k,v in source.items() if k!='raw'} | {'raw':source['raw'],'page_id':live['page_id']}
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
        return 200,dict(items=db.actions or [],execution_mode='description_only')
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
        db.search_scope(ref.get('space_ids',[]))
        for key,version in ref['versions'].items():
            require((db.get('obj',key) or {}).get('version_id')==version,'引用来源已撤回或已更新','stale_reference',410)
        return 200,ref
    definitions = db.process_definitions()
    if get and path == '/process-definitions':
        return 200,dict(items=definitions)
    definition_match = re.fullmatch('/process-definitions/([^/]+)/versions/([^/]+)', path)
    simulation_match = re.fullmatch('/process-definitions/([^/]+)/versions/([^/]+)/simulate', path)
    if post and simulation_match:
        process_id, version_id = map(unquote, simulation_match.groups())
        definition = db.process_definition(process_id, version_id)
        if not definition:
            raise Problem(404, 'not_found', '找不到指定流程版本')
        return 200, simulate_process(definition, d.get('decisions', []))
    if get and definition_match:
        process_id, version_id = map(unquote, definition_match.groups())
        definition = db.process_definition(process_id, version_id)
        if definition:
            return 200,definition
        raise Problem(404,'not_found','找不到指定流程版本')
    if path=='/process-instances':
        if get:
            return 200,dict(items=list(db.items('instance').values()))
        if post:
            def create():
                flow = db.process_definition(text(d.get('process_id'),80),text(d.get('process_version'),100))
                require(flow is not None,'找不到指定版本','unknown_process',404)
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
                require(d.get('source_system')==('knowhub-local-ui' if db.person['kind']=='user' else db.actor),'事件来源与调用身份不符','not_authorized',403)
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
        if cookie is not None:
            flags='; Secure' if self.server.secure else ''
            self.send_header('Set-Cookie',f'kh={cookie}; HttpOnly; SameSite=Strict; Path=/; Max-Age={28800 if cookie else 0}'+flags)
        self.end_headers()
        self.wfile.write(raw)

    def serve(self):
        self.rid = new('req')
        host = self.headers.get('Host','')
        origin = self.headers.get('Origin')
        port = self.server.server_port
        allowed = getattr(self.server,'allowed_hosts',set())
        if host not in allowed or (origin and origin not in {('https://' if self.server.secure else 'http://')+h for h in allowed}):
            return self.send(403,dict(error='invalid_origin'))
        url = urlsplit(self.path)
        p = unquote(url.path)
        if self.command=='GET':
            if p in ('/','/index.html','/KnowHub-MVP.html'):
                return self.send(200,(ROOT/'KnowHub-MVP.html').read_bytes(),'text/html',None if self.server.shared else self.server.session)
            if p in ('/ui.js','/ui.css','/studio.js','/studio.css','/spaces.js','/spaces.css'):
                return self.send(200,(ROOT/'knowhub_mvp'/p[1:]).read_bytes(),'text/javascript' if p.endswith('js') else 'text/css')
            if p in ('/builder.js','/builder.css'):
                return self.send(200,(ROOT/'knowhub_mvp'/p[1:]).read_bytes(),'text/javascript' if p.endswith('js') else 'text/css')
            if p==API+'/health':
                return self.send(200,dict(status='ok',mode='shared' if self.server.shared else 'local-demo',product='KnowHub',production_eligible=False))
        if not p.startswith(API+'/'):
            return self.send(404,dict(error='not_found'))
        session_cookie=None
        db = Store(self.server.path)
        db.rid = self.rid
        db.actor = 'anonymous'
        try:
            path = p[len(API):]
            auth = self.headers.get('Authorization')
            cookie = SimpleCookie(self.headers.get('Cookie','')).get('kh')
            actor=None
            if auth:
                actor=self.server.users.get(auth)
                if not actor and auth.startswith('Bearer '):
                    row=db.sql.execute('SELECT id FROM identities WHERE token_hash=?',(fingerprint(auth[7:]),)).fetchone()
                    actor=row[0] if row else None
            elif cookie and not self.server.shared and cookie.value==self.server.session:
                actor='console'
            elif cookie:
                actor,expiry=self.server.sessions.get(cookie.value,(None,0))
                if expiry<time.time():
                    actor=None
            require(actor,'需要有效的登录凭据','unauthorized',401)
            db.identify(actor)
            d = {}
            if self.command!='GET':
                require(self.headers.get_content_type()=='application/json','请求须为 JSON')
                n = int(self.headers.get('Content-Length','0'))
                require(0<=n<=8000000,'请求过大','too_large',413)
                d = json.loads(self.rfile.read(n) or b'{}')
                require(isinstance(d,dict))
                dump(d).encode()
            if path=='/session' and self.command=='POST':
                require(auth and db.person['kind']=='user','请使用个人凭据登录','unauthorized',401)
                session_cookie=secrets.token_urlsafe(32)
                self.server.sessions[session_cookie]=(actor,time.time()+28800)
                status,result=200,dict(name=db.person['name'])
            elif path=='/session' and self.command=='DELETE':
                require(actor!='console' or not self.server.shared,'无效的会话','unauthorized',401)
                if cookie:
                    self.server.sessions.pop(cookie.value,None)
                session_cookie=''
                status,result=200,dict(logged_out=True)
            elif path=='/spaces' or path.startswith(('/spaces/','/admin/identities')):
                status,result=spaces.catalog_api(db,self.command,path,d)
                if path=='/spaces' and self.command=='GET':
                    result.update(shared=self.server.shared)
            else:
                sid=self.headers.get('X-KnowHub-Space')
                if not sid and len(db.catalog)==1:
                    sid=next(iter(db.catalog))
                if not sid and path in ('/knowledge/search','/knowledge/query') and d.get('spaces'):
                    sid=db.resolve(d['spaces'])[0]
                if not sid and path=='/admin/import' and d.get('space'):
                    sid=db.resolve([d['space']])[0]
                db.select(sid)
                spaces.authorize(db,self.command,path)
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
        self.send(status,result,cookie=session_cookie if status==200 else None)

    do_GET = do_POST = do_PUT = do_DELETE = serve


def build(path,port=0,host=None,*,shared=None,demo=False):
    host = host or os.getenv('KNOWHUB_HOST','127.0.0.1')
    shared = bool(shared or host not in ('127.0.0.1','localhost') or os.getenv('KNOWHUB_SHARED')=='1'
                  or os.getenv('KNOWHUB_PUBLIC_HOST'))
    path.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
    if path==DB_PATH and not path.exists() and (ROOT/'knowhub_mvp/data/knowhub.sqlite3').exists() and not os.getenv('KNOWHUB_DB'):
        print('发现旧版数据库，当前使用新数据目录。原库未改动，迁移步骤请查看 README。')
    keys = path.with_suffix('.keys.json')
    if keys.exists() and not json.loads(keys.read_text()).get('admin'):
        raise RuntimeError('请先复制旧库至新路径，保留原版数据库和凭据用于回退')
    db = Store(path)
    try:
        db.initialize()
        db.identify('console')
        if 'sample' in db.catalog:
            db.select('sample')
            db.install_sample()
        if demo:
            spaces.catalog_api(db,'POST','/spaces/sample',{})
        if demo and not shared:
            for actor in ('troubleshoot-agent','monitoring-demo','mes-demo'):
                who=dict(id=actor,name=actor,kind='application',grants={'sample':{'troubleshoot-agent':'editor','monitoring-demo':'publisher'}.get(actor,'reader')})
                db.sql.execute('INSERT OR IGNORE INTO identities VALUES(?,NULL,?)',(actor,dump(who)))
        db.sql.commit()
    finally:
        db.sql.close()
    if not keys.exists():
        with os.fdopen(os.open(keys,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600),'w') as out:
            json.dump({'admin':secrets.token_urlsafe(32)},out)
    credentials=json.loads(keys.read_text())
    server = ThreadingHTTPServer((host,port),Handler)
    server.path = path
    server.shared=shared
    server.sessions={}
    server.secure=os.getenv('KNOWHUB_HTTPS')=='1'
    bound_host = server.server_address[0]
    configured_hosts = {f'127.0.0.1:{server.server_port}',f'localhost:{server.server_port}',
                        f'{bound_host}:{server.server_port}'}
    public_host = os.getenv('KNOWHUB_PUBLIC_HOST','').strip()
    if public_host:
        configured_hosts.add(public_host)
        configured_hosts.add(f'{public_host}:{server.server_port}')
    server.allowed_hosts = configured_hosts
    server.users = {'Bearer '+credentials['admin']:'console'}
    if demo and not shared:
        for name in ('troubleshoot-agent','monitoring-demo','mes-demo'):
            server.users['Bearer '+secrets.token_urlsafe(32)]=name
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
