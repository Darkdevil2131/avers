from fastapi.testclient import TestClient
from pathlib import Path
from tempfile import TemporaryDirectory
from hashlib import sha256
from copy import deepcopy
import json
import sys
from ares.api import create_app
from ares.documents import parse_bioc
from ares.replay import replay_markdown

raw=Path(sys.argv[1]).read_bytes()
assert sha256(raw).hexdigest()=='224466256d9fb270c5c57d388aad307c044ee5a98e858bdc84633bc7406b198c'
data=parse_bioc(raw,'PMC6329418')
assert data['study_id']=='10.2196/10418'
with TemporaryDirectory() as d:
    app=create_app(Path(d)/'replay.sqlite',{'researcher':'a'*40,'outsider':'b'*40},auto_process=False)
    with TestClient(app,headers={'Authorization':'Bearer '+'a'*40}) as api:
        pid=api.post('/projects',json={'name':'Verified PMC BioC development replay'}).raise_for_status().json()['id']
        with app.state.storage.connect() as db:
            app.state.storage.add_source(db,pid,data,'researcher')
        scope=f'/projects/{pid}'
        checks={
          'reported': 'The iPhone recorded fewer mean daily steps than the pedometer.',
          'reversed': 'The iPhone recorded a higher mean daily step count than the pedometer.',
          'wrong_device': 'The accelerometer recorded fewer mean daily steps than the pedometer.',
          'wrong_population': 'Among adolescents, the iPhone recorded fewer mean daily steps than the pedometer.',
        }
        results={}
        for name,question in checks.items():
            claim=api.post(scope+'/claims',json={'statement':question,'fingerprint':{}}).raise_for_status().json()['id']
            run=api.post(scope+'/runs',json={'question':question,'claim_id':claim,'external':False,
                                            'mode':'evidence_only'}).raise_for_status().json()
            assert run['status']=='queued' and app.state.engine.run_once()
            url=scope+'/runs/'+run['id']
            assert api.get(url).raise_for_status().json()['status']=='completed'
            assert api.get(url+'/report',headers={'Authorization':'Bearer '+'b'*40}).status_code==404
            report=api.get(url+'/report').raise_for_status().json()
            bundle=api.get(url+'/replay.json').raise_for_status().json()
            assert replay_markdown(bundle)==api.get(url+'/report.md').raise_for_status().text
            assert report['assessment']=='inconclusive' and not report.get('claim_screen')
            leads=report['retrieval'].get('paired_body_results',[])
            assert bool(leads)==('--baseline' not in sys.argv and name in {'reported','reversed'})
            assert len(leads)<=1
            for lead in leads:
                a,b=lead['start_offset'],lead['end_offset']
                assert data['text'][a:b]==lead['quote'] and lead['archive_sha256']==sha256(raw).hexdigest()
                assert any(x['section']=='RESULTS' and x['kind']=='paragraph' and x['start']<=a<b<=x['end'] for x in data['document']['locations'])
                assert '9253 (SD 3787)' in lead['quote'] and '10,530 (SD 3490)' in lead['quote']
                invalid=deepcopy(bundle)
                c=next(x for x in invalid['report']['citations'] if x['label']==lead['citation'])
                c['source_trace']['format']='xml'
                try: replay_markdown(invalid)
                except ValueError as exc: assert 'BioC' in str(exc)
                else: raise AssertionError('Mismatched archive type should not replay')
            results[name]={'leads':leads,'findings':[(x['start_offset'],x['end_offset'],x['statement']) for x in report['findings']],
                           'status':report['assessment'],'review_disabled':not report.get('claim_screen')}
        print(json.dumps(results,indent=2))
