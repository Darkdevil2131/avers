"""Exercise repeated local-model jobs through an isolated API and worker.

This uses a temporary SQLite database with synthetic or pinned QASPER sources. It starts no remote
services and does not establish scientific validity or production capacity.
"""

import argparse
import concurrent.futures
import hashlib
import json
import os
from pathlib import Path
import secrets
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time

import httpx


def stop(process):
    if process.poll() is not None:
        return
    try:
        os.killpg(process.pid, signal.SIGTERM)
        process.wait(timeout=10)
    except subprocess.TimeoutExpired:
        os.killpg(process.pid, signal.SIGKILL)
        process.wait()
    except ProcessLookupError:
        pass


def verified_model_return(attempt, model_sha256):
    """Require telemetry from a returned model process, even if its proposal was rejected."""
    elapsed = attempt.get('generation_seconds')
    rss = attempt.get('peak_process_rss_kib')
    return (
        isinstance(model_sha256, str) and len(model_sha256) == 64
        and attempt.get('model_sha256') == model_sha256
        and attempt.get('status') in {'completed', 'abstained', 'rejected'}
        and type(elapsed) in (int, float) and 0 < elapsed < 1000
        and type(rss) is int and rss > 0
    )


def report_attempts(reasoner, model_sha256):
    attempts = []
    initial = reasoner.get('initial_attempt')
    for attempt in ([initial] if isinstance(initial, dict) else []) + [reasoner]:
        metrics = {key: attempt[key] for key in ('status', 'reason', 'model_sha256',
                   'peak_process_rss_kib', 'generation_seconds', 'cpu_threads') if key in attempt}
        metrics['verified_return'] = verified_model_return(attempt, model_sha256)
        attempts.append(metrics)
    return attempts


def annotated_location(item, quote_key, source_id, source_text, annotated_spans):
    """Score a real selected location, not a matching fragment elsewhere."""
    left, right = item.get('start_offset'), item.get('end_offset')
    quote = item.get(quote_key)
    return (
        item.get('source_id') == source_id
        and type(left) is int and type(right) is int and 0 <= left < right <= len(source_text)
        and isinstance(quote, str) and bool(quote.strip()) and source_text[left:right] == quote
        and any(start <= left < right <= end for start, end in annotated_spans)
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--mode', choices=['investigate', 'evidence_only'], default='investigate')
    parser.add_argument('--corpus', choices=['synthetic', 'qasper'], default='synthetic')
    parser.add_argument('--users', type=int, default=3, choices=range(1, 31))
    parser.add_argument('--rounds', type=int, default=3, choices=range(1, 11))
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    configured_model = os.environ.get('ARES_REASONER_MODEL', '')
    model = Path(configured_model)
    if args.mode == 'investigate' and (not configured_model or not model.is_file()):
        parser.error('Set ARES_REASONER_MODEL to an existing local model file.')
    if args.output.exists():
        parser.error('Choose a new output file to preserve previous results.')

    model_hash = None
    if args.mode == 'investigate':
        digest = hashlib.sha256()
        with model.open('rb') as stream:
            for block in iter(lambda: stream.read(1024 * 1024), b''):
                digest.update(block)
        model_hash = digest.hexdigest()
    result = {'mode': args.mode, 'model_sha256': model_hash, 'users': args.users, 'rounds': args.rounds,
              'jobs': [], 'health_checks': 0, 'health_max_ms': 0, 'submission_start_spread_ms': [],
              'grounding_policy': os.getenv('ARES_PROPOSAL_GROUNDING', 'verbatim-v1'),
              'configured_cpu_threads': os.getenv('ARES_REASONER_CPU_THREADS', '2'),
              'errors': [], 'all_jobs_completed': False, 'all_inferences_completed': False,
              'scope': 'Synthetic data, localhost HTTP, one worker and disposable SQLite.',
              'limits': ['Paragraph overlap measures retrieval relevance only. No expert scientific assessment.',
                         'No production host, PostgreSQL, or always-on cost verification.',
                         'Reported peak RSS covers one model subprocess on Linux, excluding the API, database and other workers.']}
    cases = None
    if args.corpus == 'qasper':
        from qasper_workload import read_papers, select_cases, SHA256
        cases = select_cases(read_papers(), args.users)
        result.update(corpus='QASPER test v0.3', corpus_sha256=SHA256,
                      scope='One real NLP paper and one reader question per user, offline after preparation, one worker and SQLite.')
    started = time.monotonic()
    processes = []
    with tempfile.TemporaryDirectory(prefix='ares-soak-') as folder:
        folder = Path(folder)
        credentials = {f'qa{i}': secrets.token_urlsafe(40) for i in range(args.users)}
        with socket.socket() as sock:
            sock.bind(('127.0.0.1', 0))
            port = sock.getsockname()[1]
        env = dict(os.environ, ARES_DATABASE=str(folder / 'test.db'), ARES_QUEUE_MODE='db',
                   ARES_CREDENTIALS=json.dumps(credentials), ARES_REASONER_MODEL=str(model.resolve()))
        if args.mode == 'evidence_only':
            env.pop('ARES_REASONER_MODEL')
            env['ARES_LEXICAL_ONLY'] = '1'
        env.pop('ARES_WORKER_DATABASE', None)
        worker_env = dict(env)
        worker_env.pop('ARES_CREDENTIALS')
        base_url = f'http://127.0.0.1:{port}'
        with (folder / 'process.log').open('w') as log:
            def spawn(command, process_env):
                process = subprocess.Popen(command, env=process_env, stdout=log, stderr=log, start_new_session=True)
                processes.append(process)
                return process

            def client(index):
                return httpx.Client(base_url=base_url, timeout=15, trust_env=False,
                                    headers={'Authorization': 'Bearer ' + credentials[f'qa{index}']})

            try:
                api = spawn([sys.executable, '-m', 'uvicorn', 'ares.api:app_factory', '--factory',
                             '--host', '127.0.0.1', '--port', str(port), '--no-access-log'], env)
                for _ in range(100):
                    if api.poll() is not None:
                        raise RuntimeError('API exited before readiness.')
                    try:
                        with httpx.Client(base_url=base_url, timeout=2, trust_env=False) as ready:
                            if ready.get('/health').status_code == 200:
                                break
                    except httpx.HTTPError:
                        pass
                    time.sleep(.1)
                else:
                    raise RuntimeError('API readiness deadline exceeded.')
                projects = []
                for i in range(args.users):
                    with client(i) as session:
                        response = session.post('/projects', json={'name': f'Isolated workload user {i}'})
                        response.raise_for_status()
                        project_id = response.json()['id']
                        if cases:
                            source = cases[i]['source']
                            question = cases[i]['question']
                        else:
                            text = (f'Synthetic test source for user {i}. Coating adhesion decreased after exposure '
                                    'to high humidity. Water uptake was measured before the adhesion test.')
                            source = {'url': f'https://example.org/synthetic-soak-{i}', 'title': 'Synthetic coating fixture',
                                      'text': text, 'license_status': 'synthetic test content'}
                            question = 'How might humidity affect coating adhesion?'
                        response = session.post(f'/projects/{project_id}/sources', json=source)
                        response.raise_for_status()
                        projects.append({'id': project_id, 'source': response.json()['id'],
                                         'text': source['text'], 'question': question})
                worker = spawn([sys.executable, '-m', 'ares.cli', 'worker'], worker_env)
                with httpx.Client(base_url=base_url, timeout=5, trust_env=False) as health:
                    for round_number in range(args.rounds):
                        start_together = threading.Barrier(args.users, timeout=15)

                        def submit(index):
                            with client(index) as session:
                                start_together.wait()
                                begin = time.monotonic()
                                response = session.post(f"/projects/{projects[index]['id']}/runs", json={
                                    'question': projects[index]['question'], 'external': False,
                                    'crossref': False, 'mode': args.mode})
                                response.raise_for_status()
                                return {'id': response.json()['id'], 'started': begin,
                                        'submission_ms': round((time.monotonic() - begin) * 1000, 2)}
                        with concurrent.futures.ThreadPoolExecutor(max_workers=args.users) as pool:
                            runs = list(pool.map(submit, range(args.users)))
                        starts = [run['started'] for run in runs]
                        result['submission_start_spread_ms'].append(round((max(starts) - min(starts)) * 1000, 2))
                        pending = set(range(args.users))
                        deadline = time.monotonic() + 360 * max(1, (args.users + 2) // 3)
                        while pending and time.monotonic() < deadline:
                            begin = time.monotonic()
                            health.get('/health').raise_for_status()
                            result['health_checks'] += 1
                            result['health_max_ms'] = max(result['health_max_ms'], round((time.monotonic() - begin) * 1000, 2))
                            if worker.poll() is not None:
                                raise RuntimeError('Worker exited before completing the queue.')
                            for i in sorted(pending):
                                with client(i) as session:
                                    route = f"/projects/{projects[i]['id']}/runs/{runs[i]['id']}"
                                    response = session.get(route)
                                    response.raise_for_status()
                                    state = response.json()['status']
                                    if state not in {'completed', 'failed', 'cancelled'}:
                                        continue
                                    job = {'user_index': i, 'round': round_number + 1, 'status': state,
                                           'queue_to_report_seconds': round(time.monotonic() - runs[i]['started'], 2),
                                           'submission_ms': runs[i]['submission_ms']}
                                    if state == 'completed':
                                        response = session.get(route + '/report')
                                        response.raise_for_status()
                                        report = response.json()
                                        job['reasoner_status'] = report['reasoner']['status']
                                        job['reasoner_reason'] = report['reasoner'].get('reason')
                                        reasoner = report['reasoner']
                                        attempts = report_attempts(reasoner, model_hash) if args.mode == 'investigate' else []
                                        job['model_attempts'] = attempts
                                        job['model_generation_verified'] = any(a['verified_return'] for a in attempts)
                                        job['retrieval_mode'] = report['retrieval']['mode']
                                        job['reranked'] = report['retrieval'].get('reranked', False)
                                        job['citation_count'] = len(report['citations'])
                                        job['citation_integrity'] = bool(report['citations']) and all(
                                            c['source_id'] == projects[i]['source'] and
                                            c['quote'] == projects[i]['text'][c['start_offset']:c['end_offset']]
                                            for c in report['citations'])
                                        if cases:
                                            job['paper_id'] = cases[i]['paper_id']
                                            job['question_id'] = cases[i]['question_id']
                                            model_items = [p for p in report['hypotheses'] if p['kind'] == 'model_generated_candidate']
                                            source_id, source_text = projects[i]['source'], projects[i]['text']
                                            gold_spans = cases[i]['gold_spans']
                                            job['model_basis_in_annotated_paragraph'] = any(
                                                annotated_location(p, 'basis_quote', source_id, source_text, gold_spans)
                                                for p in model_items)
                                            job['source_resolved_proposals'] = sum('evidence_id' in p for p in model_items)
                                            for p in model_items:
                                                if 'evidence_id' in p:
                                                    assert p['basis_quote'] == projects[i]['text'][p['start_offset']:p['end_offset']]
                                            selected = [annotated_location(f, 'statement', source_id, source_text, gold_spans)
                                                        for f in report['findings']]
                                            job['annotated_paragraph_selected'] = any(selected)
                                            job['first_finding_in_annotated_paragraph'] = bool(selected and selected[0])
                                        job['assessment'] = report['assessment']
                                        rejected = report['critique'].get('rejected_proposals', [])
                                        job['model_proposals_retained'] = sum(
                                            p['kind'] == 'model_generated_candidate' for p in report['hypotheses'])
                                        job['fallback_candidates'] = sum(
                                            p['kind'] != 'model_generated_candidate' for p in report['hypotheses'])
                                        job['rejected_candidates'] = len(rejected)
                                        job['rejected_candidate_details'] = [
                                            {'statement': item['candidate']['statement'],
                                             'reasons': item['check']['reasons']}
                                            for item in rejected]
                                    result['jobs'].append(job)
                                    pending.remove(i)
                                    print(json.dumps(job), flush=True)
                            if pending:
                                time.sleep(.5)
                        if pending:
                            raise RuntimeError('Queue did not finish before the deadline.')
                result['all_jobs_completed'] = len(result['jobs']) == args.users * args.rounds and all(
                    job['status'] == 'completed' and job.get('citation_integrity') for job in result['jobs'])
                expected = 'completed' if args.mode == 'investigate' else 'not_requested'
                result['requested_mode_completed'] = result['all_jobs_completed'] and all(
                    job.get('reasoner_status') == expected and
                    (args.mode != 'investigate' or job.get('model_generation_verified'))
                    for job in result['jobs'])
                result['all_inferences_completed'] = (
                    result['requested_mode_completed'] if args.mode == 'investigate' else None)
                if cases:
                    result['jobs_matching_annotated_paragraph'] = sum(
                        job.get('annotated_paragraph_selected', False) for job in result['jobs'])
                    result['jobs_with_first_finding_in_annotated_paragraph'] = sum(
                        job.get('first_finding_in_annotated_paragraph', False) for job in result['jobs'])
                    result['jobs_with_model_basis_in_annotated_paragraph'] = sum(
                        job.get('model_basis_in_annotated_paragraph', False) for job in result['jobs'])
                    result['quality_denominator'] = args.users * args.rounds
                    result['jobs_with_verified_generation'] = sum(
                        job.get('model_generation_verified', False) for job in result['jobs'])
                    if args.mode == 'investigate':
                        result['publication_workload_completed'] = (
                            result['all_jobs_completed'] and result['jobs_with_verified_generation'] == args.users * args.rounds)
            except Exception as exc:
                result['errors'].append({'type': type(exc).__name__, 'message': str(exc)[:300]})
            finally:
                for process in processes:
                    stop(process)
    result['elapsed_seconds'] = round(time.monotonic() - started, 2)
    jobs = result['jobs']
    elapsed = sorted(job['queue_to_report_seconds'] for job in jobs)
    result['queue_p95_seconds'] = elapsed[(95 * len(elapsed) + 99) // 100 - 1] if elapsed else None
    result['jobs_with_verified_generation_and_retained_model_candidate'] = sum(
        bool(job.get('model_generation_verified') and job.get('model_proposals_retained')) for job in jobs)
    result['jobs_with_fallback_and_no_model_candidate'] = sum(
        bool(job.get('fallback_candidates') and not job.get('model_proposals_retained')) for job in jobs)
    result['model_proposals_retained'] = sum(job.get('model_proposals_retained', 0) for job in jobs)
    result['model_proposals_rejected'] = sum(job.get('rejected_candidates', 0) for job in jobs)
    rss = [a['peak_process_rss_kib'] for job in jobs for a in job.get('model_attempts', []) if 'peak_process_rss_kib' in a]
    result['max_model_process_rss_kib'] = max(rss, default=None)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open('x', encoding='utf-8') as output:
        json.dump(result, output, indent=2)
        output.write('\n')
    print(json.dumps(result, indent=2), flush=True)
    # Published-paper workload checks real generation and exact citations. Output rejections
    # and paragraph selection remain explicit quality outcomes, independent of job completion.
    gate = 'publication_workload_completed' if cases and args.mode == 'investigate' else 'requested_mode_completed'
    if not result.get(gate):
        raise SystemExit(1)


if __name__ == '__main__':
    main()
