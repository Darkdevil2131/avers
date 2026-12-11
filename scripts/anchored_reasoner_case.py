"""Check one reproducible QASPER paper through the pinned local reasoner."""

import argparse
from hashlib import file_digest
import json
import os
from pathlib import Path
import secrets
from tempfile import TemporaryDirectory

from fastapi.testclient import TestClient

from ares import anchored_ranker
from ares.api import create_app
from ares.replay import verify_findings
from scripts.qasper_workload import read_papers, select_cases
from scripts.real_publication_reasoner_smoke import MODEL_SHA


def rehearse(model):
    with model.open('rb') as data:
        if file_digest(data, 'sha256').hexdigest() != MODEL_SHA:
            raise ValueError('Unexpected local Qwen model digest')
    paper = '1610.03955'
    case = select_cases({paper: read_papers()[paper]}, 1)[0]
    os.environ.update(ARES_REASONER_MODEL=str(model.resolve()), ARES_LEXICAL_ONLY='1',
                      ARES_PASSAGE_BACKFILL='1', ARES_FINDING_SELECTOR=anchored_ranker.POLICY,
                      ARES_REASONER_CPU_THREADS='4', ARES_PROPOSAL_GROUNDING='sentence-id-v1',
                      ARES_CLAIM_REVIEW='off', ARES_QUEUE_MODE='db', HF_HUB_OFFLINE='1')
    key = secrets.token_urlsafe(40)
    with TemporaryDirectory(prefix='ares-anchor-reasoner-') as folder:
        app = create_app(Path(folder) / 'ares.db', {'reader': key}, auto_process=False)
        with TestClient(app, headers={'Authorization': 'Bearer ' + key}) as api:
            project = '/projects/' + api.post('/projects', json={'name': 'Question evidence routing'}).raise_for_status().json()['id']
            api.post(project + '/sources', json=case['source']).raise_for_status()
            ids = []
            for mode in ('evidence_only', 'investigate'):
                start = api.post(project + '/runs', json={'question': case['question'], 'mode': mode,
                                                         'external': False, 'crossref': False}).raise_for_status().json()
                assert start['status'] == 'queued' and app.state.engine.run_once()
                ids.append(project + '/runs/' + start['id'])
            reports = [api.get(run + '/report').raise_for_status().json() for run in ids]
            for run, report in zip(ids, reports, strict=True):
                assert report['assessment'] == 'inconclusive'
                assert verify_findings(api.get(run + '/replay.json').raise_for_status().json())['match']
                for citation in report['citations']:
                    assert case['source']['text'][citation['start_offset']:citation['end_offset']] == citation['quote']
            base, model_report = reports
            assert base['findings'] == model_report['findings']
            reasoner = model_report['reasoner']
            context = reasoner['context_selection']
            supplement = context['supplemental_citation']
            assert len(context['citation_labels']) <= 3 and context['citation_labels'][-1] == supplement
            assert supplement not in [c['label'] for c in model_report['citations'][:3]]
            assert base['reasoner']['status'] == 'not_requested'
            assert reasoner['model_sha256'] == MODEL_SHA and reasoner['generation_seconds'] > 0
            models = [p for p in model_report['hypotheses'] if p['kind'] == 'model_generated_candidate']
            return {'paper_id': paper, 'question_id': case['question_id'], 'policy': anchored_ranker.POLICY,
                    'evidence_replayed': True, 'inference_context': context,
                    'reasoner_status': reasoner['status'], 'reasoner_reason': reasoner.get('reason'),
                    'model_sha256': reasoner['model_sha256'],
                    'generation_seconds': reasoner['generation_seconds'],
                    'model_candidates': len(models),
                    'model_selected_supplement': any(p['citation'] == supplement for p in models),
                    'assessment': model_report['assessment'],
                    'scope': 'Selected development example; proves the supplemental passage reached the local model, not benchmark accuracy.'}


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('model', type=Path)
    cli.add_argument('output', type=Path)
    args = cli.parse_args()
    if args.output.exists():
        cli.error('Choose a new output path.')
    result = rehearse(args.model)
    with args.output.open('x') as output:
        json.dump(result, output, indent=2)
        output.write('\n')
    print(json.dumps(result, indent=2))
