"""Software export boundaries; these fixtures are not scientific evaluation."""

import copy
import hashlib
import subprocess

import pytest

from ares import evidence_review_reserve, protected_evidence
from ares.report_export import export_markdown
from ares.review_quote_export import optional_quote_lines, optional_quote_projection

TEXT = 'The software fixture records a distinct additional measurement for export testing.'


def payload():
    citation = {'label': 'S1', 'source_id': 'paper', 'quote': TEXT, 'start_offset': 20,
                'end_offset': 20 + len(TEXT), 'digest': hashlib.sha256(TEXT.encode()).hexdigest(),
                'title': 'Software fixture', 'url': 'https://europepmc.org/articles/PMC99999999',
                'origin': 'europepmc_fulltext', 'license_status': 'https://creativecommons.org/licenses/by/4.0/',
                'source_trace': {'status': 'verified_original'}}
    quote = {'citation': 'S1', 'source_id': 'paper', 'statement': TEXT,
             'start_offset': 20, 'end_offset': 20 + len(TEXT)}
    return {'citations': [citation], 'findings': [], 'review_candidates': [quote],
            'execution': {'finding_selection': evidence_review_reserve.POLICY}}


def test_export_retains_exact_quote_locator_and_separate_review_scope():
    report = payload()
    before = copy.deepcopy(report)
    output = export_markdown('# Saved primary findings', report, [])
    assert TEXT in output and 'Additional quotes for review' in output
    assert 'do not replace primary findings or change the assessment' in output
    assert f"20–{20+len(TEXT)}" in output and report['citations'][0]['digest'] in output
    assert report == before


@pytest.mark.parametrize('reason', ['changed', 'review_links', 'reclassified'])
def test_stale_optional_text_is_withheld(reason):
    report = payload()
    output = export_markdown('Saved', report, ['paper'] if reason == 'changed' else [],
                             reason == 'review_links', reclassified=['paper'] if reason == 'reclassified' else [])
    assert TEXT not in output and 'Quotes withheld' in output


def test_unverified_reuse_keeps_locator_without_copying_quote():
    report = payload()
    report['citations'][0]['license_status'] = 'Reuse unknown'
    projection = optional_quote_projection(report)
    row = projection['groups'][0]['items'][0]
    assert 'quote' not in row and row['url'].startswith('https://')
    output = '\n'.join(optional_quote_lines(projection))
    assert TEXT not in output and 'Quote reuse is not verified' in output


@pytest.mark.parametrize('mutation', ['offset', 'text', 'source', 'duplicate', 'size', 'nonprimary', 'policy'])
def test_malformed_optional_quotes_fail_closed(mutation):
    report = payload()
    if mutation == 'offset':
        report['review_candidates'][0]['end_offset'] += 1
    elif mutation == 'text':
        report['review_candidates'][0]['statement'] = 'Invented text'
    elif mutation == 'source':
        report['review_candidates'][0]['source_id'] = 'different'
    elif mutation == 'duplicate':
        report['findings'] = copy.deepcopy(report['review_candidates'])
    elif mutation == 'size':
        report['review_candidates'] *= 3
    elif mutation == 'nonprimary':
        report['citations'][0]['source_trace']['status'] = 'original_unverified'
    else:
        report['execution']['finding_selection'] = 'scifact-study-v2'
    with pytest.raises(ValueError):
        optional_quote_projection(report)


def test_recovered_quote_requires_recovery_provenance():
    report = payload()
    report['supplemental_finding'] = report.pop('review_candidates')[0]
    report['execution']['finding_selection'] = protected_evidence.POLICY
    with pytest.raises(ValueError, match='recovered citation'):
        optional_quote_projection(report)
    report['citations'][0]['coverage_origin'] = protected_evidence.POLICY
    assert optional_quote_projection(report)['groups'][0]['heading'] == 'Recovered source quote'


def test_authenticated_report_exports_preserve_review_quotes(tmp_path, monkeypatch):
    from ares.retrieval import DENSE
    from ares.replay import replay_markdown
    from test_research import KEYS, client, project
    from test_source_artifacts import LICENSE, RAW, meta

    monkeypatch.setenv('ARES_FINDING_SELECTOR', evidence_review_reserve.POLICY)
    monkeypatch.setenv('ARES_LEXICAL_ONLY', '1')
    monkeypatch.setenv('ARES_CLAIM_REVIEW', 'off')
    monkeypatch.setattr(DENSE, 'rerank', lambda q, texts: [1.0] * len(texts))
    monkeypatch.setattr(DENSE, 'reranker_identity', lambda: 'a' * 64)
    api = client(tmp_path, auto=False)
    root = '/projects/' + project(api)
    text = '\n\n'.join(f'Software test fixture number {i} records a different measurement.' for i in range(6))
    with api.app.state.storage.connect() as db:
        source = api.app.state.storage.add_source(db, root.split('/')[-1], {
            'url': 'https://europepmc.org/articles/PMC99999999', 'text': text, 'title': 'Software export fixture',
            'license_status': LICENSE, 'origin': 'europepmc_fulltext', 'document': meta()}, 'alice')
    queued = api.post(root + '/runs', json={'question': 'What measurement does the software test fixture record?',
                      'mode': 'evidence_only', 'external': False}).raise_for_status().json()
    assert api.app.state.engine.run_once()
    run = root + '/runs/' + queued['id']
    report = api.get(run + '/report').raise_for_status().json()
    assert len(report['findings']) == 3 and len(report['review_candidates']) == 2
    selected = [x['statement'] for x in report['findings']]
    review = [x['statement'] for x in report['review_candidates']]
    assert report['assessment'] == 'inconclusive'
    markdown = api.get(run + '/report.md').raise_for_status().text
    assert markdown == replay_markdown(api.get(run + '/replay.json').raise_for_status().json())
    assert all(q in markdown.split('## Additional quotes for review')[1] for q in review)
    pdf = api.get(run + '/report.pdf').raise_for_status().content
    exported = ' '.join(subprocess.check_output(['pdftotext', '-', '-'], input=pdf).decode().split())
    assert 'Additional quotes for review' in exported and all(q in exported for q in review)
    for suffix in ('/report.md', '/report.pdf', '/replay.json'):
        assert api.get(run + suffix, headers={'Authorization': 'Bearer ' + KEYS['bob']}).status_code == 404
    assert api.get(run + '/sources/' + source['id'] + '/original').content == RAW
    with api.app.state.storage.connect() as db:
        saved = db.execute('SELECT payload,markdown FROM reports WHERE run_id=?', (queued['id'],)).fetchone()
        saved = tuple(saved)
    api.post(root + '/sources/' + source['id'] + '/review', json={
        'status': 'retracted', 'reason': 'Software-only retraction check'}).raise_for_status()
    stale = api.get(run + '/report').raise_for_status().json()
    assert 'Quotes withheld' in stale['markdown']
    assert [x['statement'] for x in stale['findings']] == selected
    with api.app.state.storage.connect() as db:
        assert tuple(db.execute('SELECT payload,markdown FROM reports WHERE run_id=?', (queued['id'],)).fetchone()) == saved
