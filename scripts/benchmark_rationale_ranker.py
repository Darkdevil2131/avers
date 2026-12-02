"""Train or evaluate an experimental sentence ranker on fixed, disjoint SciFact studies."""
import argparse
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import random
import secrets
from tempfile import TemporaryDirectory

import numpy as np
from fastapi.testclient import TestClient

from ares import rationale_ranker as ranker
from ares.agents import critique, extract_for_report, finding_candidates
from ares.api import create_app
from ares.database import Database
from ares.retrieval import hybrid_search
from compare_sentence_selection import DIGEST, load_corpus, previous_claims

ROOT = Path(__file__).resolve().parents[1]
SEED = 20261202
LICENSE = 'SciFact abstracts from S2ORC, ODC-By 1.0'


def partitions():
    train, corpus = load_corpus('train')
    dev, _ = load_corpus('dev')
    previous = previous_claims()
    for filename in ['report-selection-2026-12-01.json', 'report-selection-2026-12-02.json']:
        recorded = json.loads((ROOT / 'docs' / filename).read_text())
        for cohort in recorded if isinstance(recorded, list) else [recorded]:
            previous.update(case['claim_id'] for case in cohort['cases'])
    old = [c for c in train + dev if c['id'] in previous] + dev
    protected = {doc for c in old for doc in c['evidence']}
    old_texts = {c['claim'].casefold() for c in old}
    available = [c for c in train if c['id'] not in previous and c['claim'].casefold() not in old_texts
                 and not protected.intersection(c['evidence'])]
    rnd = random.Random(SEED)
    rnd.shuffle(available)
    evaluation, studies = [], set()
    for claim in available:
        if claim['evidence'] and not studies.intersection(claim['evidence']):
            evaluation.append(claim)
            studies.update(claim['evidence'])
            if len(evaluation) == 50:
                break
    evaluation += [c for c in available if not c['evidence']][:8]
    abstracts = {doc: ' '.join(item['abstract']) for doc, item in corpus.items()}
    def fill(required, allowed):
        other = sorted(allowed - required)
        return sorted(required | set(rnd.sample(other, 1000 - len(required))))
    evaluation_docs = fill(studies, set(corpus) - protected)
    reserved_texts = {abstracts[d] for d in evaluation_docs} | {abstracts[d] for d in protected}
    train_pool = {d for d, text in abstracts.items() if text not in reserved_texts}
    held_questions = {c['claim'].casefold() for c in evaluation}
    training = [c for c in available if c['evidence'] and set(c['evidence']) <= train_pool
                and c['claim'].casefold() not in held_questions]
    train_docs = fill({d for c in training for d in c['evidence']}, train_pool)
    assert len(evaluation) == 58 and training and not set(train_docs).intersection(evaluation_docs)
    assert not {c['id'] for c in training}.intersection(c['id'] for c in evaluation)
    return corpus, training, train_docs, evaluation, evaluation_docs


def seed(storage, project, corpus, docs):
    with storage.connect() as db:
        for doc in docs:
            record = corpus[doc]
            text = ' '.join(record['abstract'])
            url = 'https://scifact.apps.allenai.org/corpus/' + doc
            # Stable IDs resolve tied FTS scores identically on repeated runs.
            db.execute('INSERT INTO sources VALUES(?,?,?,?,?,?,?)',
                       (doc, project, url, text, hashlib.sha256(text.encode()).hexdigest(), LICENSE, 'benchmark'))
            db.execute('INSERT INTO source_details VALUES(?,?,?,?)', (doc, record['title'], doc, 'benchmark_abstract'))
            storage.index_source(db, {'id': doc, 'project_id': project, 'text': text})


def rationales(claim, corpus):
    return {doc: [corpus[doc]['abstract'][i] for group in groups for i in group['sentences']]
            for doc, groups in claim['evidence'].items()}


def matches(finding, gold):
    return any(sentence in finding['statement'] or finding['statement'] in sentence
               for sentence in gold.get(finding['source_id'], []))


def train_model(folder, corpus, claims, docs):
    dbs = Database(folder / 'train.db')
    with dbs.connect() as db:
        db.execute("INSERT INTO projects VALUES('train','trainer','Training corpus')")
    seed(dbs, 'train', corpus, docs)
    comparisons = []
    used = 0
    with dbs.connect() as db:
        for claim in claims:
            passages, _ = hybrid_search(dbs, db, 'train', claim['claim'], diversify=True)
            citations = [dict(p, label=f'S{i}', quote=p['text']) for i, p in enumerate(passages, 1)]
            gold = rationales(claim, corpus)
            positive, negative = [], []
            for f, features in ranker.feature_rows(citations, claim['claim']):
                (positive if matches(f, gold) else negative).append(np.asarray(features))
            if positive and negative:
                used += 1
                comparisons.extend(p - n for p in positive for n in negative)
    if not comparisons:
        raise ValueError('No annotated pairwise training examples were retrieved')
    rows = np.stack(comparisons)
    weights = np.zeros(rows.shape[1])
    for _ in range(450):
        margin = np.clip(rows @ weights, -40, 40)
        gradient = -(rows.T @ (1 / (1 + np.exp(margin)))) / len(rows) + .015 * weights
        weights -= .6 * gradient
    return {'policy': ranker.POLICY, 'features': list(ranker.FEATURES), 'weights': weights.round(9).tolist(),
            'dataset_sha256': DIGEST, 'training_claims': len(claims), 'claims_with_pairs': used,
            'training_pairs': len(comparisons), 'training_claim_ids': sorted(c['id'] for c in claims),
            'training_documents_sha256': hashlib.sha256('\n'.join(docs).encode()).hexdigest()}


def evaluate(folder, corpus, claims, docs):
    token = secrets.token_urlsafe(36)
    app = create_app(folder / 'eval.db', {'reviewer': token}, auto_process=False)
    totals = Counter()
    cases = []
    with TestClient(app, headers={'Authorization': 'Bearer ' + token}) as api:
        pid = api.post('/projects', json={'name': 'Evaluation'}).raise_for_status().json()['id']
        seed(app.state.storage, pid, corpus, docs)
        route = f'/projects/{pid}/runs'
        for claim in claims:
            body = {'question': claim['claim'], 'mode': 'evidence_only'}
            rid = api.post(route, json=body).raise_for_status().json()['id']
            assert app.state.engine.run_once()
            report = api.get(f'{route}/{rid}/report').raise_for_status().json()
            assert report['execution']['finding_selection'] == ranker.POLICY
            cites, gold = report['citations'], rationales(claim, corpus)
            baseline = extract_for_report(cites, claim['claim'])
            simple = finding_candidates(cites, claim['claim'])[:3]
            selections = {'current': baseline, 'candidate': report['findings'], 'first_passages': simple}
            entry = {'claim_id': claim['id'], 'gold_documents': sorted(gold),
                     'retrieved_documents': [c['source_id'] for c in cites]}
            for name, findings in selections.items():
                hits = [matches(f, gold) for f in findings]
                entry[name] = hits
                if gold:
                    totals[name + '_first'] += bool(hits and hits[0])
                    totals[name + '_any'] += any(hits)
            for item in [*cites, *report['findings']]:
                text = ' '.join(corpus[item['source_id']]['abstract'])
                assert item.get('quote', item.get('statement')) == text[item['start_offset']:item['end_offset']]
                totals['verified_spans'] += 1
            totals['annotated'] += bool(gold)
            totals['retrieved_paper'] += bool(set(gold).intersection(entry['retrieved_documents']))
            totals['controls'] += not gold
            totals['inconclusive'] += report['assessment'] == 'inconclusive'
            cases.append(entry)
    return {'dataset_sha256': DIGEST, 'seed': SEED, 'policy': ranker.POLICY,
            'weights_sha256': ranker.load_model()[1], 'evaluation_documents': len(docs),
            'evaluation_documents_sha256': hashlib.sha256('\n'.join(docs).encode()).hexdigest(),
            'totals': dict(totals), 'cases': cases}


def audit_critic(corpus, claims):
    """Score review routing on claim–paper pairs given the annotated rationale sentences."""
    counters = {'baseline': Counter(), 'candidate': Counter()}
    cases = []
    for claim in claims:
        for doc, groups in claim['evidence'].items():
            labels = {group['label'] for group in groups}
            if len(labels) != 1 or not labels <= {'SUPPORT', 'CONTRADICT'}:
                continue
            label = labels.pop()
            citations = [{'label': 'C', 'url': 'claim'}, {'label': 'E', 'url': doc}]
            left = {'citation': 'C', 'source_id': 'claim', 'statement': claim['claim']}
            indices = sorted({i for group in groups for i in group['sentences']})
            case = {'claim_id': claim['id'], 'study': doc, 'label': label}
            for policy, counter in counters.items():
                flag = False
                for index in indices:
                    right = {'citation': 'E', 'source_id': doc, 'statement': corpus[doc]['abstract'][index]}
                    review = critique([left, right], citations, compare_outcomes=policy == 'candidate')
                    flag |= bool(review['potential_disagreements'])
                outcome = {('CONTRADICT', True): 'tp', ('SUPPORT', False): 'tn',
                           ('SUPPORT', True): 'fp', ('CONTRADICT', False): 'fn'}[(label, flag)]
                counter[outcome] += 1
                case[policy] = flag
            cases.append(case)
    summary = {}
    for policy, stats in counters.items():
        tp, tn, fp, fn = (stats[k] for k in ('tp', 'tn', 'fp', 'fn'))
        def f1(hit):
            return 2 * hit / (2 * hit + fp + fn) if 2 * hit + fp + fn else 0
        summary[policy] = dict(tp=tp, tn=tn, fp=fp, fn=fn, macro_f1=(f1(tp) + f1(tn)) / 2)
    return {'dataset_sha256': DIGEST, 'seed': SEED, 'totals': summary, 'cases': cases}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['train', 'evaluate', 'critic'])
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    os.environ['ARES_LEXICAL_ONLY'] = '1'
    os.environ['ARES_FINDING_SELECTOR'] = ranker.POLICY
    corpus, training, train_docs, evaluation, eval_docs = partitions()
    with TemporaryDirectory() as temp:
        if args.action == 'train':
            data = train_model(Path(temp), corpus, training, train_docs)
        elif args.action == 'critic':
            data = audit_critic(corpus, evaluation)
        else:
            data = evaluate(Path(temp), corpus, evaluation, eval_docs)
    with args.output.open('x') as out:
        json.dump(data, out, indent=2)
        out.write('\n')
    print(data.get('totals') or {k: data[k] for k in ['training_claims', 'claims_with_pairs', 'training_pairs']})


if __name__ == '__main__':
    main()
