import base64
import io
import json
import os
import threading
import unittest
import wave
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from unittest.mock import patch
from PIL import Image
import test_mvp
import studio


class StudioTest(unittest.TestCase):
    setUpClass=classmethod(test_mvp.MvpTest.setUpClass.__func__)
    tearDownClass=classmethod(test_mvp.MvpTest.tearDownClass.__func__)
    call=test_mvp.MvpTest.call

    def admin(self,path,body=None,code=200,method=None):
        status,data=self.call(method or ('GET' if body is None else 'POST'),path,body,'console')
        self.assertEqual(status,code,str(data)[:300])
        return data

    def runq(self,**d):
        return self.admin('/knowledge/search',{'query':'A1_02 极柱表面',**d})

    def test_modes_and_scoring(self):
        a=self.runq(mode='search',keyword=100,rerank=False)
        self.assertFalse(a['sentences'])
        self.assertEqual(a['hits'][0]['score'],a['hits'][0]['keyword'])
        b=self.runq(mode='flow',keyword=0,rerank=False,top_k=2)
        self.assertEqual(b['hits'][0]['score'],b['hits'][0]['vector'])
        self.assertIn('A1_02',b['hits'][0]['objects'])
        c=self.runq(mode='plan')
        self.assertTrue(c['relations'])
        self.assertTrue(c['sentences'])
        self.assertTrue(any(s['name']=='关系扩展 2' for s in c['stages']))
        self.admin('/knowledge/search',dict(query='A1_02',mode='graph',spaces=['不存在']),403)
        self.assertEqual(self.runq(context={'factory_id':'OTHER'})['hits'],[])
        for invalid in [{'mode':'invalid'},{'keyword':101},{'top_k':0},{'spaces':'x'},{'rerank':'no'}]:
            self.admin('/knowledge/search',dict(query='偏焊',**invalid),422)

    def test_trace_annotation_and_evaluation(self):
        r=self.runq(query='0.50 mm 如何返工？')
        self.assertEqual(r['status'],'conflict')
        self.assertEqual(r['sentences'][0]['citations'],[1,2])
        self.assertEqual(len(self.runq(query='0.50 mm 如何返工？',top_k=1)['hits']),2)
        self.assertEqual(self.admin('/admin/studio/trace/'+r['trace_id']),r)
        self.assertEqual(self.call('GET','/admin/studio/trace/'+r['trace_id'])[0],403)
        self.admin('/agent-memory/query-references/'+r['query_reference_id'])
        self.admin('/admin/studio/overview')
        bad=dict(trace_id=r['trace_id'],expected=['unknown'])
        self.admin('/admin/studio/case',bad,422)
        case=self.admin('/admin/studio/case',dict(bad,expected=[h['evidence_id'] for h in r['hits'][:2]]),201)
        report=self.admin('/admin/studio/evaluate',{},201)
        self.assertGreaterEqual(report['recall'],.8)
        self.assertLessEqual(report['citation_accuracy'],1)
        self.admin('/admin/studio/remove',dict(id=case['id']))

    def test_media_wiki_entities_and_withdraw(self):
        raw=io.BytesIO()
        Image.new('RGB',(32,16),'red').save(raw,format='PNG')
        data=base64.b64encode(raw.getvalue()).decode()
        p=self.admin('/admin/import',{'source_name':'camera.png','base64':data,
                     'caption':'设备：CAM-X99\n工序：极柱表面检测','space':'制造工艺'},201)
        pid=p['page_id']
        self.assertFalse(any(h['page_id']==pid for h in self.runq(query='CAM-X99')['hits']))
        proposal=self.admin('/admin/assets/entities/'+pid)['items'][0]
        self.assertEqual(proposal['name'],'CAM-X99')
        self.admin('/admin/pages/'+pid,{'entities':[0]},method='PUT')
        self.admin('/admin/pages/'+pid+'/publish',{})
        entities=[o for o in self.admin('/ontology/objects')['items'] if o.get('source_page')==pid]
        self.assertEqual(len(entities),1)
        self.assertEqual(self.admin('/admin/assets/similar',dict(base64=data))['items'][0]['similarity'],1)
        w=self.admin('/admin/assets/wiki',dict(topic='极柱表面',pages=['NC-WT-02',pid]),201)
        self.assertEqual(len(w['parents']),2)
        self.admin('/admin/pages/'+w['page_id']+'/publish',{})
        r=self.runq(spaces=['制造工艺'],query='极柱表面',top_k=20)
        self.assertEqual({i['space'] for i in r['hits']},{'制造工艺'})
        self.admin('/admin/pages/'+pid+'/withdraw',{})
        self.admin('/admin/studio/trace/'+r['trace_id'],code=410)
        self.admin('/knowledge/pages/'+w['page_id'],code=404)
        self.admin('/ontology/objects/'+entities[0]['object_id'],code=404)

    def test_manual_audio(self):
        f=io.BytesIO()
        with wave.open(f,'wb') as audio:
            audio.setparams((1,2,16000,0,'NONE',''))
            audio.writeframes(bytes(64000))
        data=dict(source_name='sample.wav',base64=base64.b64encode(f.getvalue()).decode(),caption='00:01 振动异响')
        p=self.admin('/admin/import',data,201)
        e=self.admin('/admin/evidence/'+p['evidence_ids'][0])
        self.assertEqual(e['locator'],'1 s')
        self.assertEqual(e['excerpt'],'振动异响')
        path='/admin/pages/'+p['page_id']
        self.admin(path+'/publish',{})
        self.admin(path+'/revise',{},201)
        corrected=self.admin(path,dict(body='校对音轨异响'),method='PUT')
        eid=corrected['evidence_ids'][0]
        self.admin('/knowledge/evidence/'+eid,code=404)
        self.admin(path+'/publish',{})
        self.admin('/knowledge/evidence/'+e['evidence_id'],code=404)
        new=self.admin('/knowledge/evidence/'+eid)
        self.assertEqual(new['corrected_from'],e['evidence_id'])
        self.assertEqual(new['locator'],'1 s')
        self.assertEqual(self.runq(query='校对音轨异响')['hits'][0]['evidence_id'],eid)
        self.admin(path+'/withdraw',{})

    def test_wiki_scope_and_deduplication(self):
        w=self.admin('/admin/assets/wiki',dict(topic='极柱',pages=['NC-WT-02']),201)
        path='/admin/pages/'+w['page_id']
        self.admin(path,dict(filters={}),method='PUT')
        self.admin(path+'/publish',{},422)
        self.admin(path,dict(filters=w['filters']),method='PUT')
        self.admin(path+'/publish',{})
        hits=self.runq(query='极柱',top_k=20)['hits']
        self.assertEqual(len(hits),len({h['evidence_id'] for h in hits}))
        self.assertTrue(self.runq(query='极柱',spaces=['制造工艺'])['hits'])
        self.admin(path+'/withdraw',{})

    def test_minimum_budget_settings(self):
        try:
            self.admin('/admin/studio/settings',dict(studio.LIMITS,max_k=2))
            self.assertEqual(self.runq()['config']['top_k'],2)
            self.admin('/admin/studio/evaluate',dict(top_k=1),201)
        finally:
            self.admin('/admin/studio/settings',studio.LIMITS)

    def test_model_pair_with_local_endpoints(self):
        class Demo(BaseHTTPRequestHandler):
            def do_POST(self):
                d=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                answer=d['model']+' [1]'
                self.send_response(200)
                self.end_headers()
                self.wfile.write(json.dumps({'choices':[{'message':{'content':answer}}]}).encode())
        r=self.runq()
        with ThreadingHTTPServer(('127.0.0.1',0),Demo) as srv:
            threading.Thread(target=srv.serve_forever,daemon=True).start()
            url=f'http://127.0.0.1:{srv.server_port}/chat'
            env={f'KNOWHUB_{k}_{name}':value for k in 'AB' for name,value in [('URL',url),('MODEL',k),('KEY','')]}
            with patch.dict(os.environ,env):
                self.admin('/admin/studio/models',dict(trace_id=r['trace_id']),422)
                result=self.admin('/admin/studio/models',dict(trace_id=r['trace_id'],confirm=True))
                self.assertEqual([x['answer'] for x in result['items']],['A [1]','B [1]'])
            srv.shutdown()

    def test_application_access(self):
        mes=next(k for k,v in self.server.users.items() if v=='mes-demo')
        body=dict(query='A1_02',mode='graph')
        code,r=self.call('POST','/knowledge/search',body,mes)
        self.assertEqual(code,200)
        path='/agent-memory/query-references/'+r['query_reference_id']
        self.assertEqual(self.call('GET',path,None,mes)[0],200)
        self.assertEqual(self.call('GET',path,None,self.agent)[0],403)
        self.assertEqual(self.call('POST','/knowledge/search',body,self.monitor)[0],403)
        self.assertEqual(self.call('GET','/admin/studio/overview',None,mes)[0],403)

    def test_budget(self):
        try:
            self.admin('/admin/studio/settings',dict(studio.LIMITS,price=1.2,monthly_budget=1))
            self.admin('/knowledge/search',dict(query='NC-WT-02'),429)
            self.admin('/knowledge/query',dict(query='NC-WT-02'))
        finally:
            self.admin('/admin/studio/settings',studio.LIMITS)
