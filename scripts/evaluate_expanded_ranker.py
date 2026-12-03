"""Fixed expanded-training experiment; evaluation studies and duplicate texts stay excluded."""
import argparse
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import secrets
from tempfile import TemporaryDirectory

from fastapi.testclient import TestClient
from ares import study_ranker
from ares.api import create_app
from ares.replay import verify_findings
from benchmark_rationale_ranker import DIGEST, load_corpus, matches, partitions, rationales, seed, train_model
from evaluate_claim_review import additional_cases, request_json
from evaluate_study_ranker import train as train_sentences


def split():
    corpus, _, training_docs, reference, reference_docs = partitions()
    additional, additional_docs = additional_cases(corpus, training_docs, reference)
    evaluated = reference + additional
    excluded_questions = {c['claim'].casefold() for c in evaluated}
    excluded_ids = {c['id'] for c in evaluated}
    excluded_docs = set(reference_docs) | set(additional_docs)
    texts = {d:' '.join(p['abstract']).casefold() for d,p in corpus.items()}
    excluded_texts = {texts[d] for d in excluded_docs}
    docs = sorted(d for d in corpus if texts[d] not in excluded_texts)
    allowed = set(docs)
    training, _ = load_corpus('train')
    training = [c for c in training if c['evidence'] and set(c['evidence']) <= allowed
                and c['id'] not in excluded_ids and c['claim'].casefold() not in excluded_questions]
    assert training and not allowed.intersection(excluded_docs)
    assert not {texts[d] for d in docs}.intersection(excluded_texts)
    return corpus, training, docs, [('reference',reference,reference_docs),('additional',additional,additional_docs)]


def train(directory, corpus, claims, docs):
    paper = train_model(directory, corpus, claims, docs)
    sentence = train_sentences(corpus, claims)
    return {'policy':study_ranker.EXPANDED_POLICY, 'dataset_sha256':DIGEST,
            'paper_features':paper['features'], 'sentence_features':sentence['features'],
            'paper_weights':paper['weights'], 'sentence_weights':sentence['weights'],
            'training_claim_ids':paper['training_claim_ids'],
            'training_documents_sha256':paper['training_documents_sha256'],
            'claims_with_paper_pairs':paper['claims_with_pairs'],
            'paper_pairs':paper['training_pairs'], 'sentence_pairs':sentence['pairs']}


def compare(directory, corpus, claims, docs, *, backfill_sparse=False, lexical_only=True):
    os.environ['ARES_LEXICAL_ONLY']='1' if lexical_only else '0'
    key = secrets.token_urlsafe(40)
    app = create_app(directory/'reports.db', {'reviewer':key}, auto_process=False)
    app.state.engine.passage_backfill=backfill_sparse
    counts, cases = Counter(), []
    with TestClient(app, headers={'Authorization':'Bearer '+key}) as api:
        pid = request_json(api.post,'/projects',json={'name':'Expanded training evaluation'})['id']
        seed(app.state.storage,pid,corpus,docs)
        root = f'/projects/{pid}/runs'
        for claim in claims:
            gold = rationales(claim,corpus)
            if not gold:
                continue
            rid = request_json(api.post,root,json={'question':claim['claim'],'mode':'evidence_only'})['id']
            assert app.state.engine.run_once()
            report = api.get(f'{root}/{rid}/report').raise_for_status().json()
            if not lexical_only:
                assert report['retrieval']['mode']=='hybrid' and report['retrieval']['dense_available']
            bundle = request_json(api.get,f'{root}/{rid}/replay.json')
            replay = verify_findings(bundle)
            assert replay['match'] and replay['model_identity_verified']
            assert report['execution']['finding_selection'] == study_ranker.EXPANDED_POLICY
            counts['claims'] += 1
            counts['gold_paper_retrieved'] += any(c['source_id'] in gold for c in report['citations'])
            case = {'claim_id':claim['id'], 'gold_studies':sorted(gold), 'selections':{}}
            for name, findings in [('v2',study_ranker.extract(report['citations'],claim['claim'])),
                                   ('v3',report['findings'])]:
                hits = [matches(f,gold) for f in findings]
                counts[name+'_first'] += bool(hits and hits[0])
                counts[name+'_any'] += any(hits)
                counts[name+'_spans'] += len(findings)
                case['selections'][name] = [{'source_id':f['source_id'],'start_offset':f['start_offset'],
                    'end_offset':f['end_offset'],'match':hit} for f,hit in zip(findings,hits,strict=True)]
                for f in findings:
                    source = ' '.join(corpus[f['source_id']]['abstract'])
                    assert source[f['start_offset']:f['end_offset']] == f['statement']
            cases.append(case)
    return {'totals':dict(counts),'cases':cases,
            'corpus_sha256':hashlib.sha256('\n'.join(docs).encode()).hexdigest()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument('--train',type=Path)
    action.add_argument('--output',type=Path)
    args = parser.parse_args()
    os.environ.update(ARES_LEXICAL_ONLY='1',ARES_CLAIM_REVIEW='off')
    corpus, training, docs, cohorts = split()
    with TemporaryDirectory() as temp:
        directory = Path(temp)
        if args.train:
            os.environ['ARES_FINDING_SELECTOR'] = study_ranker.POLICY
            result = train(directory,corpus,training,docs)
            output = args.train
        else:
            os.environ['ARES_FINDING_SELECTOR'] = study_ranker.EXPANDED_POLICY
            result = {'dataset_sha256':DIGEST,'selector_sha256':study_ranker.load_expanded_model()[1],
                      'scope':'Previously inspected development cohorts; not independent acceptance.', 'cohorts':{}}
            for name, claims, selected_docs in cohorts:
                folder = directory/name
                folder.mkdir()
                comparison = compare(folder,corpus,claims,selected_docs)
                result['cohorts'][name] = comparison
                print(name,json.dumps(comparison['totals'],sort_keys=True),flush=True)
            output = args.output
        with output.open('x') as stream:
            json.dump(result,stream,indent=2)
            stream.write('\n')


if __name__ == '__main__':
    main()
