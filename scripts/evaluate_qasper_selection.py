"""Compare exact-span selectors on fixed full-text NLP papers; no generated answers or inference."""
import argparse
from collections import Counter
import json
import os
from pathlib import Path
import secrets
from tempfile import TemporaryDirectory

from fastapi.testclient import TestClient
from ares.agents import extract_for_report, finding_candidates
from ares.api import create_app
from ares import study_ranker
from ares.replay import verify_findings
from qasper_workload import SHA256, read_papers, select_cases


def evaluate(cases, *, backfill_sparse=False, diagnostics=False, lexical_only=True):
    counts, results = Counter(), []
    os.environ.update(ARES_LEXICAL_ONLY='1' if lexical_only else '0', ARES_FINDING_SELECTOR=study_ranker.EXPANDED_POLICY,
                      ARES_CLAIM_REVIEW='off')
    with TemporaryDirectory() as tmp:
        for i,case in enumerate(cases):
            key=secrets.token_urlsafe(40)
            app=create_app(Path(tmp)/f'{i}.db',{'reader':key},auto_process=False)
            app.state.engine.passage_backfill=backfill_sparse
            with TestClient(app,headers={'Authorization':'Bearer '+key}) as api:
                pid=api.post('/projects',json={'name':'Full-text selection comparison'}).raise_for_status().json()['id']
                root='/projects/'+pid
                api.post(root+'/sources',json=case['source']).raise_for_status()
                rid=api.post(root+'/runs',json={'question':case['question'],'mode':'evidence_only'}).raise_for_status().json()['id']
                assert app.state.engine.run_once()
                report=api.get(root+'/runs/'+rid+'/report').raise_for_status().json()
                archive=api.get(root+'/runs/'+rid+'/replay.json').raise_for_status().json()
                assert verify_findings(archive)['match']
                assert report['assessment']=='inconclusive'
                if not lexical_only:
                    assert report['retrieval']['mode']=='hybrid' and report['retrieval']['dense_available']
                row={'paper_id':case['paper_id'],'question_id':case['question_id'],'selections':{}}
                counts['questions']+=1
                if diagnostics:
                    offered=finding_candidates(report['citations'],case['question'])
                    covered=any(f['statement'] in paragraph for f in offered for paragraph in case['gold'])
                    counts['candidate_evidence_available']+=covered
                    counts['retrieved_passages']+=len(report['citations'])
                    row['candidate_evidence_available']=covered
                    row['retrieval']=report['retrieval']
                for name,findings in [('default',extract_for_report(report['citations'],case['question'])),
                                      ('v2',study_ranker.extract(report['citations'],case['question'])),
                                      ('v3',report['findings'])]:
                    hits=[any(f['statement'] in paragraph for paragraph in case['gold']) for f in findings]
                    counts[name+'_first']+=bool(hits and hits[0])
                    counts[name+'_any']+=any(hits)
                    counts[name+'_spans']+=len(findings)
                    row['selections'][name]=[{'start_offset':f['start_offset'],'end_offset':f['end_offset'],
                        'match':hit} for f,hit in zip(findings,hits,strict=True)]
                    for f in findings:
                        assert case['source']['text'][f['start_offset']:f['end_offset']]==f['statement']
                results.append(row)
    return {'dataset_sha256':SHA256,'selector_sha256':study_ranker.load_expanded_model()[1],
            'scope':'30 fixed reader questions; one full-text NLP paper per project. Evidence overlap, not answer correctness or inference load.',
            'totals':dict(counts),'cases':results}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    result=evaluate(select_cases(read_papers(),30))
    with args.output.open('x') as stream:
        json.dump(result,stream,indent=2)
        stream.write('\n')
    print(json.dumps(result['totals'],sort_keys=True))


if __name__=='__main__':
    main()
