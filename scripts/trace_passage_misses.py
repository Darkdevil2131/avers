"""Trace baseline retrieval on known misses; score locked coordinates offline."""
import argparse
import json
import secrets
import subprocess
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi.testclient import TestClient

from ares import research
from ares.api import create_app
from ares.retrieval import DENSE
from scripts.qasper_workload import SHA256, read_papers, select_cases


def rank_stage(offsets, spans, source_id, length):
    if any(sid != source_id or not 0 <= left < right <= length
           for sid, left, right in offsets):
        raise ValueError('Unexpected source or coordinates in retrieval trace')
    return next((i for i, (_, left, right) in enumerate(offsets, 1)
                 if any(min(right, b) - max(left, a) >= 30 for a, b in spans)), None)


def explain(ranks):
    if ranks['expanded'] is not None:
        return 'retrieved'
    for stage in ('indexed', 'fusion', 'shortlist', 'selected'):
        if ranks[stage] is None:
            return {'indexed': 'no_indexed_chunk', 'fusion': 'outside_lexical_and_dense_pool',
                    'shortlist': 'dropped_at_fusion_cap',
                    'selected': 'below_final_passage_budget'}[stage]
    return 'lost_after_selection'


def capture(db_file, source, question):
    # The authenticated worker gets only inputs. No annotation, gold span,
    # expected observation or outcome is included in this call.
    key = secrets.token_urlsafe(40)
    app = create_app(db_file, {'reader': key}, auto_process=False)
    trace = {}
    original = research.hybrid_search

    def traced(storage, db, project_id, question, *args, **kwargs):
        if trace:
            raise ValueError('Expected exactly one local retrieval')
        passages, details = original(storage, db, project_id, question, *args, **kwargs,
                                     trace=trace.__setitem__)
        # Measure an independent admission ceiling without letting it affect
        # the response. Inputs have the same scope as the actual retrieval.
        wide = storage.search(db, project_id, question, limit=32, per_snapshot=16,
                              exclude_digest=kwargs.get('exclude_digest'),
                              exclude_draft_inputs=kwargs.get('exclude_draft_inputs', False))
        trace['wide_lexical_probe'] = tuple((row['source_id'], row['start_offset'], row['end_offset'])
                                           for row in wide)
        return passages, details

    try:
        research.hybrid_search = traced
        with TestClient(app, headers={'Authorization': 'Bearer ' + key}) as api:
            p = api.post('/projects', json={'name': 'Passage pipeline audit'}).raise_for_status().json()
            root = '/projects/' + p['id']
            stored = api.post(root + '/sources', json=source).raise_for_status().json()
            run = api.post(root + '/runs', json={'question': question, 'mode': 'evidence_only',
                                                 'external': False}).raise_for_status().json()
            assert run['status'] == 'queued' and app.state.engine.run_once()
            report = api.get(root + '/runs/' + run['id'] + '/report').raise_for_status().json()
        assert report['assessment'] == 'inconclusive' and report['retrieval']['reranked']
        actual = tuple((row['source_id'], row['start_offset'], row['end_offset'])
                       for row in report['citations'])
        assert actual == trace['expanded']
        assert all(source['text'][row['start_offset']:row['end_offset']] == row['quote']
                   for row in report['citations'])
        return stored['id'], trace
    finally:
        research.hybrid_search = original


def diagnostic(reference):
    corpus = select_cases(read_papers(), 110)
    rows = []
    with TemporaryDirectory(prefix='ares-retrieval-trace-') as folder:
        for label, cases in (('target', corpus[:30]), ('other', corpus[30:])):
            past = reference['cohorts'][label]['cases']['hybrid_semantic_selector']
            for previous, case in zip(past, cases, strict=True):
                key = (case['paper_id'], case['question_id'])
                if key != (previous['paper_id'], previous['question_id']):
                    raise ValueError('Historical workload is not the pinned corpus')
                if previous['evidence_stage'] != 'retrieval':
                    continue
                sid, trace = capture(Path(folder) / f'{len(rows)}.db', case['source'], case['question'])
                ranks = {stage: rank_stage(items, case['gold_spans'], sid, len(case['source']['text']))
                         for stage, items in trace.items()}
                reason = explain(ranks)
                if reason == 'retrieved':
                    raise ValueError('Reported historical retrieval miss did not reproduce')
                rows.append({'cohort': label, 'paper_id': key[0], 'question_id': key[1],
                             'eligible_chunk_first_rank': ranks,
                             'pool_sizes': {s: len(items) for s, items in trace.items()},
                             'first_missing_stage': reason})
    return rows


def main():
    import os
    from ares import semantic_evidence_ranker
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    if args.output.exists():
        parser.error('Choose a new output path')
    os.environ.update(ARES_FINDING_SELECTOR=semantic_evidence_ranker.POLICY, ARES_LEXICAL_ONLY='0',
                      ARES_CLAIM_REVIEW='off', ARES_PASSAGE_BACKFILL='0', ARES_QUEUE_MODE='db')
    ref = Path(__file__).resolve().parents[1] / 'docs/context-reserve-results-2026-12-10.json'
    reference = json.loads(ref.read_text())
    rows = diagnostic(reference)
    reference_models = reference['evaluation_identities']
    assert DENSE.artifact_hash == reference_models['embedding_sha256']
    assert DENSE.reranker_identity() == reference_models['reranker_sha256']
    receipt = {'git_sha': subprocess.check_output(['git', 'rev-parse', 'HEAD'], text=True).strip(),
               'scope': 'Known historical misses only; trace diagnostic, not an accuracy benchmark.',
               'archive_sha256': SHA256, 'embedding_sha256': DENSE.artifact_hash,
               'reranker_sha256': DENSE.reranker_identity(),
               'missing_stages': dict(Counter(row['first_missing_stage'] for row in rows)),
               'cases': rows}
    with args.output.open('x') as stream:
        json.dump(receipt, stream, indent=2)
        stream.write('\n')
    print(receipt['missing_stages'], flush=True)


if __name__ == '__main__':
    main()
