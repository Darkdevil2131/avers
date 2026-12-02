"""Train within-paper preferences on supervised studies and compare on two fixed corpora."""
import argparse
from collections import Counter
import json
import hashlib
import os
import secrets
from fastapi.testclient import TestClient
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from ares import rationale_ranker as base, study_ranker
from ares.api import create_app
from ares.replay import verify_findings
from benchmark_rationale_ranker import DIGEST, partitions, matches, rationales, seed
from evaluate_claim_review import additional_cases, request_json


def train(corpus, claims):
    contrasts = []
    for c in claims:
        gold = rationales(c,corpus)
        q = {w[:5] for w in base.words(c['claim']) if len(w) >= 5}
        for doc in c['evidence']:
            text = ' '.join(corpus[doc]['abstract'])
            cite = {'source_id':doc,'label':'S1','quote':text,'start_offset':0,'title':corpus[doc]['title']}
            pos, neg = [], []
            for finding, row in base.feature_rows([cite],c['claim']):
                values = study_ranker.features(finding,row,q,len(text))
                (pos if matches(finding,gold) else neg).append(np.array(values))
            contrasts.extend(p - n for p in pos for n in neg)
    rows = np.stack(contrasts)
    weights = np.zeros(rows.shape[1])
    for _ in range(450):
        gradient = -(rows.T @ (1 / (1 + np.exp(np.clip(rows @ weights,-40,40))))) / len(rows) + .015 * weights
        weights -= .6 * gradient
    return {'policy':study_ranker.POLICY,'features':list(study_ranker.FEATURES),'weights':weights.round(9).tolist(),
            'dataset_sha256':DIGEST,'training_claim_ids':sorted(c['id'] for c in claims),'pairs':len(contrasts)}


def compare(path, corpus, claims, docs):
    key = secrets.token_urlsafe(40)
    os.environ['ARES_FINDING_SELECTOR'] = study_ranker.POLICY
    app = create_app(path, {'reviewer': key}, auto_process=False)
    counts = Counter()
    cases = []
    with TestClient(app, headers={'Authorization': 'Bearer ' + key}) as api:
        pid = request_json(api.post, '/projects', json={'name':'Within-study ranking'})['id']
        seed(app.state.storage,pid,corpus,docs)
        root = f'/projects/{pid}/runs'
        for c in claims:
            gold = rationales(c,corpus)
            if not gold:
                continue
            rid = request_json(api.post, root, json={'question':c['claim'], 'mode':'evidence_only'})['id']
            assert app.state.engine.run_once()
            route = root + '/' + rid
            report = api.get(route+'/report').raise_for_status().json()
            cites = report['citations']
            assert report['execution']['finding_selection'] == study_ranker.POLICY
            if not counts['claims']:
                bundle = request_json(api.get, route+'/replay.json')
                assert verify_findings(bundle)['match']
            counts['claims'] += 1
            counts['retrieved'] += any(p['source_id'] in gold for p in cites)
            case = {'claim_id': c['id'], 'gold_documents': sorted(gold), 'selections': {}}
            for name,findings in [('linear',base.extract(cites,c['claim'])),('within_study',report['findings'])]:
                hits = [matches(item,gold) for item in findings]
                case['selections'][name] = [{'source_id': f['source_id'], 'start_offset': f['start_offset'],
                                              'end_offset': f['end_offset'], 'match': hit}
                                             for f, hit in zip(findings, hits, strict=True)]
                counts[name+'_first'] += bool(hits and hits[0])
                counts[name+'_any'] += any(hits)
                for item in findings:
                    text = ' '.join(corpus[item['source_id']]['abstract'])
                    assert text[item['start_offset']:item['end_offset']] == item['statement']
                    counts[name+'_spans'] += 1
            cases.append(case)
    return {'totals': dict(counts), 'cases': cases,
            'corpus_sha256': hashlib.sha256('\n'.join(docs).encode()).hexdigest()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--train',type=Path)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    os.environ['ARES_LEXICAL_ONLY'] = '1'
    corpus,training,train_docs,old,old_docs=partitions()
    if args.train:
        with args.train.open('x') as out:
            json.dump(train(corpus,training),out,indent=2)
            out.write('\n')
        return
    extra, extra_docs = additional_cases(corpus,train_docs,old)
    results = {'dataset_sha256': DIGEST, 'selector_sha256': study_ranker.load_model()[1], 'cohorts': {}}
    with TemporaryDirectory() as tmp:
        for name,claims,docs in [('reference',old,old_docs),('additional',extra,extra_docs)]:
            result = compare(Path(tmp)/(name+'.db'),corpus,claims,docs)
            results['cohorts'][name] = result
            print(name, json.dumps(result['totals'], sort_keys=True))
    if args.output:
        with args.output.open('x') as out:
            json.dump(results, out, indent=2)
            out.write('\n')


if __name__ == '__main__':
    main()
