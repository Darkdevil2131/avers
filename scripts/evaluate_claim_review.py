"""Compare deployed claim-linked retrieval and screening with public SciFact labels."""
from collections import Counter
import argparse
import hashlib
import json
import os
from pathlib import Path
import random
import secrets
import tempfile
import time

from fastapi.testclient import TestClient
from ares import claim_review as review, rationale_ranker
from ares.api import create_app
from ares.replay import replay_markdown
from benchmark_rationale_ranker import ROOT, DIGEST, load_corpus, matches, partitions, previous_claims, rationales, seed


def additional_cases(corpus, train_docs, prior):
    train, _ = load_corpus('train')
    dev, _ = load_corpus('dev')
    prior_ids = previous_claims()
    for name in ('report-selection-2026-12-01.json', 'report-selection-2026-12-02.json'):
        data = json.loads((ROOT / 'docs' / name).read_text())
        for group in data if isinstance(data, list) else [data]:
            prior_ids.update(i['claim_id'] for i in group['cases'])
    used_claims = dev + prior + [c for c in train if c['id'] in prior_ids]
    blocked = set(train_docs) | {doc for c in used_claims for doc in c['evidence']}
    texts = {d: ' '.join(c['abstract']).casefold() for d, c in corpus.items()}
    blocked_texts = {texts[d] for d in blocked}
    used_questions = {c['claim'].casefold() for c in used_claims}
    used_questions.update(c['claim'].casefold() for c in train if set(c['evidence']).intersection(train_docs))
    cases, studies = [], set()
    for c in sorted(train, key=lambda x: x['id']):
        docs = set(c['evidence'])
        if not docs or c['claim'].casefold() in used_questions or any(texts[d] in blocked_texts for d in docs):
            continue
        cases.append(c)
        studies.update(docs)
        blocked_texts.update(texts[d] for d in docs)
        used_questions.add(c['claim'].casefold())
    distractors = sorted(d for d in corpus if texts[d] not in blocked_texts)
    docs = sorted(studies | set(random.Random(20261203).sample(distractors, 1000-len(studies))))
    assert cases and not set(docs).intersection(train_docs)
    return cases, docs


def metrics(pairs):
    # Abstentions count as misses for the true class. They never become support.
    f1s = []
    for label in ('possible_support', 'possible_opposition'):
        tp = pairs[label, label]
        fp = sum(n for (gold, predicted), n in pairs.items() if gold != label and predicted == label)
        fn = sum(n for (gold, predicted), n in pairs.items() if gold == label and predicted != label)
        f1s.append(2 * tp / (2 * tp + fp + fn) if 2 * tp + fp + fn else 0.)
    return {'macro_f1': round(sum(f1s) / 2, 4), 'counts': {f'{a}/{b}': n for (a,b),n in sorted(pairs.items())}}


def request_json(method, route, **kwargs):
    response = method(route, **kwargs)
    if response.status_code == 429:
        time.sleep(min(60, int(response.headers['Retry-After'])))
        response = method(route, **kwargs)
    return response.raise_for_status().json()


def evaluate(directory, corpus, claims, docs, policy=review.POLICY):
    key = secrets.token_urlsafe(40)
    app = create_app(directory/'queue.db', {'reviewer': key}, auto_process=False)
    # Evaluation-only injection into this disposable app. Deployed configuration
    # rejects experimental context screening after its measured regression.
    app.state.engine.claim_review_policy = policy
    total, oracle, pipeline = Counter(), Counter(), Counter()
    cases = []
    model = review.load()
    with TestClient(app, headers={'Authorization': 'Bearer ' + key}) as api:
        project = api.post('/projects', json={'name':'Claim screening evaluation'}).raise_for_status().json()['id']
        seed(app.state.storage, project, corpus, docs)
        base = '/projects/' + project
        for c in claims:
            claim_id = request_json(api.post, base + '/claims', json={'statement':c['claim'], 'fingerprint':{}})['id']
            request = {'question': c['claim'], 'claim_id':claim_id, 'mode':'evidence_only'}
            rid = request_json(api.post, base + '/runs', json=request)['id']
            assert app.state.engine.run_once()
            route = base + '/runs/' + rid
            report = api.get(route + '/report').raise_for_status().json()
            replay_markdown(request_json(api.get, route + '/replay.json'))
            screen = report['claim_screen']
            assert report['claim_screen']['policy'] == policy
            assert report['assessment'] == 'inconclusive' and screen['claim_id'] == claim_id
            assert screen['status'] in {'completed', 'input_too_long', 'no_candidates'}, screen['status']
            gold = rationales(c, corpus)
            case = {'claim_id': c['id'], 'claim': c['claim'], 'gold_evidence': c['evidence'],
                    'screen': screen, 'findings': report['findings'], 'stance_pairs': []}
            cases.append(case)
            total['reports'] += 1
            total['annotated'] += bool(gold)
            total['gold_paper_retrieved'] += bool(set(gold).intersection(x['source_id'] for x in report['citations']))
            total['pairs_attempted'] += screen['attempted']
            total['overlap_abstentions'] += screen['limited_overlap']
            total['overlength_abstentions'] += screen['over_token_limit']
            total['screened_spans_verified'] += len(screen['items'])
            for name, findings in [('linear',report['findings']), ('screen',screen['items'])]:
                hits = [matches(f,gold) for f in findings]
                total[name+'_first'] += bool(hits and hits[0])
                total[name+'_any'] += any(hits)
            if not gold:
                total['unannotated_controls'] += 1
                total['controls_with_directional_suggestion'] += any(f['signal'] != 'unresolved' for f in screen['items'])
            for doc, groups in c['evidence'].items():
                labels = {g['label'] for g in groups}
                if len(labels) != 1:
                    continue
                expected = {'SUPPORT':'possible_support','CONTRADICT':'possible_opposition'}[labels.pop()]
                indices = sorted({i for g in groups for i in g['sentences']})
                premise = ' '.join(corpus[doc]['abstract'][i] for i in indices)
                evaluated = review.classify(model, premise, c['claim']) if review.topical_overlap(premise, c['claim']) else None
                oracle[expected, evaluated or 'unresolved'] += 1
                found = next((f['signal'] for f in screen['items'] if f['source_id']==doc and matches(f,gold)), 'unresolved')
                pipeline[expected,found] += 1
                case['stance_pairs'].append({'study': doc, 'expected': expected,
                                             'gold_rationale_prediction': evaluated or 'unresolved',
                                             'retrieved_prediction': found})
    assert total['screen_first'] == total['linear_first'] and total['screen_any'] == total['linear_any']
    return {'totals': dict(total), 'gold_rationale_stance': metrics(oracle), 'retrieved_stance':metrics(pipeline),
            'claim_ids': [c['id'] for c in claims], 'corpus_sha256':hashlib.sha256('\n'.join(docs).encode()).hexdigest(),
            'cases': cases}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--policy', choices=[review.POLICY, review.CONTEXT_POLICY], default=review.POLICY)
    parser.add_argument('--output', type=Path, help='Save per-case evidence and model decisions for review.')
    args = parser.parse_args()
    os.environ.update(ARES_CLAIM_REVIEW=review.POLICY, ARES_FINDING_SELECTOR=rationale_ranker.POLICY,
                      ARES_LEXICAL_ONLY='1')
    corpus, _, train_docs, old, docs = partitions()
    fresh, extra_docs = additional_cases(corpus, train_docs, old)
    results = []
    for name, cases, documents in [('reference',old,docs), ('additional',fresh,extra_docs)]:
        with tempfile.TemporaryDirectory() as folder:
            result = evaluate(Path(folder), corpus, cases, documents, policy=args.policy)
        result = {'cohort':name,'policy':args.policy,'dataset_sha256':DIGEST, **result}
        results.append(result)
        print(json.dumps({k:v for k,v in result.items() if k != 'cases'}, sort_keys=True), flush=True)
    if args.output:
        args.output.write_text(json.dumps({'format':'ares-claim-evaluation-v1',
            'commit':os.environ.get('GITHUB_SHA'), 'model_revision':review.REVISION,
            'model_sha256':review.MODEL_SHA, 'cohorts':results}, indent=2) + '\n')


if __name__ == '__main__':
    main()
