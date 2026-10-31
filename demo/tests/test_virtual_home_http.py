"""Local HTTP acceptance; no CodeArts, cloud, firmware or physical actions."""
import http.client
import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from tools.personalization.app import PersonalizationApp
from tools.personalization.domain import AppError
from tools.personalization.planner import LocalPlanner
from tools.personalization.server import PersonalizationServer
from tools.personalization.store import MemoryStore
from tools.personalization.virtual_home import VirtualHome, ROOMS


class VirtualHTTPTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        store=MemoryStore(Path(self.temp.name)/'memory.sqlite')
        self.users=[{'id':'virtual-'+letter,'label':'TEST '+letter,'token':letter*40,'device_ids':[r['device_id'] for r in ROOMS]} for letter in 'ab']
        self.server=PersonalizationServer(('127.0.0.1',0),PersonalizationApp(store,LocalPlanner(),VirtualHome(store)),self.users,True)
        self.server.development.root=Path(self.temp.name)
        self.worker=threading.Thread(target=self.server.serve_forever,daemon=True)
        self.worker.start()

    def tearDown(self):
        self.server.shutdown();self.server.server_close();self.worker.join();self.temp.cleanup()

    def call(self,path,method='GET',body=None,token=None,extra=None):
        connection=http.client.HTTPConnection('127.0.0.1',self.server.server_port,timeout=10)
        headers={'Authorization':'Bearer '+(token or self.users[0]['token']),'Content-Type':'application/json'}
        headers.update(extra or {})
        connection.request(method,path,body=None if body is None else json.dumps(body).encode(),headers=headers)
        response=connection.getresponse();status=response.status;raw=response.read();connection.close()
        return status,raw

    def test_assets_and_modes_are_served_without_external_assets(self):
        for path in ['/','/app.js','/cockpit.js','/cockpit.css','/graph.js','/network.js','/floorplan.js','/development.js']:
            self.assertEqual(self.call(path)[0],200)
        status,data=self.call('/network.js')
        self.assertIn(b'homeNetwork',data)
        status,data=self.call('/health')
        self.assertEqual(json.loads(data)['mode'],'virtual_home')

    def test_insights_route_shares_assets_and_contains_separate_page(self):
        for path in ('/insights','/insights.html'):
            status,body=self.call(path)
            self.assertEqual(status,200)
            self.assertIn(b'id="insights-page"',body)
            self.assertIn(b'data-page="home"',body)
            self.assertIn(b'./network.js',body)

    def test_memory_example_source_is_explicit_read_only_and_authenticated(self):
        self.server.simulation_examples={'nodes': [], 'dataset': {'source': 'SIMULATED', 'label': 'TEST ONLY'}}
        self.assertEqual(self.call('/api/v1/memory-graph?source=simulated', token='wrong')[0], 401)
        status, raw=self.call('/api/v1/memory-graph?source=simulated')
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(raw)['dataset']['source'], 'SIMULATED')
        current=json.loads(self.call('/api/v1/memory-graph?source=current')[1])
        self.assertEqual(current['dataset']['source'], 'CURRENT_RESIDENT')
        for query in ('source=other-owner', 'source=simulated&source=current', 'source=simulated&owner=virtual-b'):
            self.assertEqual(self.call('/api/v1/memory-graph?'+query)[0], 400)
        self.assertEqual(self.call('/api/v1/memory-graph?source=simulated', 'POST', {})[0], 404)
        self.assertEqual(json.loads(self.call('/api/v1/memories')[1])['memories'], [])

    def test_missing_examples_are_not_replaced_with_resident_records(self):
        self.server.simulation_examples=None
        status, raw=self.call('/api/v1/memory-graph?source=simulated')
        self.assertEqual(status, 503)
        self.assertEqual(json.loads(raw)['code'], 'EXAMPLES_UNAVAILABLE')
        self.assertEqual(self.call('/api/v1/home')[0], 200)

    def test_development_readiness_does_not_start_a_job(self):
        with patch.object(self.server.development, 'readiness', return_value={'state':'AUTH_REQUIRED','can_start':False}) as check:
            self.assertEqual(self.call('/api/v1/development/readiness', token='wrong')[0], 401)
            check.assert_not_called()
            status, raw=self.call('/api/v1/development/readiness')
            self.assertEqual(status, 200)
            self.assertFalse(json.loads(raw)['can_start'])
        self.assertEqual(json.loads(self.call('/api/v1/development/jobs')[1])['jobs'], [])

    def test_public_schema_limits_active_inventory_to_thirty(self):
        import jsonschema
        from tools.personalization.household import DEVICES
        self.server.identities[0]['device_ids']=[d['device_id'] for d in DEVICES]
        data=json.loads(self.call('/api/v1/home')[1])
        schema=json.loads(Path('book/contracts/virtual-home.schema.json').read_text(encoding='utf-8'))
        validator=jsonschema.Draft202012Validator({**schema,'$ref':'#/$defs/household'})
        validator.validate(data)
        self.assertEqual(len(data['devices']),30)
        data['devices'].append(dict(data['devices'][0]))
        with self.assertRaises(jsonschema.ValidationError):
            validator.validate(data)

    def test_home_requires_identity_and_filters_device_scope(self):
        self.assertEqual(self.call('/api/v1/home',token='wrong')[0],401)
        self.assertEqual(json.loads(self.call('/api/v1/home')[1])['source'],'SIMULATED')
        self.server.identities[0]['device_ids']=[ROOMS[0]['device_id']]
        self.assertEqual(len(json.loads(self.call('/api/v1/home')[1])['rooms']),1)

    def test_new_multi_device_habit_http_storage_recall_and_owner_isolation(self):
        from tools.personalization.household import DEVICES
        self.server.identities[0]['device_ids']=[d['device_id'] for d in DEVICES]
        before=json.loads(self.call('/api/v1/home')[1])['devices']
        body={'request_id':'http-arrival-teach','session_id':'http-arrival','text':'养成一个习惯，每次我回家就打开客厅灯，空调调到26摄氏度，打开音响开始放音乐。'}
        status,raw=self.call('/api/v1/requests','POST',body)
        candidate=json.loads(raw)
        self.assertEqual(status,202,raw)
        self.assertEqual(candidate['kind'],'routine_memory')
        self.assertEqual(len(candidate['candidate']['actions']),3)
        self.assertEqual(self.call('/api/v1/authorizations','POST',{'request_id':body['request_id'],'approved':True})[0],200)
        self.assertEqual(json.loads(self.call('/api/v1/home')[1])['devices'],before)
        self.assertEqual(json.loads(self.call('/api/v1/memories',token=self.users[1]['token'])[1])['memories'],[])
        status,raw=self.call('/api/v1/requests','POST',{'request_id':'http-arrival-use','session_id':'http-arrival','text':'我回家了'})
        self.assertEqual(status,202,raw)
        self.assertEqual(json.loads(raw)['kind'],'appliance_action')
        status,raw=self.call('/api/v1/authorizations','POST',{'request_id':'http-arrival-use','approved':True})
        self.assertEqual(json.loads(raw)['status'],'SUCCESS',raw)
        graph=json.loads(self.call('/api/v1/memory-graph?source=current')[1])
        self.assertEqual(graph['scene_count'],1)
        self.assertEqual(graph['episode_count'],1)

    def test_cross_origin_and_host_rejected(self):
        self.assertEqual(self.call('/api/v1/home',extra={'Origin':'https://untrusted.invalid'})[0],403)
        self.assertEqual(self.call('/api/v1/home',extra={'Host':'untrusted.invalid'})[0],403)

    def test_explicit_public_proxy_origin_does_not_allow_other_origins(self):
        self.server.public_origin='https://home.example.invalid'
        self.assertEqual(self.call('/api/v1/home',extra={'Origin':'https://home.example.invalid'})[0],200)
        self.assertEqual(self.call('/api/v1/home',extra={'Origin':'https://untrusted.invalid'})[0],403)
        self.assertEqual(self.call('/api/v1/home',extra={'Host':'home.example.invalid'})[0],403)

    def test_experience_totals_and_graph_projection_metadata(self):
        import jsonschema
        schema=json.loads(Path('book/contracts/personalization.schema.json').read_text(encoding='utf-8'))
        collection=json.loads(self.call('/api/v1/experiences')[1])
        jsonschema.Draft202012Validator({**schema,'$ref':'#/$defs/learning'}).validate(collection)
        self.assertEqual(collection['episode_count'],0)
        self.assertEqual(collection['returned_episode_count'],0)
        graph=json.loads(self.call('/api/v1/memory-graph')[1])
        self.assertEqual(graph['projected_episode_count'],0)

    def test_direct_action_authorization_and_task_recovery(self):
        body={'request_id':'http-task','session_id':'session','device_id':ROOMS[0]['device_id'],'text':'开灯'}
        status,raw=self.call('/api/v1/requests','POST',body)
        self.assertEqual(status,202);self.assertEqual(json.loads(raw)['status'],'PENDING_AUTHORIZATION')
        self.assertEqual(json.loads(self.call('/api/v1/home')[1])['rooms'][0]['power'],'OFF')
        status,raw=self.call('/api/v1/authorizations','POST',{'request_id':'http-task','approved':True})
        self.assertEqual(json.loads(raw)['outcome'],'VerifiedVirtualState')
        restored=json.loads(self.call('/api/v1/tasks?request_id=http-task')[1])
        self.assertEqual(restored['status'],'SUCCESS')
        self.assertEqual(self.call('/api/v1/tasks?request_id=http-task',token=self.users[1]['token'])[0],404)

    def test_development_has_explicit_start_and_blocked_state(self):
        self.assertEqual(self.call('/api/v1/development/jobs','POST',{'request_id':'job','capability':'brightness','approved':False})[0],400)
        with patch('tools.personalization.development.codearts_environment',side_effect=AppError('TEST FIXTURE: missing config',409,'CODEARTS_AUTH_REQUIRED')):
            status,raw=self.call('/api/v1/development/jobs','POST',{'request_id':'job','capability':'brightness','approved':True})
        self.assertEqual(status,202);self.assertEqual(json.loads(raw)['status'],'BLOCKED')
        self.assertEqual(len(json.loads(self.call('/api/v1/development/jobs',token=self.users[1]['token'])[1])['jobs']),0)
        self.assertEqual(self.call('/api/v1/development/jobs/job/activation','POST',{'approved':True})[0],409)

    def test_scene_memory_unchanged_in_preview(self):
        # The legacy no-device service must still have its original mode and behavior.
        app=PersonalizationApp(self.server.app.store,LocalPlanner())
        self.assertEqual(app.mode,'preview')
        task=app.submit({'id':'preview','device_ids':[]},{'request_id':'teach','session_id':'p','text':'记住，阅读时保持开灯，结束后恢复自动，回答简短。'})
        self.assertEqual(task['status'],'PENDING_CONFIRMATION')

    def test_virtual_home_and_blocked_job_match_schemas(self):
        import jsonschema
        root=Path(__file__).resolve().parents[2]
        schema=json.loads((root/'book/contracts/virtual-home.schema.json').read_text(encoding='utf-8'))
        jsonschema.Draft202012Validator.check_schema(schema)
        jsonschema.validate(json.loads(self.call('/api/v1/home')[1]),schema)
        with patch('tools.personalization.development.codearts_environment',side_effect=AppError('TEST FIXTURE',409,'CODEARTS_AUTH_REQUIRED')):
            job=json.loads(self.call('/api/v1/development/jobs','POST',{'request_id':'schema-job','capability':'brightness','approved':True})[1])
        jsonschema.validate(job,{'$ref':'#/$defs/development_job','$defs':schema['$defs']})

    def test_virtual_episode_matches_personalization_schema(self):
        import jsonschema
        app=self.server.app;identity={k:v for k,v in self.users[0].items() if k!='token'}
        task=app.submit(identity,{'request_id':'teach','session_id':'scene','device_id':ROOMS[0]['device_id'],'text':'记住，阅读时保持开灯，结束后恢复自动，回答简短。'})
        app.authorize(identity,{'request_id':'teach','approved':True})
        task=app.submit(identity,{'request_id':'apply','session_id':'scene','device_id':ROOMS[0]['device_id'],'text':'我要看会儿书，帮我准备一下。'})
        app.authorize(identity,{'request_id':'apply','approved':True})
        episode=app.store.learning(identity['id'])['episodes'][0]
        schema=json.loads((Path(__file__).resolve().parents[2]/'book/contracts/personalization.schema.json').read_text(encoding='utf-8'))
        jsonschema.validate(episode,{'$ref':'#/$defs/episode','$defs':schema['$defs']})


if __name__=='__main__':unittest.main()
