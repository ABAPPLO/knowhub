"""Space catalog, authorization and space-scoped SQLite storage."""
import json
import re
import secrets
import sqlite3
from decimal import Decimal
from common import dump, exists, fingerprint, new, now, require, text

ROLES = ('reader', 'editor', 'publisher')
FEDERATED = {'live','ev','obj','rel'}
DEMO_FIELDS = [dict(key=k,label=v,type='text') for k,v in
               zip(('factory_id','line_id','equipment_id','alarm_code'),('工厂','产线','设备','告警码'))]


def fields(values):
    require(isinstance(values,list) and len(values)<=40)
    out = {}
    for f in values:
        require(isinstance(f,dict))
        key = text(f['key'],40)
        require(re.fullmatch('[A-Za-z][A-Za-z0-9_]*',key) and key not in out,'字段键必须唯一并以英文字母开头')
        kind = f.get('type','text')
        require(kind in ('text','enum','number'))
        spec = dict(key=key,label=text(f['label'],48),type=kind)
        if kind=='enum':
            options = f.get('options')
            require(isinstance(options,list) and 0<len(options)<=100,'请提供枚举选项')
            spec['options'] = list(dict.fromkeys(text(v,100) for v in options))
        out[key] = spec
    return list(out.values())


def validate(db, data):
    require(isinstance(data,dict))
    schemas = [{f['key']:f for f in db.catalog[s]['fields']} for s in db.read_ids]
    out = {}
    for k,v in data.items():
        field = schemas[0].get(k)
        require(field and all(s.get(k)==field for s in schemas),'筛选字段不存在或跨空间定义不一致')
        if v is None or v=='':
            continue
        v = text(str(v) if type(v) in (int,float) else v,100)
        if field['type']=='enum':
            require(v in field['options'],'请使用有效的枚举值')
        if field['type']=='number':
            require(re.fullmatch(r'-?\d+(\.\d+)?',v),'请输入有效数字')
            v = format(Decimal(v),'f')
            if '.' in v:
                v = v.rstrip('0').rstrip('.')
            if v=='-0':
                v='0'
        out[k] = v
    return out


class Storage:
    def __init__(self,path):
        self.sql = sqlite3.connect(path,timeout=15,check_same_thread=False)
        self.sql.execute('BEGIN IMMEDIATE')
        self.actor = 'system'
        self.rid = new('req')
        self.sid = ''
        self.read_ids = []
        self.catalog = {}
        self.admin = False

    def initialize(self):
        sql = self.sql.execute
        sql('CREATE TABLE IF NOT EXISTS spaces(id TEXT PRIMARY KEY,name TEXT UNIQUE,data TEXT)')
        sql('CREATE TABLE IF NOT EXISTS identities(id TEXT PRIMARY KEY,token_hash TEXT UNIQUE,data TEXT)')
        cols = [r[1] for r in sql('PRAGMA table_info(items)')]
        legacy = cols and 'space_id' not in cols
        if legacy:
            sql('ALTER TABLE items RENAME TO legacy_items')
            sql("ALTER TABLE history ADD COLUMN space_id TEXT NOT NULL DEFAULT 'legacy'")
        sql('CREATE TABLE IF NOT EXISTS items(bucket TEXT,id TEXT,value TEXT,space_id TEXT NOT NULL,PRIMARY KEY(space_id,bucket,id))')
        sql('CREATE TABLE IF NOT EXISTS history(stamp TEXT,actor TEXT,action TEXT,object_id TEXT,note TEXT,request_id TEXT,space_id TEXT)')
        if legacy:
            # Preserve the old, unpartitioned relationships as one admin-only archive.
            self.create(dict(name='历史资料 · 待确认',fields=DEMO_FIELDS),sid='legacy',archive=True)
            sql("INSERT INTO items SELECT bucket,id,value,'legacy' FROM legacy_items")
            sql('DROP TABLE legacy_items')
            self.select('legacy')
            for bucket in ('live','versions','draft'):
                for k,p in self.items(bucket).items():
                    p['previous_space']=p.get('space')
                    p['space']=self.current['name']
                    self.put(bucket,k,p)
            self.audit('迁移旧库至受限空间')

    def create(self,d,sid=None,**attrs):
        name = text(d['name'],48)
        sid = sid or new('sp')
        require(not self.sql.execute('SELECT 1 FROM spaces WHERE name IN (?,?) OR id IN (?,?)',
                                    (name,sid,name,sid)).fetchone(),'空间已存在','duplicate',409)
        s = dict(id=sid,name=name,fields=fields(d.get('fields',[])),**attrs)
        self.sql.execute('INSERT INTO spaces VALUES(?,?,?)',(sid,name,dump(s)))
        self.catalog[sid]=s
        self.select(sid)
        self.audit('创建空间',sid,name)
        return s

    def identify(self,actor):
        self.actor=actor
        self.admin=actor=='console'
        self.person = dict(id=actor,name='平台管理员',kind='user') if self.admin else self.identity(actor)
        grants=self.person.get('grants',{})
        for sid,data in self.sql.execute('SELECT id,data FROM spaces ORDER BY rowid'):
            s=json.loads(data)
            if self.admin or (sid in grants and not s.get('archive') and (not s.get('sample') or self.person.get('kind')=='application')):
                self.catalog[sid]=dict(s,role='admin' if self.admin else grants[sid])

    def identity(self,actor):
        row=self.sql.execute('SELECT data FROM identities WHERE id=?',(actor,)).fetchone()
        require(row,'身份无效','unauthorized',401)
        return json.loads(row[0])

    def select(self,sid):
        require(sid in self.catalog,'请选择有权访问的知识空间','space_denied',403)
        self.sid=sid
        self.read_ids=[sid]
        self.current=self.catalog[sid]

    def resolve(self,names):
        require(isinstance(names,list) and len(names)<=50)
        lookup={s['name']:k for k,s in self.catalog.items()}
        ids=[]
        for name in names:
            key=text(name,48)
            sid=lookup.get(key,key)
            require(sid in self.catalog,'知识空间不存在或无权限','space_denied',403)
            if sid not in ids:
                ids.append(sid)
        return ids or [self.sid]

    def search_scope(self,names):
        ids=self.resolve(names)
        require(len(ids)==1 or not any(self.catalog[s].get('archive') for s in ids),'历史空间仅允许单独查询')
        self.read_ids=ids

    def _rows(self,b,k=None):
        ids=self.read_ids if b in FEDERATED else [self.sid]
        query='SELECT id,value,space_id FROM items WHERE bucket=? AND space_id IN ('+','.join('?' for _ in ids)+')'
        args=[b,*ids]
        if k is not None:
            query+=' AND id=?'
            args.append(k)
        for key,data,sid in self.sql.execute(query+' ORDER BY rowid DESC',args):
            value=json.loads(data)
            if b in FEDERATED:
                value['space_id']=sid
            yield key,value

    def get(self,b,k):
        return next((v for _,v in self._rows(b,k)),None)

    def items(self,b):
        return dict(self._rows(b))

    def put(self,b,k,obj):
        self.sql.execute('INSERT OR REPLACE INTO items VALUES(?,?,?,?)',(b,k,dump(obj),self.sid))

    def drop(self,b,k):
        self.sql.execute('DELETE FROM items WHERE bucket=? AND id=? AND space_id=?',(b,k,self.sid))

    def audit(self,action,oid='',note=''):
        self.sql.execute('INSERT INTO history VALUES(?,?,?,?,?,?,?)',(now(),self.actor,action,oid,note,self.rid,self.sid))


def catalog_api(db,m,path,d):
    if path=='/spaces' and m=='GET':
        return 200,dict(items=list(db.catalog.values()),name=db.person['name'],admin=db.admin,actor=db.actor)
    require(db.admin,'需要平台管理员权限','not_authorized',403)
    if path=='/spaces' and m=='POST':
        return 201,db.create(d)
    if path=='/spaces/sample' and m=='POST':
        if 'sample' in db.catalog:
            return 200,db.catalog['sample']
        s=db.create(dict(name='制造工艺',fields=DEMO_FIELDS),sid='sample',sample=True)
        db.install_sample()
        return 201,s
    if path.startswith('/spaces/') and m=='PUT':
        db.select(path.split('/')[-1])
        s=db.current.copy()
        s.pop('role',None)
        incoming=fields(d['fields'])
        require(incoming[:len(s['fields'])]==s['fields'],'已有字段不可改写，可追加新字段')
        s['fields']=incoming
        db.sql.execute('UPDATE spaces SET data=? WHERE id=?',(dump(s),db.sid))
        db.audit('更新字段',db.sid)
        return 200,s
    if path=='/admin/identities' and m=='GET':
        return 200,dict(items=[json.loads(row[0]) for row in db.sql.execute('SELECT data FROM identities')])
    require((path=='/admin/identities' and m=='POST') or (path.startswith('/admin/identities/') and m=='PUT'))
    grants=d['grants']
    require(isinstance(grants,dict) and all(k in db.catalog and not db.catalog[k].get('archive')
                                           and v in ROLES for k,v in grants.items()),'无效的空间或角色')
    token=None
    if m=='POST':
        kind=d['kind']
        require(kind in ('user','application'))
        who=dict(name=text(d['name'],60),kind=kind,id=new('user' if kind=='user' else 'app'),grants=grants)
        token=secrets.token_urlsafe(32)
        db.sql.execute('INSERT INTO identities VALUES(?,?,?)',(who['id'],fingerprint(token),dump(who)))
    else:
        who=db.identity(path.split('/')[-1])
        who['grants']=grants
        db.sql.execute('UPDATE identities SET data=? WHERE id=?',(dump(who),who['id']))
    for sid in db.catalog:
        db.select(sid)
        db.audit('更新授权',who['id'],grants.get(sid,'无授权'))
    return (201,dict(who,token=token)) if token else (200,who)


def authorize(db,m,path):
    role=db.current['role']
    if db.actor=='monitoring-demo':
        require(path=='/ingestion/alarms' or path.startswith('/alarms/'),'仅允许告警接口','not_authorized',403)
        return
    if db.admin:
        return
    if db.current.get('sample') and role!='reader':
        require(not path.startswith('/admin/'),'示例空间只读','protected',403)
    write=role in ('editor','publisher')
    if path.startswith('/admin/'):
        allowed=write and (path.startswith(('/admin/pages/','/admin/assets/','/admin/source/',
                                           '/admin/evidence/','/admin/versions/')) or
                           path in ('/admin/reviews','/admin/import','/admin/history','/admin/domain-packages') or
                           path=='/admin/domain-packages/preview')
        if path.startswith(('/admin/ontology/','/admin/openui/')):
            allowed=write
        if path=='/admin/domain-packages' and m=='POST':
            allowed=role=='publisher'
        if path.endswith(('/withdraw','/publish')) or path=='/admin/history':
            allowed=role=='publisher'
    else:
        allowed=m=='GET' or path in ('/knowledge/query','/knowledge/search','/agent-memory/query-references') or (
                write and (path.startswith('/process-instances') or path=='/ingestion/alarms'))
    if db.actor=='troubleshoot-agent':
        allowed=not path.startswith('/admin/')
    require(allowed,'当前身份没有此操作权限','not_authorized',403)
