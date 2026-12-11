"""Paired full-cohort, authenticated evaluation of local exact evidence ranking."""

import argparse
import hashlib
from collections import Counter
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from multiprocessing import get_context
import json
import os
from pathlib import Path
import secrets
import subprocess
import time
from datetime import datetime, timezone
from tempfile import TemporaryDirectory
from threading import Barrier

from fastapi.testclient import TestClient

from ares import anchored_ranker, evidence_review_reserve, protected_evidence, research, semantic_evidence_ranker, study_ranker
from ares.agents import finding_candidates
from ares.api import create_app
from ares.replay import verify_findings
from scripts import context_reserve_candidate as candidate
from scripts import joint_context_candidate as joint_candidate
from scripts import lexical_coverage_candidate as coverage_candidate
from scripts import sparse_dense_candidate as sparse_candidate
from scripts import integrated_evidence_candidate as integrated
from scripts import pairwise_evidence_candidate as pairwise
from scripts import guarded_slot_candidate as guarded
from scripts import answer_span_candidate as answer
from scripts import answer_order_candidate as answer_order
from scripts.evidence_stage_audit import evidence_stage
from scripts.evaluate_question_context import reader_development_cases, read_dev, match
from scripts.qasper_workload import read_papers, select_cases, SHA256

EXPERIMENTS = {module.POLICY: module for module in (candidate, joint_candidate, integrated, pairwise, guarded, answer, answer_order)}


def cohort_manifest(cases):
    """Predeclare questions and corpus bytes, without gold or expected results."""
    return [{'paper_id': c['paper_id'], 'question_id': c['question_id'],
             'question_sha256': hashlib.sha256(c['question'].encode()).hexdigest(),
             'text_sha256': hashlib.sha256(c['source']['text'].encode()).hexdigest()}
            for c in cases]


def implementation_identity():
    root = Path(__file__).resolve().parents[1]
    paths = sorted([*root.glob('ares/*.py'), *root.glob('ares/*.json'),
                    *root.glob('scripts/*.py'), root / 'requirements.lock'])
    digest = hashlib.sha256()
    for path in paths:
        data = path.read_bytes()
        digest.update(path.relative_to(root).as_posix().encode() + b'\0')
        digest.update(len(data).to_bytes(8, 'big') + data)
    return {'git_sha': subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=root, text=True).strip(),
            'implementation_sha256': digest.hexdigest()}


def baseline_agreement(result, reference):
    """Compare locked outputs offline; reference labels never enter workers."""
    previous = reference['cohorts'][result['split']]['cases']['hybrid_semantic_selector']
    current = result['cases']['hybrid_semantic_selector']
    fields = ('paper_id', 'question_id', 'first', 'any', 'cited_annotated_context', 'evidence_stage')
    expected = [{key: row[key] for key in fields} for row in previous]
    actual = [{key: row[key] for key in fields} for row in current]
    identities = reference['evaluation_identities']
    same_models = all(result[key] == identities[key]
                      for key in ('selector_sha256', 'reranker_sha256', 'embedding_sha256', 'evaluated_archive_sha256'))
    return {'matched': expected == actual and same_models,
            'model_and_corpus_identity_match': same_models,
            'cases': len(actual), 'expected_cases': len(expected),
            'matching_case_results': sum(a == b for a, b in zip(expected, actual))}


def evaluate_group(root, cases, policy, *, hybrid=False, backfill=False, shared=False, observer=None,
                   allow_empty_hybrid=False):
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
                started = time.perf_counter()
                if not app.state.engine.run_once():
                    raise ValueError('Queue did not complete a submitted run')
                results_runtime.append(time.perf_counter() - started)
            for i, (case, (route, source_id)) in enumerate(zip(rows, scheduled, strict=True)):
                auth = header(i)
                report = api.get(route + '/report', headers=auth).raise_for_status().json()
                assert report['assessment'] == 'inconclusive' and report['reasoner']['status'] == 'not_requested'
                assert report['execution']['finding_selection'] == policy
                assert report['retrieval']['mode'] == ('hybrid' if hybrid else 'lexical')
                if hybrid:
                    assert report['retrieval']['dense_available'] and (
                        report['retrieval']['reranked'] or (allow_empty_hybrid and not report['citations'])
                    ), {'paper_id': case['paper_id'], 'retrieval': report['retrieval']}
                for row in report['citations']:
                    assert row['source_id'] == source_id
                    assert row['quote'] == case['source']['text'][row['start_offset']:row['end_offset']]
                if observer is not None:
                    observer(case, report)
                findings = report['findings']
                assert len(findings) <= 3
                evidence = {row['label']: row for row in report['citations']}
                for f in findings:
                    citation = evidence[f['citation']]
                    start, end = f['start_offset'], f['end_offset']
                    assert f['source_id'] == citation['source_id'] == source_id
                    assert citation['start_offset'] <= start < end <= citation['end_offset']
                    assert f['statement'] == case['source']['text'][start:end]
                    if 'answer_anchor' in f:
                        anchor = f['answer_anchor']
                        assert start <= anchor['start_offset'] < anchor['end_offset'] <= end
                if policy in (semantic_evidence_ranker.POLICY, protected_evidence.POLICY, evidence_review_reserve.POLICY, *EXPERIMENTS):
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
                if policy in (semantic_evidence_ranker.POLICY, protected_evidence.POLICY, evidence_review_reserve.POLICY, *EXPERIMENTS):
                    citations = report['citations']
                    primary, eligible = semantic_evidence_ranker.eligible_candidates(citations, case['question'])
                    raw = finding_candidates(primary, case['question'], require_query_term=False)
                    audit['evidence_stage'] = evidence_stage(case, citations, raw, eligible, findings)
                if 'coverage_experiment' in report['retrieval']:
                    trace = report['retrieval']['coverage_experiment']
                    assert trace['policy'] in (coverage_candidate.POLICY, sparse_candidate.POLICY, integrated.POLICY)
                    assert 0 <= trace['added'] <= 2 and len(report['citations']) <= 8
                    audit['coverage_experiment'] = trace
                if policy == protected_evidence.POLICY:
                    recovery = report['retrieval'].get('protected_recovery', {'added': 0})
                    additional = report.get('supplemental_finding')
                    assert 0 <= recovery['added'] <= 2 and len(report['citations']) <= 8
                    if additional:
                        c = evidence[additional['citation']]
                        left, right = additional['start_offset'], additional['end_offset']
                        assert c['source_id'] == additional['source_id'] == source_id
                        assert c['coverage_origin'] == protected_evidence.POLICY
                        assert c['start_offset'] <= left < right <= c['end_offset']
                        assert case['source']['text'][left:right] == additional['statement']
                        # Keep the extra item out of the unchanged top-three metric.
                        assert all(f['statement'] != additional['statement'] for f in findings)
                    audit['protected_recovery'] = recovery
                    audit['additional_candidate_exact'] = bool(additional and match(case, additional))
                    audit['additional_candidate_shown'] = bool(additional)
                if policy == evidence_review_reserve.POLICY:
                    extras = report.get('review_candidates', [])
                    assert len(extras) <= evidence_review_reserve.MAX_REVIEW
                    texts = {evidence_review_reserve.fingerprint(f) for f in findings}
                    for f in extras:
                        text = evidence_review_reserve.fingerprint(f)
                        assert text not in texts
                        texts.add(text)
                        c = evidence[f['citation']]
                        assert f['source_id'] == c['source_id'] == source_id
                        assert c['start_offset'] <= f['start_offset'] < f['end_offset'] <= c['end_offset']
                    audit['review_quotes_shown'] = len(extras)
                    audit['review_candidate_exact'] = any(match(case, f) for f in extras)
                if policy in (answer.POLICY, answer_order.POLICY):
                    audit['answer_anchor_selected'] = any('answer_anchor' in f for f in findings)
                audit['citation_coordinates'] = [(c['start_offset'], c['end_offset'],
                                                  hashlib.sha256(c['quote'].encode()).hexdigest())
                                                 for c in report['citations']]
                results.append({'paper_id': case['paper_id'], 'question_id': case['question_id'],
                                'first': bool(hits and hits[0]), 'any': any(hits),
                                'cited_annotated_context': cited, 'citations': len(report['citations']),
                                'selected_spans': [{'start_offset': f['start_offset'], 'end_offset': f['end_offset'],
                                                    'statement_sha256': hashlib.sha256(f['statement'].encode()).hexdigest(),
                                                    'annotated_match': hit} for f, hit in zip(findings, hits, strict=True)],
                                'unmatched_selections': sum(not hit for hit in hits),
                                'status': 'completed', **audit})

    results_runtime = []
    if shared:
        run_batch(root / 'shared.db', cases, {0, len(cases) - 1})
    else:
        for i, case in enumerate(cases):
            run_batch(root / f'paper-{i}.db', [case], {0} if i in {0, len(cases) - 1} else set())
    # Worker times are aggregate only: concurrent enqueue order need not match
    # case order. Do not assign an arbitrary worker duration to a question.
    return results, results_runtime


def evaluate_partition(cases, policy, hybrid, wider, shared, coverage=None, allow_empty_hybrid=False):
    # In the isolated evaluator only, exercise the candidate through the same
    # authenticated job/worker path without exposing it in product configuration.
    experiment = EXPERIMENTS.get(policy)
    previous_selector = study_ranker.SELECTORS.get(policy)
    previous_env = {key: os.environ.get(key) for key in (
        'ARES_FINDING_SELECTOR', 'ARES_LEXICAL_ONLY', 'ARES_CLAIM_REVIEW',
        'ARES_PASSAGE_BACKFILL', 'ARES_QUEUE_MODE')}
    original_search = research.hybrid_search
    if coverage:
        module = {'lexical_coverage': coverage_candidate, 'sparse_dense': sparse_candidate, 'integrated': integrated}[coverage]
        research.hybrid_search = module.wrapped_hybrid_search(original_search)
    if experiment:
        study_ranker.SELECTORS[policy] = (experiment.extract, experiment.load_model)
    try:
        with TemporaryDirectory(prefix='ares-semantic-eval-') as tmp:
            return evaluate_group(Path(tmp), cases, policy, hybrid=hybrid, backfill=wider, shared=shared,
                                  allow_empty_hybrid=allow_empty_hybrid)
    finally:
        research.hybrid_search = original_search
        if experiment:
            if previous_selector is None:
                study_ranker.SELECTORS.pop(policy, None)
            else:
                study_ranker.SELECTORS[policy] = previous_selector
        for key, value in previous_env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def compare(cases, *, shared, workers=1, comparison="all"):
    outputs = {}
    policies = (
        ('previous', anchored_ranker.POLICY, False, True),
        ('hybrid_current_selector', study_ranker.POLICY, True, False),
        ('hybrid_semantic_selector', semantic_evidence_ranker.POLICY, True, False),
    )
    if comparison == 'reserve':
        policies = (policies[-1], ('context_reserve', candidate.POLICY, True, False))
    elif comparison == 'joint':
        policies = (policies[1], policies[-1], ('joint_context', joint_candidate.POLICY, True, False))
    elif comparison == 'coverage':
        policies = (policies[-1], ('lexical_coverage', semantic_evidence_ranker.POLICY, True, False))
    elif comparison == 'sparse':
        policies = (policies[-1], ('sparse_dense', semantic_evidence_ranker.POLICY, True, False))
    elif comparison == 'integrated':
        policies = (policies[1], policies[-1], ('integrated', integrated.POLICY, True, False))
    elif comparison == 'protected':
        policies = (policies[-1], ('protected', protected_evidence.POLICY, True, False))
    elif comparison == 'pairwise':
        policies = (policies[-1], ('pairwise', pairwise.POLICY, True, False))
    elif comparison == 'guarded':
        policies = (policies[-1], ('guarded', guarded.POLICY, True, False))
    elif comparison == 'review':
        policies = (policies[-1], ('review', evidence_review_reserve.POLICY, True, False))
    elif comparison == 'answer-span':
        policies = (policies[-1], ('answer-span', answer.POLICY, True, False))
    elif comparison == 'answer-order':
        policies = (policies[-1], ('answer-order', answer_order.POLICY, True, False))
    runtimes = {}
    for name, policy, hybrid, wider in policies:
        coverage = name if name in {'lexical_coverage', 'sparse_dense', 'integrated'} else None
        started = time.perf_counter()
        if workers > 1 and not shared:
            # The other cohort already uses a different database for every paper.
            # Split only that workload. Do not split the 30-user shared-DB test.
            size = (len(cases) + workers - 1) // workers
            with ProcessPoolExecutor(max_workers=workers, mp_context=get_context('spawn')) as pool:
                futures = [pool.submit(evaluate_partition, cases[i:i + size], policy, hybrid, wider, False, coverage,
                                       comparison in ("pairwise", "guarded", "review", "answer-span", "answer-order"))
                           for i in range(0, len(cases), size)]
                partitions = [future.result() for future in futures]
                output = [row for rows, _ in partitions for row in rows]
                durations = [t for _, times in partitions for t in times]
        else:
            output, durations = evaluate_partition(cases, policy, hybrid, wider, shared, coverage,
                                                    comparison in ("pairwise", "guarded", "review", "answer-span", "answer-order"))
        runtimes[name] = {'wall_seconds': time.perf_counter() - started,
                          'worker_seconds': sum(durations), 'worker_jobs': len(durations)}
        if coverage:
            assert all('coverage_experiment' in row for row in output)
        outputs[name] = output
        print(name, {k: sum(x[k] for x in output) for k in ('first', 'any','cited_annotated_context')}, flush=True)
    base_name = 'hybrid_semantic_selector' if comparison in ('joint', 'integrated') else next(iter(outputs))
    base = outputs[base_name]
    if comparison == 'sparse':
        for previous, new in zip(base, outputs['sparse_dense'], strict=True):
            audit = new['coverage_experiment']
            assert audit['policy'] == sparse_candidate.POLICY
            old_coords, new_coords = previous['citation_coordinates'], new['citation_coordinates']
            assert new_coords[:len(old_coords)] == old_coords
            assert len(new_coords) == len(old_coords) + audit['added']
            if len(old_coords) >= sparse_candidate.SPARSE_BELOW:
                assert audit['added'] == 0
            if audit['added'] == 0:
                assert previous['selected_spans'] == new['selected_spans']
    if comparison == 'integrated':
        for previous, new in zip(base, outputs['integrated'], strict=True):
            audit = new['coverage_experiment']
            original, combined = previous['citation_coordinates'], new['citation_coordinates']
            assert combined[:len(original)] == original
            assert len(combined) == len(original) + audit['added'] <= 8
            assert audit['added'] == sum(audit[k] for k in ('dense_only', 'lexical_only', 'both'))
            protected = previous['selected_spans'][:2]
            assert new['selected_spans'][:len(protected)] == protected
    if comparison == 'protected':
        for previous, new in zip(base, outputs['protected'], strict=True):
            audit = new['protected_recovery']
            original, combined = previous['citation_coordinates'], new['citation_coordinates']
            assert combined[:len(original)] == original
            assert len(combined) == len(original) + audit['added'] <= 8
            assert new['selected_spans'] == previous['selected_spans']
    if comparison in ('pairwise', 'guarded', 'review', 'answer-span', 'answer-order'):
        for previous, new in zip(base, outputs[comparison], strict=True):
            assert previous['citation_coordinates'] == new['citation_coordinates']
            if comparison in ('guarded', 'answer-span'):
                assert previous['selected_spans'][:2] == new['selected_spans'][:2]
                assert len(previous['selected_spans']) == len(new['selected_spans'])
            if comparison == 'review':
                assert previous['selected_spans'] == new['selected_spans']
            if comparison == 'answer-order':
                def spans(row):
                    return sorted((f['start_offset'], f['end_offset'], f['statement_sha256'])
                                  for f in row['selected_spans'])
                assert spans(previous) == spans(new) and previous['any'] == new['any']
    scores = {}
    for name, rows in outputs.items():
        assert [(r['paper_id'], r['question_id']) for r in rows] == [
            (r['paper_id'], r['question_id']) for r in base]
        scores[name] = {metric: sum(r[metric] for r in rows)
                        for metric in ('first', 'any', 'cited_annotated_context')}
        scores[name]['selected_spans'] = sum(len(r['selected_spans']) for r in rows)
        scores[name]['unmatched_selections'] = sum(r['unmatched_selections'] for r in rows)
        if name == 'protected':
            scores[name]['additional_candidates_shown'] = sum(r['additional_candidate_shown'] for r in rows)
            scores[name]['additional_candidate_exact'] = sum(r['additional_candidate_exact'] for r in rows)
            scores[name]['additional_only_match'] = sum(r['additional_candidate_exact'] and not r['any'] for r in rows)
        if name == 'review':
            scores[name]['review_quotes_shown'] = sum(r['review_quotes_shown'] for r in rows)
            scores[name]['review_candidate_exact'] = sum(r['review_candidate_exact'] for r in rows)
            scores[name]['review_only_match'] = sum(r['review_candidate_exact'] and not r['any'] for r in rows)
        if name == 'answer-order':
            scores[name]['first_slot_moves'] = sum(r['answer_anchor_selected'] for r in rows)
        if name == 'answer-span':
            scores[name]['reader_promotions'] = sum(r['answer_anchor_selected'] for r in rows)
            scores[name]['last_slot_changes'] = sum(
                a['selected_spans'] != b['selected_spans'] for a, b in zip(base, rows, strict=True))
        if name == 'guarded':
            scores[name]['last_slot_changes'] = sum(
                a['selected_spans'] != b['selected_spans'] for a, b in zip(base, rows, strict=True))
        for metric in ('first', 'any'):
            scores[name][metric+'_gains'] = sum(b[metric] and not a[metric] for a, b in zip(base, rows, strict=True))
            scores[name][metric+'_losses'] = sum(a[metric] and not b[metric] for a, b in zip(base, rows, strict=True))
    return {'questions': len(cases), 'shared_database': shared, 'scores': scores, 'cases': outputs,
            'paired_against': base_name, 'runtime': runtimes,
            'evidence_stages': {name: dict(Counter(row['evidence_stage'] for row in rows if 'evidence_stage' in row))
                                for name, rows in outputs.items() if any('evidence_stage' in row for row in rows)}}


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('split', choices=('dev', 'target', 'other', 'new-papers', 'fresh-papers', 'coverage-fresh', 'sparse-fresh', 'integrated-fresh', 'pairwise-fresh', 'slot-fresh', 'slot-confirm', 'review-confirm', 'qa-fresh', 'qa-order-dev'))
    cli.add_argument('output', type=Path)
    cli.add_argument('--train-dev-archive', type=Path)
    cli.add_argument('--comparison', choices=('all', 'reserve', 'joint', 'coverage', 'sparse', 'integrated', 'protected', 'pairwise', 'guarded', 'review', 'answer-span', 'answer-order'), default='all')
    cli.add_argument('--freeze-only', action='store_true', help='Write the label-free cohort manifest without running workers')
    cli.add_argument('--manifest', type=Path, help='Require an exact match to a predeclared cohort')
    cli.add_argument('--workers', type=int, choices=(1, 2, 3, 4), default=1)
    args = cli.parse_args()
    if args.output.exists():
        cli.error('Choose a new output path')
    if args.split in ('dev', 'qa-order-dev'):
        if args.train_dev_archive is None:
            cli.error('--train-dev-archive required for dev')
        cases = (reader_development_cases(args.train_dev_archive)[72:100]
                 if args.split == 'qa-order-dev' else select_cases(read_dev(args.train_dev_archive), 40))
    else:
        papers = read_papers()
        corpus = select_cases(papers, 110)
        if args.split in ('new-papers', 'fresh-papers', 'coverage-fresh', 'sparse-fresh', 'integrated-fresh', 'pairwise-fresh', 'slot-fresh', 'slot-confirm', 'review-confirm', 'qa-fresh'):
            already_used = {row['paper_id'] for row in corpus}
            for _ in range({'new-papers': 0, 'fresh-papers': 1, 'coverage-fresh': 2, 'sparse-fresh': 3, 'integrated-fresh': 4, 'pairwise-fresh': 5, 'slot-fresh': 6, 'slot-confirm': 7, 'review-confirm': 8, 'qa-fresh': 9}[args.split]):
                prior_new = select_cases({key: value for key, value in papers.items() if key not in already_used},
                                         30, topics=None)
                already_used.update(row['paper_id'] for row in prior_new)
            cases = select_cases({key: value for key, value in papers.items() if key not in already_used},
                                 26 if args.split == 'qa-fresh' else 30, topics=None)
        else:
            cases = corpus[:30] if args.split == 'target' else corpus[30:]
    manifest = cohort_manifest(cases)
    if args.manifest and json.loads(args.manifest.read_text()) != manifest:
        cli.error('Cohort differs from the predeclared manifest')
    if args.freeze_only:
        with args.output.open('x') as stream:
            json.dump(manifest, stream, indent=2)
            stream.write('\n')
        raise SystemExit(0)
    if args.split in ('fresh-papers', 'coverage-fresh', 'sparse-fresh', 'integrated-fresh', 'pairwise-fresh', 'slot-fresh', 'slot-confirm', 'review-confirm', 'qa-fresh', 'qa-order-dev') and not args.manifest:
        cli.error('Fresh splits require --manifest from an earlier --freeze-only invocation')
    identity = implementation_identity()
    started_at = datetime.now(timezone.utc).isoformat()
    if args.comparison == 'pairwise':
        artifact = json.loads(Path(os.environ['ARES_PAIRWISE_ARTIFACT']).read_text())
        provenance = artifact['training']
        for field, value in [('paper_id', 'paper_id'), ('question_id', 'question_id'),
                             ('text_sha256', 'text_sha256'), ('question_sha256', 'question_sha256')]:
            if {t[field] for t in provenance} & {r[value] for r in manifest}:
                cli.error(f'Training/evaluation overlap: {field}')
        normalized = {hashlib.sha256(' '.join(c['question'].casefold().split()).encode()).hexdigest()
                      for c in cases}
        if normalized & set(artifact['training_questions_normalized_sha256']):
            cli.error('Training/evaluation overlap: normalized question')
    if args.comparison == 'guarded':
        artifact = json.loads(Path(os.environ['ARES_SLOT_ARTIFACT']).read_text())
        reserved = artifact['training'] + artifact['calibration']
        for field in ('paper_id', 'question_id', 'text_sha256', 'question_sha256'):
            if {t[field] for t in reserved} & {r[field] for r in manifest}:
                cli.error(f'Training/calibration overlap: {field}')
        normalized = {hashlib.sha256(' '.join(c['question'].casefold().split()).encode()).hexdigest()
                      for c in cases}
        if normalized & set(artifact['reserved_questions_normalized_sha256']):
            cli.error('Training/calibration overlap: normalized question')
    if args.comparison in ('answer-span', 'answer-order'):
        model = json.loads(Path(os.environ['ARES_ANSWER_GUARD']).read_text())
        reserved = model['calibration']
        for field in ('paper_id', 'question_id', 'text_sha256', 'question_sha256'):
            if {t[field] for t in reserved} & {r[field] for r in manifest}:
                cli.error(f'Answer-reader development overlap: {field}')
        normalized = {hashlib.sha256(' '.join(c['question'].casefold().split()).encode()).hexdigest()
                      for c in cases}
        if normalized & set(model['normalized_question_sha256']):
            cli.error('Answer-reader development overlap: normalized question')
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
    result.update(**identity, started_at=started_at, completed_at=datetime.now(timezone.utc).isoformat(),
                  cohort=manifest,
                  unmatched_selection_scope='Outside annotated paragraphs; not a validated false/irrelevant scientific assertion.')
    if args.comparison == 'joint':
        result['joint_sha256'] = joint_candidate.load_model()[1]
    if args.comparison == 'reserve':
        result['reserve_sha256'] = candidate.load_model()[1]
    if args.split in ('dev', 'qa-order-dev'):
        from scripts.evaluate_question_ranker import TRAIN_SHA256
        result['evaluated_archive_sha256'] = TRAIN_SHA256
    else:
        result['evaluated_archive_sha256'] = SHA256
    if args.comparison == 'coverage':
        result['coverage_policy'] = coverage_candidate.POLICY
    if args.comparison == 'sparse':
        result['coverage_policy'] = sparse_candidate.POLICY
    if args.comparison == 'pairwise':
        result['pairwise_sha256'] = pairwise.load_model()[1]
    if args.comparison == 'answer-order':
        result['answer_order_sha256'] = answer_order.load_model()[1]
    if args.comparison == 'answer-span':
        result['answer_span_sha256'] = answer.load_model()[1]
    if args.comparison == 'review':
        result['review_sha256'] = evidence_review_reserve.load_model()[1]
    if args.comparison == 'guarded':
        result['guarded_sha256'] = guarded.load_model()[1]
    if args.comparison == 'protected':
        result['protected_sha256'] = protected_evidence.load_model()[1]
    if args.comparison == 'integrated':
        result['integrated_sha256'] = integrated.load_model()[1]
    if args.comparison in ('joint', 'coverage', 'sparse', 'integrated', 'protected', 'pairwise', 'guarded', 'review', 'answer-span', 'answer-order') and args.split in ('target', 'other'):
        reference = Path(__file__).resolve().parents[1] / 'docs/context-reserve-results-2026-12-10.json'
        result['historical_baseline_reproduction'] = baseline_agreement(result, json.loads(reference.read_text()))
    with args.output.open('x', encoding='utf-8') as fh:
        json.dump(result, fh, indent=2)
        fh.write('\n')
    print(json.dumps(result['scores'], sort_keys=True))
    if not result.get('historical_baseline_reproduction', {'matched': True})['matched']:
        raise ValueError('Historical baseline did not reproduce; inspect the saved receipt before interpreting gains')
