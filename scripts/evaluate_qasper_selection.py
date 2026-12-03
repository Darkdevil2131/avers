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
from ares import rationale_ranker, study_ranker
from ares.replay import verify_findings
from scripts.qasper_workload import SHA256, read_papers, select_cases



def diagnostic_offsets(case, citations, offered, eligible, final):
    """Trace annotated paragraph overlap through the selector on a single paper."""
    text = case['source']['text']
    gold = set()
    for paragraph in case['gold']:
        start = text.find(paragraph)
        while start != -1:
            gold.add((start, start + len(paragraph)))
            start = text.find(paragraph, start + 1)

    def verified_span(item, key):
        left = item['start_offset']
        right = left + len(item[key])
        if item.get('end_offset', right) != right or not 0 <= left < right <= len(text):
            raise ValueError('Diagnostic span has invalid offsets')
        if text[left:right] != item[key]:
            raise ValueError('Diagnostic span does not match the submitted paper')
        return left, right

    def annotated_sentences(items):
        bounds = [verified_span(item, 'statement') for item in items]
        return [(left, right) for left, right in bounds
                if any(a <= left < right <= b for a, b in gold)]

    passage_bounds = [verified_span(c, 'quote') for c in citations]
    passages = [(left, right) for left, right in passage_bounds
                if any(min(right, b) - max(left, a) >= 30 for a, b in gold)]
    final_spans = annotated_sentences(final)
    rank_one = annotated_sentences(final[:1])
    stages = {'retrieved_passage': passages, 'raw_sentence': annotated_sentences(offered),
              'eligible_sentence': annotated_sentences(eligible), 'final_three': final_spans,
              'rank_one': rank_one}
    # Sentence filters can only drop relevant spans, never introduce them.
    for before, after in zip(tuple(stages.values())[1:], tuple(stages.values())[2:]):
        if not set(after).issubset(before):
            raise ValueError('Diagnostic stages disagree on candidate offsets')
    if any(not any(a <= left < right <= b for a, b in passages)
           for left, right in stages['raw_sentence']):
        raise ValueError('Annotated sentence did not originate in an annotated passage')
    outcome = next((name for name, spans in stages.items() if not spans), 'matched_rank_one')
    return {'first_missed_stage': None if rank_one else outcome, 'matched_offsets': stages,
            'counts': {'retrieved_passage': len(citations), 'raw_sentence': len(offered),
                       'eligible_sentence': len(eligible), 'final_three': len(final)}}

def evaluate(cases, *, backfill_sparse=False, diagnostics=False, lexical_only=True,
             worker_policy=study_ranker.EXPANDED_POLICY, observer=None):
    counts, results = Counter(), []
    os.environ.update(ARES_LEXICAL_ONLY='1' if lexical_only else '0', ARES_FINDING_SELECTOR=worker_policy,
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
                replay = verify_findings(archive)
                assert replay['match'] and replay['model_identity_verified']
                if observer is not None:
                    observer(case, report)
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
                    eligible=[finding for finding, _ in rationale_ranker.feature_rows(
                        report['citations'],case['question'])]
                for name,findings in [('default',extract_for_report(report['citations'],case['question'])),
                                      ('v2',study_ranker.extract(report['citations'],case['question'])),
                                      ('v3',report['findings'] if worker_policy == study_ranker.EXPANDED_POLICY else
                                        study_ranker.extract_expanded(report['citations'],case['question']))]:
                    if diagnostics and name in {'v2','v3'}:
                        trace=diagnostic_offsets(case,report['citations'],offered,eligible,findings)
                        row.setdefault('stage_diagnostics',{})[name]=trace
                        miss=trace['first_missed_stage']
                        counts[f'{name}_outcome_{miss or "matched_rank_one"}']+=1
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
    parser.add_argument('--diagnostics', action='store_true', help='Trace offset-verified evidence for v2/v3.')
    parser.add_argument('--backfill', action='store_true', help='Enable bounded passage backfill.')
    parser.add_argument('--separate', action='store_true', help='Use the separate set of 30 papers.')
    args=parser.parse_args()
    cases=select_cases(read_papers(),60 if args.separate else 30)
    result=evaluate(cases[30:] if args.separate else cases,
                    backfill_sparse=args.backfill,diagnostics=args.diagnostics)
    with args.output.open('x') as stream:
        json.dump(result,stream,indent=2)
        stream.write('\n')
    print(json.dumps(result['totals'],sort_keys=True))


if __name__=='__main__':
    main()
