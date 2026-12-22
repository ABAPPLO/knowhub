import json
import tempfile
import threading
import unittest
from http.client import HTTPConnection
from pathlib import Path
import app

class MvpTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp=tempfile.TemporaryDirectory()
        cls.server=app.build(Path(cls.temp.name)/'test.sqlite3',demo=True)
        cls.thread=threading.Thread(target=cls.server.serve_forever,daemon=True)
        cls.thread.start()
        cls.agent=next(k for k,v in cls.server.users.items() if v=='troubleshoot-agent')
        cls.monitor=next(k for k,v in cls.server.users.items() if v=='monitoring-demo')
        cls.cookie='kh='+cls.server.session

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(2)
        cls.temp.cleanup()

    def call(self,method,path,data=None,identity=None):
        headers={} if identity=='console' else {'Authorization':identity or self.agent}
        if identity is None or identity=='console': headers['Cookie']=self.cookie
        if data is not None: headers['Content-Type']='application/json'
        conn=HTTPConnection('127.0.0.1',self.server.server_port)
        body=json.dumps(data,ensure_ascii=False).encode('utf-8') if data is not None else None
        conn.request(method,'/api/v1'+path,body,headers)
        res=conn.getresponse()
        raw=res.read()
        result=(res.status,json.loads(raw) if raw else None)
        conn.close()
        return result

    def test_ui_and_health(self):
        c=HTTPConnection('127.0.0.1',self.server.server_port)
        c.request('GET','/')
        r=c.getresponse()
        self.assertEqual(r.status,200)
        self.assertIn(b'/ui.js',r.read())
        self.assertEqual(self.call('GET','/health')[1]['mode'],'local-demo')

    def test_query_evidence_reference_scope(self):
        status,r=self.call('POST','/knowledge/query',{'query':'NC-WT-02 A1_02','context':{'factory_id':'F-DEMO'},'include_graph':True})
        self.assertEqual(status,200)
        self.assertEqual(r['result_status'],'answered')
        self.assertEqual(r['matched_step_id'],'A1_02')
        self.assertTrue(r['candidate_causes'])
        self.assertTrue(r['relations'])
        self.assertEqual(self.call('GET','/knowledge/evidence/'+r['evidence'][0]['evidence_id'])[0],200)
        self.assertEqual(self.call('GET','/agent-memory/query-references/'+r['query_reference_id'])[0],200)
        self.assertEqual(self.call('GET','/agent-memory/query-references/'+r['query_reference_id'],identity=self.monitor)[0],403)
        self.assertEqual(self.call('POST','/knowledge/query',{'query':'A1_02','context':{'equipment_id':'unknown'}})[1]['result_status'],'not_found')

    def test_no_match_and_threshold_conflict(self):
        self.assertEqual(self.call('POST','/knowledge/query',{'query':'unrelated atmospheric pressure sensor'})[1]['result_status'],'not_found')
        r=self.call('POST','/knowledge/query',{'query':'0.5 mm'})[1]
        self.assertEqual(r['result_status'],'conflict')
        self.assertEqual(len(r['evidence']),2)

    def test_process_idempotency_conflict_and_version(self):
        d={'process_id':'flow-NC-WT-02','process_version':'NC-WT-02@1.0.0','context':{},'idempotency_key':'test-create'}
        code,i=self.call('POST','/process-instances',d)
        self.assertEqual(code,201)
        self.assertEqual(self.call('POST','/process-instances',d)[1]['instance_id'],i['instance_id'])
        self.assertEqual(self.call('POST','/process-instances',{**d,'context':{'factory_id':'different'}})[0],409)
        e={'event_id':'test-event','source_system':'troubleshoot-agent','event_time':'2026-12-21T00:00:00Z','expected_state_version':1,'idempotency_key':'test-event-key','step_id':'ENTRY','payload':{'outcome':'pass'}}
        path='/process-instances/'+i['instance_id']+'/events'
        self.assertEqual(self.call('POST',path,e)[0],200)
        self.assertTrue(self.call('POST',path,e)[1]['duplicate'])
        self.assertEqual(self.call('POST',path,{**e,'payload':{'outcome':'miss'}})[0],409)
        self.assertEqual(self.call('POST',path,{**e,'event_id':'stale','idempotency_key':'stale'})[0],409)

    def test_alarm_dedup_and_monitor_scope(self):
        a={'source_system':'monitoring-demo','source_event_id':'test-alarm','idempotency_key':'test-alarm-key','event_time':'2026-12-21T00:00:00Z','alarm_code':'WELD-DEMO','equipment_id':'eq-demo-01'}
        self.assertEqual(self.call('POST','/ingestion/alarms',a,self.monitor)[0],202)
        self.assertEqual(self.call('POST','/ingestion/alarms',a,self.monitor)[1]['ingest_status'],'duplicate')
        self.assertEqual(self.call('POST','/ingestion/alarms',{**a,'alarm_code':'different'},self.monitor)[0],409)
        self.assertEqual(self.call('POST','/knowledge/query',{'query':'A1_02'},self.monitor)[0],403)

    def test_import_publish_search_and_withdraw(self):
        _,d=self.call('POST','/admin/import',{'source_name':'manual.md','text':'# Leak Test\n\nPneumatic testing detected a leak. Verify the part batch and recorded test pressure.'},identity='console')
        self.assertEqual(self.call('POST','/knowledge/query',{'query':'Pneumatic leak pressure'})[1]['result_status'],'not_found')
        saved=self.call('PUT','/admin/pages/'+d['page_id'],{**d,'revision':d['revision'],'filters':{},'links':[]},identity='console')[1]
        code,p=self.call('POST','/admin/pages/'+d['page_id']+'/publish',{'note':'reviewed','revision':saved['revision']},identity='console')
        self.assertEqual(code,200)
        self.assertEqual(self.call('POST','/knowledge/query',{'query':'Pneumatic leak pressure'})[1]['result_status'],'answered')
        ref=self.call('POST','/agent-memory/query-references',{'object_ids':[d['page_id']],'evidence_ids':p['evidence_ids']})[1]
        self.assertEqual(self.call('POST','/admin/pages/'+d['page_id']+'/withdraw',{'note':'withdraw test'},identity='console')[0],200)
        self.assertEqual(self.call('POST','/knowledge/query',{'query':'Pneumatic leak pressure'})[1]['result_status'],'not_found')
        self.assertEqual(self.call('GET','/agent-memory/query-references/'+ref['reference_id'])[0],410)

    def test_document_extractors(self):
        from content import extract
        html=b'<head>secret</head><h1>Title</h1><script>x</script><p>Body</p>'
        self.assertIn('Title',extract('a.html',html)[1])
        y=b'title: Test\nnodes:\n  A1_02:\n    description: Check\n'
        self.assertIn('/nodes/A1_02',str(extract('a.yaml',y)))
        with self.assertRaises(ValueError): extract('a.pdf',b'bad')

    def test_invalid_json_and_service_identity(self):
        c=HTTPConnection('127.0.0.1',self.server.server_port)
        c.request('POST','/api/v1/knowledge/query',b'no-json',{'Authorization':self.agent,'Content-Type':'application/json'})
        self.assertEqual(c.getresponse().status,400)
        self.assertEqual(self.call('GET','/process-instances',identity=self.monitor)[0],403)


    def test_sample_replay(self):
        calls=json.loads((app.ROOT/'examples/nc-wt-02/requests.json').read_text(encoding='utf-8-sig'))['calls']
        ref=iid=None
        for i,c in enumerate(calls):
            path=c['path'].removeprefix('/api/v1').replace('pi-demo-01',iid or 'pi-demo-01').replace('qr-demo-01',ref or 'qr-demo-01')
            other=next(k for k,v in self.server.users.items() if v=='mes-demo')
            status,r=self.call(c['method'],path,c['request'],other if i==len(calls)-1 else None)
            self.assertEqual(status,c['http_status'],(i,path,r))
            if i==0:
                self.assertEqual(r['matched_step_id'],'A1_02')
                ref=r['query_reference_id']
            if path=='/process-instances':
                iid=r['instance_id']
            for k in ('state_version','current_step_id','status','blocked_reason'):
                if k in c['response']:
                    self.assertEqual(r[k],c['response'][k])
        self.assertEqual(len(self.call('GET','/process-instances/'+iid+'/timeline')[1]['events']),7)

    def test_graph_and_access(self):
        path='/ontology/objects/A1_02/neighbors'
        n=self.call('GET',path+'?depth=2')[1]['neighbors']
        self.assertTrue(any(x['level']==2 for x in n))
        self.assertEqual(self.call('GET',path+'?depth=3')[0],422)
        self.assertEqual(self.call('GET',path,identity='Bearer invalid')[0],401)
        self.assertEqual(self.call('GET','/admin/reviews')[0],403)
        self.assertEqual(self.call('GET','/admin/pages/draft-review',identity='console')[0],200)

if __name__=='__main__':
    unittest.main(verbosity=2)
