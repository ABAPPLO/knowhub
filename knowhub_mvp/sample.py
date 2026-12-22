"""Optional manufacturing example. Only loaded on an explicit installation."""
import yaml
from content import digest
from common import require, now, dump, fingerprint

SAMPLE = 'NC-WT-02'


def install_sample(self,root,initial,advance):
    if self.flow:
        return
    file=root/'KnowHub-NC-WT-02对象映射.yaml'
    require(file.is_file(),'未提供样例数据包','missing_sample',404)
    y=yaml.safe_load(file.read_text(encoding='utf-8-sig'))
    flow = dict(y['ProcessDefinition'],nodes=y['ProcessStep'],edges=y['TRANSITIONS_TO'],
                hit_bindings={s['step_id']:s['on_hit'] for s in y['ProcessStep'] if 'on_hit' in s},
                title=y['Procedure']['title'],production_eligible=False)
    self.put('config','flow',flow)
    self.put('config','actions',y['ActionDescriptor'])
    for rule in y['DecisionRule']:
        self.put('rule',rule['rule_id'],dict(rule,anchors=['返工','返修','间隙阈值','焊缝间隙']))
    self.current.update(event_fields=['alarm_event_id','occurred_at'],examples=['个别随机偏焊，极柱表面要检查什么？','巴片偏移','0.5 mm 如何返工？'],
                        definition_path=f"/process-definitions/{flow['process_id']}/versions/{flow['version_id']}")
    self.sql.execute('UPDATE spaces SET data=? WHERE id=?',(dump(self.current),self.sid))
    for q,keys in [('A1_02 极柱表面',['A1_02']), ('0.50 mm 如何返工？',['gap_rework-0','gap_rework-1']),
                   ('B3_01 来料巴片偏移',['B3_01'])]:
        cid='case-'+fingerprint([q,{},[]])[-16:]
        self.put('case',cid,dict(id=cid,query=q,context={},spaces=[],expected=['ev-'+flow['version_id']+'-'+k for k in keys]))
    version = flow['version_id']
    for e in y['Evidence']:
        self.put('ev',e['evidence_id'],dict(e,page_id=SAMPLE,source_version=version,visibility_scope='sandbox',production_eligible=False))
    first = y['Evidence'][0]
    ids = [first['evidence_id']]
    filters = dict(factory_id='F-DEMO',line_id='L-DEMO',equipment_id='eq-demo-01',alarm_code='WELD-DEMO')
    page = dict(space=self.current['name'],readonly=True,page_id=SAMPLE,version='1.0.0',title=flow['title'],body=first['excerpt'],scope='F-DEMO / EQ-DEMO-01',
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
    review_body='记录设备、告警与异常现象。根据焊缝偏移或巴片偏移选择排查分支。'
    self.put('ev','ev-review',dict(evidence_id='ev-review',page_id='draft-review',source_id='示例编辑稿',
                                   source_version='draft',locator='正文',excerpt=review_body,content_hash=digest(review_body.encode())))
    self.put('draft','draft-review',dict(page,readonly=False,page_id='draft-review',title='偏焊排查 · 现场核对要点',
        body=review_body,status='in_review',
        page_type='document',version='0.1-draft',evidence_ids=['ev-review'],links=[SAMPLE],revision=1))
    self.put('alarm','alarm-demo-01',dict(alarm_id='alarm-demo-01',source_system='monitoring-demo',source_event_id='demo-01',
        event_time=now(),received_at=now(),ingest_status='accepted',production_eligible=False,**filters))
    inst = initial(flow,dict(filters,alarm_event_id='alarm-demo-01'),'pi-demo-01')
    self.put('instance',inst['instance_id'],inst)
    for i,op in enumerate([None,'opt_group_A','opt_A1',None],1):
        event = dict(event_id='seed-'+str(i),source_system='knowhub-local-ui',event_time=now(),expected_state_version=i,
                     idempotency_key='seed-'+str(i),step_id=inst['current_step_id'],payload=dict(outcome='select',option_id=op) if op else dict(outcome='pass'))
        advance(self,inst,event)
    self.audit('初始化样例',SAMPLE)
