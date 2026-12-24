"""P0 integration tests use independent databases and identities."""
import json
import tempfile
import threading
import unittest
from http.client import HTTPConnection
from pathlib import Path

import app


class Spaces(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.server = app.build(Path(tmp.name)/'test.sqlite3', shared=True)
        self.addCleanup(self.server.server_close)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.shutdown)
        self.token = json.loads((Path(tmp.name)/'test.keys.json').read_text())['admin']

    def request(self, path, data=None, space='', token=None, status=200, method=None):
        conn = HTTPConnection('127.0.0.1', self.server.server_port)
        headers = {'Content-Type':'application/json'}
        if token is None:
            token = self.token
        if token:
            headers['Authorization'] = 'Bearer '+token
        if space:
            headers['X-KnowHub-Space'] = space
        conn.request(method or ('GET' if data is None else 'POST'), '/api/v1'+path,
                     json.dumps(data) if data is not None else None, headers)
        response = conn.getresponse()
        body = json.loads(response.read())
        conn.close()
        self.assertEqual(response.status, status, (path, str(body)[:200]))
        return body

    def create(self, name, fields=None):
        return self.request('/spaces', dict(name=name,fields=fields or []),status=201)['id']

    def publish(self, space, body='技术图纸的边框线宽为 0.50 mm，采用实线。', filters=None):
        d = self.request('/admin/import',dict(source_name='规范.md',text=body),space,status=201)
        path = '/admin/pages/'+d['page_id']
        if filters:
            self.request(path,dict(filters=filters),space,method='PUT')
        return self.request(path+'/publish',{},space)

    def test_empty_and_sample(self):
        self.request('/spaces',token='',status=401)
        self.assertEqual(self.request('/spaces')['items'],[])
        space = self.create('研发')
        for path in ['/knowledge/pages','/ontology/objects','/process-instances','/ontology/actions']:
            self.assertEqual(self.request(path,space=space)['items'],[])
        self.assertFalse(self.request('/admin/studio/overview',space=space)['cases'])
        self.request('/spaces/sample',{},status=201)
        self.request('/spaces/sample',{})
        sample=self.request('/admin/domain-packages',space='sample')['item']
        self.assertEqual(sample['package_id'],'nc-wt-02')
        self.assertFalse(any(p['process_id']=='flow-NC-WT-02' and p.get('definition_source')=='space_config'
                             for p in self.request('/process-definitions',space='sample')['items']))
        self.assertEqual(len(self.request('/spaces')['items']),2)
        self.assertFalse(self.request('/knowledge/query',dict(query='偏焊'),space)['evidence'])

    def test_existing_sample_migrates_to_domain_package(self):
        path=Path(self.server.path)
        sample=self.request('/spaces/sample',{},status=201)['id']
        self.server.shutdown()
        self.server.server_close()
        legacy=app.Store(path)
        legacy.initialize()
        legacy.identify('console')
        legacy.select(sample)
        package=legacy.get('config','domain_package')
        flow=package['processes'][0]
        legacy.put('config','flow',flow)
        legacy.drop('config','domain_package')
        legacy.drop('config','domain_package_versions')
        legacy.sql.commit()
        legacy.sql.close()
        with app.build(path,shared=True) as migrated:
            self.server=migrated
            threading.Thread(target=migrated.serve_forever,daemon=True).start()
            schema=self.request('/knowledge/schema',space=sample)
            self.assertEqual(schema['space_id'],sample)
            self.assertTrue(schema['object_types'])
            definitions=self.request('/process-definitions',space=sample)['items']
            self.assertEqual(definitions[0]['version_id'],flow['version_id'])
            migrated.shutdown()
            migrated.server_close()

    def test_isolation(self):
        a,b = self.create('研发'),self.create('工艺')
        x,y = self.publish(a),self.publish(b)
        self.assertNotEqual(x['page_id'],y['page_id'])
        self.request('/admin/pages/'+x['page_id']+'/withdraw',{},a)
        self.assertEqual(len(self.request('/knowledge/pages',space=b)['items']),1)
        who = self.request('/admin/identities',dict(name='工程师',kind='user',grants={a:'reader'}),status=201)
        t = who['token']
        self.request('/knowledge/pages',space=b,token=t,status=403)
        self.request('/knowledge/query',dict(query='图纸',spaces=[b]),a,t,403)
        self.request('/admin/import',{},a,t,403)
        for path in ['/knowledge/pages/'+y['page_id'],'/knowledge/evidence/'+y['evidence_ids'][0],
                     '/ontology/objects/'+y['page_id']]:
            self.request(path,space=a,token=t,status=404)
        self.request('/admin/identities/'+who['id'],dict(grants={b:'reader'}),method='PUT')
        self.request('/knowledge/pages',space=a,token=t,status=403)
        self.assertTrue(self.request('/knowledge/pages',space=b,token=t)['items'])

    def test_login_expiration_and_revocation(self):
        s = self.create('资料')
        user = self.request('/admin/identities',dict(name='临时工程师',kind='user',grants={s:'reader'}),status=201)
        conn = HTTPConnection('127.0.0.1',self.server.server_port)
        conn.request('POST','/api/v1/session',json.dumps({}),{'Authorization':'Bearer '+user['token'],'Content-Type':'application/json'})
        resp=conn.getresponse()
        cookie=resp.getheader('Set-Cookie').split(';',1)[0]
        self.assertEqual(resp.status,200)
        conn.close()
        def cookie_get():
            c=HTTPConnection('127.0.0.1',self.server.server_port)
            c.request('GET','/api/v1/spaces',headers={'Cookie':cookie})
            r=c.getresponse()
            result=json.loads(r.read())
            c.close()
            return r.status,result
        self.assertEqual(cookie_get()[0],200)
        session=next(iter(self.server.sessions))
        self.server.sessions[session]=(user['id'],0)
        self.assertEqual(cookie_get()[0],401)
        self.request('/admin/identities/'+user['id'],dict(grants={}),method='PUT')
        self.request('/spaces',token=user['token'])
        self.request('/knowledge/pages',space=s,token=user['token'],status=403)
        self.request('/session',token='invalid',status=401)

    def test_search_and_versions(self):
        self.request('/spaces/sample',{},status=201)
        a = self.create('设计规范',[dict(key='release',label='软件版本',type='enum',options=['V1','V2'])])
        x = self.publish(a,filters={'release':'V1'})
        q = dict(query='技术图纸的边框线宽为 0.50 mm，采用哪种线型？')
        r = self.request('/knowledge/query',q,a)
        self.assertIn('实线',r['answer'])
        self.assertEqual(self.request('/knowledge/query',dict(q,context={'release':'V2'}),a)['result_status'],'not_found')
        self.request('/knowledge/query',dict(q,context={'other':'V2'}),a,status=422)
        self.request('/knowledge/query',dict(q,context={'release':'V3'}),a,status=422)
        both = dict(q,spaces=['制造工艺','设计规范'])
        r1,r2 = [self.request('/knowledge/'+p,both,a) for p in ('query','search')]
        self.assertEqual(r1['result_status'],'answered')
        self.assertEqual([e['evidence_id'] for e in r1['evidence']],[e['evidence_id'] for e in r2['hits']])
        path = '/admin/pages/'+x['page_id']
        self.request(path+'/revise',{},a,status=201)
        self.request(path,dict(body='技术图纸的边框线型改为点划线。'),a,method='PUT')
        self.request(path+'/publish',{},a)
        new = self.request('/knowledge/query',dict(query='图纸边框点划线'),a)
        self.assertIn('点划线',new['evidence'][0]['excerpt'])
        self.assertEqual(new['evidence'][0]['source_version'],new['version_id'])
        self.request('/agent-memory/query-references/'+r['query_reference_id'],space=a,status=410)
        self.request('/knowledge/evidence/'+x['evidence_ids'][0],space=a,status=404)

    def test_domain_package_preview_import_and_version_guard(self):
        s=self.create('QMS资料')
        package={
            'package_id':'qms-quality','version':'1.0.0','name':'质量知识模型',
            'fields':[{'id':'material_type','label':'材料类型','type':'enum','options':['A','B']}],
            'object_types':[{'id':'Inspection','label':'检验项'}],
            'relationship_types':[{'id':'APPLIES_TO','source_type':'Inspection','target_type':'Inspection'}],
            'interfaces':[{'id':'inspection.lookup','object_type':'Inspection','mode':'query'}],
            'actions':[{'id':'request_review','label':'请求人工复核','execution_mode':'external'}],
            'processes':[{'id':'incoming-inspection','entry_step_id':'start',
                          'steps':[{'id':'start','type':'task'},{'id':'review','type':'end'}],
                          'edges':[{'source':'start','target':'review','outcome':'accept'}]}],
            'rules':[{'id':'material-check','input_key':'material_type','evidence_ids':['ev-sample']}],
            'test_cases':[{'id':'case-001','query':'检验项如何确认？'}],
        }
        preview=self.request('/admin/domain-packages/preview',{'package':package},s)
        self.assertTrue(preview['valid'])
        self.assertEqual(preview['preview']['sections']['object_types']['added'],['Inspection'])
        self.assertIsNone(self.request('/admin/domain-packages',space=s)['item'])
        imported=self.request('/admin/domain-packages',{'package':package},s,status=201)['item']
        self.assertEqual(imported['version'],'1.0.0')
        self.assertEqual(self.request('/admin/domain-packages',space=s)['item']['package_id'],'qms-quality')
        changed=dict(package,version='1.1.0',description='更新')
        self.request('/admin/domain-packages',{'package':changed},s,status=409)
        editor=self.request('/admin/identities',dict(name='编辑者',kind='user',grants={s:'editor'}),status=201)
        publisher=self.request('/admin/identities',dict(name='发布者',kind='user',grants={s:'publisher'}),status=201)
        self.request('/admin/domain-packages',{'package':changed,'expected_current_version':'1.0.0'},s,
                     editor['token'],403)
        self.request('/admin/domain-packages',space=s,token=editor['token'],status=200,method='GET')
        self.request('/admin/domain-packages',{'package':changed,'expected_current_version':'1.0.0'},s,
                     publisher['token'],200)
        self.assertEqual(self.request('/admin/domain-packages',space=s)['item']['version'],'1.1.0')
        bad=dict(package,version='2.0.0',actions=[{'id':'execute','script':'danger'}])
        self.request('/admin/domain-packages/preview',{'package':bad},s,status=422)

    def test_package_process_definition_runtime_and_snapshot(self):
        s=self.create('流程运行时')
        package={'package_id':'generic-process','version':'1.0.0','name':'通用流程',
                 'processes':[{'id':'review-flow','entry_step_id':'start',
                               'steps':[{'id':'start','type':'task'},
                                        {'id':'finish','type':'end'},
                                        {'id':'reject','type':'end'}],
                               'edges':[{'source':'start','target':'finish','outcome':'decide','option_id':'approve'},
                                        {'source':'start','target':'reject','outcome':'decide','option_id':'reject'}]}]}
        self.request('/admin/domain-packages',{'package':package},s,status=201)
        listed=self.request('/process-definitions',space=s)['items']
        self.assertEqual(len(listed),1)
        definition=listed[0]
        self.assertEqual(definition['process_id'],'review-flow')
        self.assertEqual(self.request('/knowledge/schema',space=s)['fields'],[])
        self.assertEqual(self.request('/process-definitions/review-flow/versions/review-flow%401.0.0',space=s),definition)
        simulation=self.request('/process-definitions/review-flow/versions/review-flow%401.0.0/simulate',
                    {'decisions':[{'outcome':'decide','option_id':'approve'}]},s)
        self.assertEqual(simulation['path'],['start','finish'])
        self.assertEqual(simulation['status'],'completed')
        self.assertEqual(self.request('/process-instances',space=s)['items'],[])
        created=self.request('/process-instances',{'process_id':'review-flow','process_version':'review-flow@1.0.0',
                            'context':{},'idempotency_key':'create-review'},s,status=201)
        self.assertEqual(created['current_step_id'],'start')
        self.assertEqual(created['process_definition']['version_id'],'review-flow@1.0.0')
        updated=dict(package,version='1.1.0',
                     processes=[dict(package['processes'][0],version='1.0.1')])
        self.request('/admin/domain-packages',{'package':updated,'expected_current_version':'1.0.0'},s,status=200)
        listed_after_upgrade=self.request('/process-definitions',space=s)['items']
        self.assertEqual(len(listed_after_upgrade),2)
        self.assertEqual(self.request('/process-definitions/review-flow/versions/review-flow%401.0.0',space=s)['version_id'],
                         'review-flow@1.0.0')
        self.assertEqual(len(self.request('/admin/domain-packages',space=s)['versions']),2)
        overwritten=dict(updated,version='1.2.0',processes=[dict(updated['processes'][0],
                      steps=[{'id':'start','type':'task','title':'改写已发布版本'},
                             {'id':'finish','type':'end'},{'id':'reject','type':'end'}])])
        self.request('/admin/domain-packages',{'package':overwritten,'expected_current_version':'1.1.0'},s,status=409)
        transitioned=self.request('/process-instances/'+created['instance_id']+'/transition',
                    {'event_id':'approve-1','idempotency_key':'approve-1','step_id':'start',
                     'source_system':'knowhub-local-ui','event_time':'2026-12-22T12:00:00Z',
                     'expected_state_version':1,'payload':{'outcome':'decide','option_id':'approve'}},s,status=200)
        self.assertEqual(transitioned['current_step_id'],'finish')
        self.assertEqual(transitioned['status'],'completed')
        self.assertEqual(transitioned['process_version'],'review-flow@1.0.0')
        invalid=dict(package,processes=[{'id':'broken','entry_step_id':'missing',
                         'steps':[{'id':'lonely','type':'end'}],'edges':[]}])
        self.request('/admin/domain-packages/preview',{'package':invalid},s,status=422)
        ambiguous=dict(package,processes=[{'id':'ambiguous','entry_step_id':'start',
                         'steps':[{'id':'start','type':'task'}, {'id':'first','type':'end'},
                                  {'id':'second','type':'end'}],
                         'edges':[{'source':'start','target':'first','outcome':'approve'},
                                  {'source':'start','target':'second','outcome':'approve'}]}])
        self.request('/admin/domain-packages/preview',{'package':ambiguous},s,status=422)
        non_terminal=dict(package,processes=[{'id':'non-terminal','entry_step_id':'start',
                              'steps':[{'id':'start','type':'task'}, {'id':'finish','type':'end'},
                                       {'id':'after','type':'task'}, {'id':'done','type':'end'}],
                              'edges':[{'source':'start','target':'finish','outcome':'approve'},
                                       {'source':'finish','target':'after','outcome':'continue'},
                                       {'source':'after','target':'done','outcome':'finish'}]}])
        self.request('/admin/domain-packages/preview',{'package':non_terminal},s,status=422)

    def test_domain_package_form_rules_dependencies_and_evidence_mapping_validation(self):
        s=self.create('通用定义',[{'key':'temperature','label':'温度','type':'number','unit':'C'}])
        package={'package_id':'generic-check','version':'1.0.0','name':'通用检查',
                 'dependencies':[{'package_id':'base-model','version':'2.1.0'}],
                 'fields':[{'id':'temperature','label':'温度','type':'number','unit':'C'}],
                 'rules':[{'id':'temperature-range','input_key':'temperature','input_type':'number',
                           'unit':'C','minimum':10,'maximum':80,'evidence_ids':['ev-manual-p3']}],
                 'evidence_mappings':[{'id':'manual-p3','source_type':'document','source_id':'manual-1',
                                       'evidence_ids':['ev-manual-p3']}],
                 'processes':[{'id':'temperature-review','entry_step_id':'measure',
                               'steps':[{'id':'measure','type':'task','form_fields':['temperature'],
                                         'rule_ids':['temperature-range']},
                                        {'id':'done','type':'end'}],
                               'edges':[{'source':'measure','target':'done','outcome':'confirm'}]}]}
        result=self.request('/admin/domain-packages/preview',{'package':package},s,status=422)
        self.assertEqual(result['missing_dependencies'],[{'package_id':'base-model','version':'2.1.0'}])
        bad=dict(package,version='1.0.1',processes=[dict(package['processes'][0],steps=[
            {'id':'measure','type':'task','form_fields':['unknown-field']},
            {'id':'done','type':'end'}])])
        self.request('/admin/domain-packages/preview',{'package':bad},s,status=422)
        bad_rule=dict(package,version='1.0.2',rules=[dict(package['rules'][0],minimum=100,maximum=10)])
        self.request('/admin/domain-packages/preview',{'package':bad_rule},s,status=422)

    def test_domain_package_dependencies_resolve_exact_versions(self):
        s=self.create('依赖闭包')
        base={'package_id':'shared-quality-vocabulary','version':'1.2.0','name':'共享质量词表',
              'object_types':[{'id':'Inspection','label':'检验项'}],
              'relationship_types':[{'id':'APPLIES_TO','source_type':'Inspection','target_type':'Inspection'}]}
        dependent={'package_id':'incoming-quality-flow','version':'1.0.0','name':'来料质量流程',
                   'dependencies':[{'package_id':'shared-quality-vocabulary','version':'1.2.0'}],
                   'processes':[{'id':'incoming-review','entry_step_id':'start',
                                 'steps':[{'id':'start','type':'task'},{'id':'done','type':'end'}],
                                 'edges':[{'source':'start','target':'done','outcome':'accept'}]}]}
        missing=dict(dependent,dependencies=[{'package_id':'shared-quality-vocabulary','version':'1.3.0'}])
        self.request('/admin/domain-packages/preview',{'package':missing},s,status=422)
        self.request('/admin/domain-packages',{'package':base},s,status=201)
        result=self.request('/admin/domain-packages',{'package':dependent},s,status=201)
        self.assertEqual(result['resolved_dependencies'],['shared-quality-vocabulary@1.2.0'])
        catalog=self.request('/admin/domain-packages',space=s)
        self.assertEqual([x['package_id'] for x in catalog['items']],
                         ['incoming-quality-flow','shared-quality-vocabulary'])
        schema=self.request('/knowledge/schema',space=s)
        self.assertEqual([x['id'] for x in schema['object_types']],['Inspection'])
        self.assertEqual([x['process_id'] for x in self.request('/process-definitions',space=s)['items']],
                         ['incoming-review'])
        self.assertEqual(len(catalog['versions']),2)

    def test_process_dynamic_form_is_required_and_typed(self):
        s=self.create('动态表单')
        package={'package_id':'dynamic-form','version':'1.0.0','name':'动态表单流程',
                 'fields':[{'id':'temperature','label':'温度','type':'number'},
                           {'id':'approved','label':'已确认','type':'boolean','required':False},
                           {'id':'observed_on','label':'观察日期','type':'date','required':False},
                           {'id':'note','label':'备注','type':'string','required':False}],
                 'rules':[{'id':'temperature-range','input_key':'temperature','input_type':'number',
                           'minimum':20,'maximum':30,'evidence_ids':['ev-temperature']}],
                 'processes':[{'id':'measure-flow','entry_step_id':'measure',
                               'steps':[{'id':'measure','type':'task','form_fields':['temperature','approved','observed_on','note'],
                                         'rule_ids':['temperature-range']},
                                        {'id':'done','type':'end'}],
                               'edges':[{'source':'measure','target':'done','outcome':'confirm'}]}]}
        self.request('/admin/domain-packages',{'package':package},s,status=201)
        instance=self.request('/process-instances',{'process_id':'measure-flow',
                'process_version':'measure-flow@1.0.0','context':{},'idempotency_key':'create-measure'},s,status=201)
        event={'event_id':'measure-missing','idempotency_key':'measure-missing','step_id':'measure',
               'source_system':'knowhub-local-ui','event_time':'2026-12-22T12:00:00Z',
               'expected_state_version':1,'payload':{'outcome':'confirm'}}
        self.request('/process-instances/'+instance['instance_id']+'/events',event,s,status=422)
        event.update(event_id='measure-invalid',idempotency_key='measure-invalid',payload={'outcome':'confirm','temperature':'warm'})
        self.request('/process-instances/'+instance['instance_id']+'/events',event,s,status=422)
        event.update(event_id='measure-invalid-boolean',idempotency_key='measure-invalid-boolean',
                     payload={'outcome':'confirm','temperature':24.5,'approved':'yes'})
        self.request('/process-instances/'+instance['instance_id']+'/events',event,s,status=422)
        event.update(event_id='measure-invalid-date',idempotency_key='measure-invalid-date',
                     payload={'outcome':'confirm','temperature':24.5,'observed_on':'2026-02-30'})
        self.request('/process-instances/'+instance['instance_id']+'/events',event,s,status=422)
        event.update(event_id='measure-valid',idempotency_key='measure-valid',
                     payload={'outcome':'confirm','temperature':24.5,'approved':True,
                              'observed_on':'2026-12-22','note':'checked'})
        result=self.request('/process-instances/'+instance['instance_id']+'/events',event,s,status=200)
        self.assertEqual(result['status'],'completed')
        self.assertTrue(result['rule_results'][0]['matched'])

    def test_ontology_builder_maps_documents_to_graph(self):
        s=self.create('本体建模')
        page=self.publish(s,'设备：CAM-X22 在工序中记录异常。')
        package={'package_id':'field-ontology','version':'1.0.0','name':'现场本体',
                 'object_types':[{'id':'Equipment','label':'设备',
                                  'properties':[{'id':'location','label':'位置','type':'string'},
                                                {'id':'critical','label':'关键设备','type':'boolean'}]},
                                 {'id':'Symptom','label':'异常现象','properties':[]}],
                 'relationship_types':[{'id':'HAS_SYMPTOM','label':'具有现象',
                                        'source_type':'Equipment','target_type':'Symptom'}]}
        self.request('/admin/domain-packages',{'package':package},s,status=201)
        equipment=self.request('/admin/ontology/objects',{
            'object_type':'Equipment','name':'CAM-X22','summary':'现场涂布设备','status':'confirmed',
            'properties':{'location':'涂布段','critical':True},'evidence_ids':page['evidence_ids']},s,status=201)
        symptom=self.request('/admin/ontology/objects',{
            'object_type':'Symptom','name':'涂布异常','status':'confirmed',
            'evidence_ids':page['evidence_ids'][:1]},s,status=201)
        relation=self.request('/admin/ontology/relations',{
            'relation_type':'HAS_SYMPTOM','source_id':equipment['object_id'],
            'target_id':symptom['object_id'],'review_status':'confirmed',
            'evidence_ids':page['evidence_ids'][:1]},s,status=201)
        model=self.request('/ontology/model',space=s)
        self.assertEqual(model['object_types'][0]['object_count'],1)
        self.assertEqual(model['relationship_types'][0]['relation_count'],1)
        self.assertIn(equipment['object_id'],[x['object_id'] for x in model['objects']])
        self.assertIn(symptom['object_id'],[x['object_id'] for x in model['objects']])
        graph=self.request('/ontology/objects/'+equipment['object_id']+'/neighbors',space=s)
        self.assertEqual(graph['neighbors'][0]['object']['object_id'],symptom['object_id'])
        bad={'object_type':'Equipment','name':'未绑定证据','status':'confirmed'}
        self.request('/admin/ontology/objects',bad,s,status=422)
        self.request('/admin/ontology/objects',{'object_id':equipment['object_id'],'name':'设备已修订',
                                                'status':'confirmed','properties':{'location':'涂布段','critical':True},
                                                'evidence_ids':page['evidence_ids']},s)
        self.assertEqual(self.request('/ontology/objects/'+equipment['object_id'],space=s)['name'],'设备已修订')

    def test_openui_app_runs_ontology_components(self):
        s=self.create('内嵌应用')
        page=self.publish(s,'设备：CAM-X22 的现场记录。')
        package={'package_id':'app-ontology','version':'1.0.0','name':'应用本体',
                 'object_types':[{'id':'Equipment','label':'设备','properties':[]}]}
        self.request('/admin/domain-packages',{'package':package},s,status=201)
        obj=self.request('/admin/ontology/objects',{'object_type':'Equipment','name':'CAM-X22',
                      'status':'confirmed','evidence_ids':page['evidence_ids']},s,status=201)
        app={'app_id':'field_quick_view','title':'现场速览','components':[
            {'id':'metrics','type':'kpi','title':'概览'},
            {'id':'objects','type':'objects','title':'设备对象','object_type':'Equipment'},
            {'id':'graph','type':'graph','title':'图谱'},
            {'id':'ask','type':'query','title':'现场问答'},
            {'id':'docs','type':'documents','title':'资料'}]}
        saved=self.request('/admin/openui/apps',app,s,status=201)
        self.assertEqual(saved['revision'],1)
        changed=dict(app,revision=1,description='更新')
        updated=self.request('/admin/openui/apps',changed,s)
        self.assertEqual(updated['revision'],2)
        view=self.request('/openui/apps/field_quick_view/data',space=s)
        self.assertEqual(view['app']['app_id'],'field_quick_view')
        self.assertEqual([x['object_id'] for x in view['components'][1]['items']],[obj['object_id']])
        self.assertEqual(view['components'][2]['objects'][0]['object_id'],obj['object_id'])
        reader=self.request('/admin/identities',dict(name='只读',kind='user',grants={s:'reader'}),status=201)
        self.request('/admin/openui/apps',changed,s,reader['token'],403)
        self.request('/openui/apps/field_quick_view/data',space=s,token=reader['token'])
