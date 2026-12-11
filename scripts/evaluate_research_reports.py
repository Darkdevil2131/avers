"""Score database-backed reports against public SciFact annotations in a shared corpus."""

import argparse
from collections import Counter
import json
import os
from pathlib import Path
import random
import secrets
from tempfile import TemporaryDirectory

from fastapi.testclient import TestClient

from ares.agents import extract
from ares.api import create_app
from ares import rationale_ranker, semantic_evidence_ranker, study_ranker
from ares.study_ranker import SELECTORS
from compare_sentence_selection import DIGEST, load_corpus, previous_claims
from research_report_diagnostics import diagnose_evidence, paired_selector_counts, reserve_shadow_slot


SHADOW_SLOT = 'study-v2-plus-linear-top-v1'


def comparison_manifest(policies, active):
    result = {name: {'model_sha256': model()[1], 'paired_counts': Counter()}
              for name, (_, model) in policies.items()}
    if policies and active == study_ranker.POLICY:
        result[SHADOW_SLOT] = {'component_digests': {
            study_ranker.POLICY: study_ranker.load_model()[1],
            rationale_ranker.POLICY: rationale_ranker.load_model()[1],
        }, 'paired_counts': Counter(), 'scope': 'offline prototype; not a serving policy'}
    return result


def compare_selectors(report, claim, corpus, policies, manifest):
    comparisons = {}
    for name, (select, _) in policies.items():
        shadow = {**report, 'findings': select(report['citations'], claim['claim'])}
        comparisons[name] = diagnose_evidence(claim, corpus, shadow)
        if name == rationale_ranker.POLICY and SHADOW_SLOT in manifest:
            selected = reserve_shadow_slot(report['findings'], shadow['findings'])
            comparisons[SHADOW_SLOT] = diagnose_evidence(claim, corpus, {**report, 'findings': selected})
    return comparisons


def evaluate(folder, split, *, exclude_previous_cohorts=False, compare_existing_selectors=False):
    claims, corpus = load_corpus(split)
    if split == 'train':
        dev, _ = load_corpus()
        used_studies = {d for c in dev for d in c.get('evidence', {})}
        claims = [c for c in claims if not (set(c.get('evidence', {})) & used_studies)]
    excluded = previous_claims()
    if exclude_previous_cohorts:
        archive = Path(__file__).resolve().parents[1] / 'docs/report-selection-2026-12-01.json'
        for cohort in json.loads(archive.read_text()):
            excluded.update(row['claim_id'] for row in cohort['cases'])
        train, _ = load_corpus('train')
        development, _ = load_corpus('dev')
        seen_studies = {doc for claim in train + development if claim['id'] in excluded
                        for doc in claim.get('evidence', {})}
        claims = [claim for claim in claims if not set(claim.get('evidence', {})) & seen_studies]
    positives = sorted((c for c in claims if c['id'] not in excluded and c.get('evidence')),
                       key=lambda c: c['id'])
    controls = sorted((c for c in claims if c['id'] not in excluded and not c.get('evidence')),
                      key=lambda c: c['id'])[:8]
    if split == 'train':
        random.Random(20261201).shuffle(positives)
        positives = positives[:50]
    needed = {doc for claim in positives for doc in claim['evidence']}
    distractors = sorted(set(corpus) - needed)
    random.Random(20261201).shuffle(distractors)
    chosen = sorted(needed | set(distractors[:1000-len(needed)]))
    token = secrets.token_urlsafe(36)
    app = create_app(folder/'study.db', {'reviewer': token}, auto_process=False)
    outcomes = []
    totals = Counter()
    baseline = Counter()
    diagnostic_stages = Counter()
    compared = {name: pair for name, pair in SELECTORS.items()
                if compare_existing_selectors and name not in {app.state.engine.finding_policy, semantic_evidence_ranker.POLICY}}
    selector_summary = comparison_manifest(compared, app.state.engine.finding_policy)
    with TestClient(app, headers={'Authorization': 'Bearer ' + token}) as api:
        project = api.post('/projects', json={'name': 'SciFact evaluation'}).raise_for_status().json()['id']
        with app.state.storage.connect() as db:
            for doc in chosen:
                item = corpus[doc]
                app.state.storage.add_source(db, project, {
                    'url': 'https://scifact.apps.allenai.org/corpus/' + doc,
                    'title': item['title'], 'text': ' '.join(item['abstract']), 'study_id': doc,
                    'license_status': 'SciFact evaluation corpus', 'origin': 'benchmark_abstract',
                }, 'evaluation')
        for claim in positives + controls:
            route = f'/projects/{project}/runs'
            rid = api.post(route, json={'question': claim['claim'], 'external': False}).raise_for_status().json()['id']
            assert app.state.engine.run_once()
            report = api.get(f'{route}/{rid}/report').raise_for_status().json()
            if report['retrieval']['mode'] != 'lexical' or report['reasoner']['status'] != 'unavailable':
                raise RuntimeError('Use a clean environment with the local models unconfigured.')
            gold = {doc: {corpus[doc]['abstract'][i] for g in groups for i in g['sentences']}
                    for doc, groups in claim['evidence'].items()}
            cited = {c['label']: c['study_id'] for c in report['citations']}
            hits = [any(sentence in f['statement'] or f['statement'] in sentence
                        for sentence in gold.get(cited[f['citation']], ())) for f in report['findings']]
            prior = extract(report['citations'], claim['claim'], diversify=True,
                            rank_fallback=True, include_reported=True)
            before = [any(sentence in f['statement'] or f['statement'] in sentence
                          for sentence in gold.get(cited[f['citation']], ())) for f in prior]
            has_rationale = any(sentence in c['quote'] for c in report['citations']
                                for sentence in gold.get(c['study_id'], ()))
            got_doc = bool(set(cited.values()) & set(gold))
            entry = {'claim_id': claim['id'], 'annotated_documents': sorted(gold),
                     'retrieved_documents': list(dict.fromkeys(cited.values())), 'selected_matches': hits,
                     'prior_matches': before, 'complete_rationale_sentence_retrieved': has_rationale,
                     'assessment': report['assessment']}
            entry['evidence_audit'] = diagnose_evidence(claim, corpus, report)
            diagnostic_stages[entry['evidence_audit']['stage']] += 1
            if compared:
                compared_case = compare_selectors(report, claim, corpus, compared, selector_summary)
                entry['shadow_selectors'] = compared_case
                if gold:
                    current = entry['evidence_audit']['complete_rationale_matches']
                    for name, audit in compared_case.items():
                        candidate = audit['complete_rationale_matches']
                        selector_summary[name]['paired_counts'].update(paired_selector_counts(current, candidate))
            outcomes.append(entry)
            if gold:
                baseline['first_selection_matches'] += bool(before and before[0])
                baseline['any_selection_matches'] += any(before)
                baseline['matches'] += sum(before)
                baseline['selected'] += len(before)
                totals['complete_rationale_sentence_retrieved'] += has_rationale
                totals['annotated_claims'] += 1
                totals['retrieved_any_annotated_document'] += got_doc
                totals['first_selection_matches'] += bool(hits and hits[0])
                totals['any_selection_matches'] += any(hits)
                totals['annotated_document_retrieved_but_no_matching_selection'] += got_doc and not any(hits)
                totals['matches'] += sum(hits)
                totals['selected'] += len(hits)
            else:
                totals['unannotated_controls'] += 1
                totals['controls_inconclusive'] += report['assessment'] == 'inconclusive'
            totals['inconclusive_reports'] += report['assessment'] == 'inconclusive'
    for item in selector_summary.values():
        item['annotated_cases'] = totals['annotated_claims']
    return {'dataset_sha256': DIGEST, 'public_split': split, 'baseline_v3': dict(baseline), 'documents': len(chosen), 'totals': dict(totals),
            'strict_evidence_stages': dict(diagnostic_stages), 'cases': outcomes,
            'active_selector': app.state.engine.finding_policy, 'selector_comparison': selector_summary,
            'scope': 'Public SciFact annotated claims outside historical benchmark IDs, with all annotated papers included in one shared 1000-abstract corpus. Report creation, queued worker, lexical retrieval and evidence selection via disposable SQLite. No article IDs or labels are passed in the submitted questions.',
            'limits': 'Restricted corpus, no live discovery or local model inference. Unannotated controls have no supplied rationale. An inconclusive assessment alone does not demonstrate calibrated abstention.'}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--split', choices=['dev', 'train'], default='dev')
    parser.add_argument('--exclude-previous-cohorts', action='store_true',
                        help='Exclude claim IDs and annotated studies from the previous saved evaluations.')
    parser.add_argument('--compare-existing-selectors', action='store_true',
                        help='Score existing offline selectors against the same worker passages without changing serving policy.')
    args = parser.parse_args()
    if os.environ.get('ARES_REASONER_MODEL'):
        parser.error('Unset the reasoner for the model-free evaluation.')
    with TemporaryDirectory() as temp:
        result = evaluate(Path(temp), args.split, exclude_previous_cohorts=args.exclude_previous_cohorts,
                          compare_existing_selectors=args.compare_existing_selectors)
    with args.output.open('x') as output:
        json.dump(result, output, indent=2)
        output.write('\n')
    print(json.dumps({'baseline_v3': result['baseline_v3'], 'reports': result['totals'],
                      'strict_evidence_stages': result['strict_evidence_stages'],
                      'active_selector': result['active_selector'],
                      'selector_comparison': result['selector_comparison']}, indent=2))
