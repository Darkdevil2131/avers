"""Paired full-cohort, authenticated evaluation of local exact evidence ranking."""

import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from multiprocessing import get_context
import json
import os
from pathlib import Path
import secrets
from tempfile import TemporaryDirectory
from threading import Barrier

from fastapi.testclient import TestClient

from ares import anchored_ranker, semantic_evidence_ranker, study_ranker
from ares.agents import finding_candidates
from ares.api import create_app
from ares.replay import verify_findings
from scripts import context_reserve_candidate as candidate
from scripts.evidence_stage_audit import evidence_stage
from scripts.evaluate_question_context import read_dev, match
from scripts.qasper_workload import read_papers, select_cases, SHA256


def evaluate_group(root, cases, policy, *, hybrid=False, backfill=False, shared=False):
    os.environ.update(ARES_FINDING_SELECTOR=policy, ARES_LEXICAL_ONLY='0' if hybrid else '1',
                      ARES_CLAIM_REVIEW='off', ARES_PASSAGE_BACKFILL='1' if backfill else '0',
                      ARES_QUEUE_MODE='db')
    results = []

    def run_batch(folder, rows, replay_sample):
        keys = {f'reader{i}': secrets.token_urlsafe(40) for i in range(len(rows))}
        app = create_app(folder, keys, auto_process=False)
        scheduled = []
        with TestClient(app) as api:
            def header(i):
                return {'Authorization': 'Bearer ' + keys[f'reader{i}']}

            projects = []
            for i, case in enumerate(rows):
                auth = header(i)
                result = api.post('/projects', json={'name': 'Paired evidence evaluation'}, headers=auth)
                project = '/projects/' + result.raise_for_status().json()['id']
                expected = api.post(project + '/sources', json=case['source'], headers=auth)
                source_id = expected.raise_for_status().json()['id']
                projects.append((project, source_id))

            barrier = Barrier(len(rows), timeout=15)

            def submit(i):
                project, source_id = projects[i]
                barrier.wait()
                result = api.post(project + '/runs', headers=header(i), json={
                    'question': rows[i]['question'], 'mode': 'evidence_only', 'external': False})
                state = result.raise_for_status().json()
                if state['status'] != 'queued':
                    raise ValueError('Accepted request did not enter the database queue')
                return project + '/runs/' + state['id'], source_id

            with ThreadPoolExecutor(max_workers=len(rows)) as threads:
                scheduled = list(threads.map(submit, range(len(rows))))
            for _ in rows:
                if not app.state.engine.run_once():
                    raise ValueError('Queue did not complete a submitted run')
            for i, (case, (route, source_id)) in enumerate(zip(rows, scheduled, strict=True)):
                auth = header(i)
                report = api.get(route + '/report', headers=auth).raise_for_status().json()
                assert report['assessment'] == 'inconclusive' and report['reasoner']['status'] == 'not_requested'
                assert report['execution']['finding_selection'] == policy
                assert report['retrieval']['mode'] == ('hybrid' if hybrid else 'lexical')
                if hybrid:
                    assert report['retrieval']['reranked'] and report['retrieval']['dense_available']
                for row in report['citations']:
                    assert row['source_id'] == source_id
                    assert row['quote'] == case['source']['text'][row['start_offset']:row['end_offset']]
                findings = report['findings']
                assert len(findings) <= 3
                assert all(f['source_id'] == source_id for f in findings)
                if policy in (semantic_evidence_ranker.POLICY, candidate.POLICY):
                    assert not findings or all(f['method'] == policy for f in findings)
                    # Verify every original selected span, plus replay selected representatives.
                    if i in replay_sample:
                        replay = verify_findings(api.get(route + '/replay.json', headers=auth).raise_for_status().json())
                        assert replay['match'] and replay['model_identity_verified']
                hits = [match(case, f) for f in findings]
                spans = case['gold_spans']
                cited = any(min(end, c['end_offset']) - max(start, c['start_offset']) >= 30
                            for c in report['citations'] for start, end in spans)
                audit = {}
                if policy in (semantic_evidence_ranker.POLICY, candidate.POLICY):
                    citations = report['citations']
                    primary, eligible = semantic_evidence_ranker.eligible_candidates(citations, case['question'])
                    raw = finding_candidates(primary, case['question'], require_query_term=False)
                    audit['evidence_stage'] = evidence_stage(case, citations, raw, eligible, findings)
                results.append({'paper_id': case['paper_id'], 'question_id': case['question_id'],
                                'first': bool(hits and hits[0]), 'any': any(hits),
                                'cited_annotated_context': cited, 'citations': len(report['citations']), **audit})

    if shared:
        run_batch(root / 'shared.db', cases, {0, len(cases) - 1})
    else:
        for i, case in enumerate(cases):
            run_batch(root / f'paper-{i}.db', [case], {0} if i in {0, len(cases) - 1} else set())
    return results


def evaluate_partition(cases, policy, hybrid, wider, shared):
    # In the isolated evaluator only, exercise the candidate through the same
    # authenticated job/worker path without exposing it in product configuration.
    if policy == candidate.POLICY:
        study_ranker.SELECTORS[policy] = (candidate.extract, candidate.load_model)
    try:
        with TemporaryDirectory(prefix='ares-semantic-eval-') as tmp:
            return evaluate_group(Path(tmp), cases, policy, hybrid=hybrid, backfill=wider, shared=shared)
    finally:
        if policy == candidate.POLICY:
            del study_ranker.SELECTORS[policy]


def compare(cases, *, shared, workers=1, comparison="all"):
    outputs = {}
    policies = (
        ('previous', anchored_ranker.POLICY, False, True),
        ('hybrid_current_selector', study_ranker.POLICY, True, False),
        ('hybrid_semantic_selector', semantic_evidence_ranker.POLICY, True, False),
    )
    if comparison == 'reserve':
        policies = (policies[-1], ('context_reserve', candidate.POLICY, True, False))
    for name, policy, hybrid, wider in policies:
        if workers > 1 and not shared:
            # The other cohort already uses a different database for every paper.
            # Split only that workload. Do not split the 30-user shared-DB test.
            size = (len(cases) + workers - 1) // workers
            with ProcessPoolExecutor(max_workers=workers, mp_context=get_context('spawn')) as pool:
                futures = [pool.submit(evaluate_partition, cases[i:i + size], policy, hybrid, wider, False)
                           for i in range(0, len(cases), size)]
                output = [row for future in futures for row in future.result()]
        else:
            output = evaluate_partition(cases, policy, hybrid, wider, shared)
        outputs[name] = output
        print(name, {k: sum(x[k] for x in output) for k in ('first', 'any','cited_annotated_context')}, flush=True)
    base = next(iter(outputs.values()))
    scores = {}
    for name, rows in outputs.items():
        assert [(r['paper_id'], r['question_id']) for r in rows] == [
            (r['paper_id'], r['question_id']) for r in base]
        scores[name] = {metric: sum(r[metric] for r in rows)
                        for metric in ('first', 'any', 'cited_annotated_context')}
        for metric in ('first', 'any'):
            scores[name][metric+'_gains'] = sum(b[metric] and not a[metric] for a, b in zip(base, rows, strict=True))
            scores[name][metric+'_losses'] = sum(a[metric] and not b[metric] for a, b in zip(base, rows, strict=True))
    return {'questions': len(cases), 'shared_database': shared, 'scores': scores, 'cases': outputs,
            'evidence_stages': {name: dict(Counter(row['evidence_stage'] for row in rows if 'evidence_stage' in row))
                                for name, rows in outputs.items() if any('evidence_stage' in row for row in rows)}}


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('split', choices=('dev', 'target', 'other', 'new-papers'))
    cli.add_argument('output', type=Path)
    cli.add_argument('--train-dev-archive', type=Path)
    cli.add_argument('--comparison', choices=('all', 'reserve'), default='all')
    cli.add_argument('--workers', type=int, choices=(1, 2, 3, 4), default=1)
    args = cli.parse_args()
    if args.output.exists():
        cli.error('Choose a new output path')
    if args.split == 'dev':
        if args.train_dev_archive is None:
            cli.error('--train-dev-archive required for dev')
        cases = select_cases(read_dev(args.train_dev_archive), 40)
    else:
        papers = read_papers()
        corpus = select_cases(papers, 110)
        if args.split == 'new-papers':
            already_used = {row['paper_id'] for row in corpus}
            cases = select_cases({key: value for key, value in papers.items() if key not in already_used},
                                 30, topics=None)
        else:
            cases = corpus[:30] if args.split == 'target' else corpus[30:]
    result = compare(cases, shared=args.split == 'target', workers=args.workers, comparison=args.comparison)
    from ares.retrieval import DENSE
    # A partitioned run loaded the models in isolated child processes. Load the
    # same on-disk snapshots here to record their identities in the receipt.
    if not DENSE.artifact_hash:
        os.environ['ARES_LEXICAL_ONLY'] = '0'
        DENSE.load()
    result.update(split=args.split, selector_sha256=semantic_evidence_ranker.load_model()[1],
                  reranker_sha256=DENSE.reranker_identity(), embedding_sha256=DENSE.artifact_hash,
                  test_archive_sha256=SHA256,
                  scope='Evidence-only QASPER relevance, no scientific correctness or production inference acceptance.')
    if args.comparison == 'reserve':
        result['reserve_sha256'] = candidate.load_model()[1]
    if args.split == 'dev':
        from scripts.evaluate_question_ranker import TRAIN_SHA256
        result['evaluated_archive_sha256'] = TRAIN_SHA256
    else:
        result['evaluated_archive_sha256'] = SHA256
    with args.output.open('x', encoding='utf-8') as fh:
        json.dump(result, fh, indent=2)
        fh.write('\n')
    print(json.dumps(result['scores'], sort_keys=True))
