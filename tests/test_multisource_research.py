import threading
import time

import pytest

from ares.providers import ProviderError
from ares.replay import replay_markdown, verify_findings
from ares.retrieval import DENSE
from test_research import client, project, run


@pytest.fixture(autouse=True)
def use_lexical_fallback(monkeypatch):
    def unavailable(*args):
        raise OSError('Synthetic corpus test uses the lexical fallback')
    monkeypatch.setattr(DENSE, 'load', unavailable)
    monkeypatch.setattr(DENSE, 'rerank', unavailable)


def add(api, pid, label, text, study_id=None):
    return api.post(f'/projects/{pid}/sources', json={
        'title': label, 'url': f'https://example.org/{label}', 'study_id': study_id or label,
        'text': text, 'license_status': 'synthetic fixture',
    }).raise_for_status().json()


def test_report_preserves_opposing_observations_from_different_studies(tmp_path, monkeypatch):
    from ares import research

    def one_quote(question, citations, **options):
        return {'status': 'completed', 'answer': 'Single model-selected extract.', 'proposals': []}
    monkeypatch.setattr(research, 'suggest', one_quote)

    api = client(tmp_path)
    pid = project(api)
    dense_source = ' '.join(
        f'Humidity increased coating stability by {index}% in the coating stability trial.'
        for index in range(140)
    )
    first = add(api, pid, 'large-paper', dense_source, '10.5555/example')
    add(api, pid, 'duplicate-report', dense_source, 'https://doi.org/10.5555/Example')
    other = add(api, pid, 'opposing-paper', 'Humidity decreased coating stability by 12% in the coating stability trial.')
    rid = run(api, pid)
    route = f'/projects/{pid}/runs/{rid}'
    report = api.get(route + '/report').raise_for_status().json()
    comparison = report['evidence_comparison']
    assert comparison['status'] == 'multiple_source_candidates'
    assert len(comparison['observations']) == 2
    assert {item['study_identifier'] for item in comparison['observations']} == {'10.5555/example', 'opposing-paper'}
    assert len(report['citations']) <= 8
    by_id = {item['id']: item['text'] for item in api.get(f'/projects/{pid}/sources').json()}
    for item in comparison['observations']:
        assert by_id[item['source_id']][item['start_offset']:item['end_offset']] == item['quote']
    assert other['id'] in {item['source_id'] for item in comparison['observations']}
    assert first['id'] != other['id']
    assert 'Single model-selected extract.' not in report['summary']
    for item in comparison['observations']:
        assert f"[{item['citation']}] “{item['quote']}”" in report['summary']
    assert report['summary_status'] == 'quoted candidate observations'
    assert report['assessment'] == 'inconclusive'
    assert report['critique']['potential_disagreements']
    assert '## Evidence across sources' in report['markdown']
    bundle = api.get(route + '/replay.json').raise_for_status().json()
    assert replay_markdown(bundle) == report['markdown']
    assert verify_findings(bundle)['match']
    bundle['report']['evidence_comparison']['observations'][0]['quote'] = 'Changed quote.'
    with pytest.raises(ValueError, match='comparison'):
        replay_markdown(bundle)


def test_exact_copies_do_not_turn_one_observation_into_corroboration(tmp_path):
    api = client(tmp_path)
    pid = project(api)
    text = 'Humidity reduced coating stability during the synthetic experiment.'
    add(api, pid, 'original', text)
    add(api, pid, 'different-url-and-id', text)
    rid = run(api, pid)
    report = api.get(f'/projects/{pid}/runs/{rid}/report').raise_for_status().json()
    assert report['evidence_comparison']['status'] == 'single_source_candidate'
    assert report['evidence_comparison']['study_identifiers'] == 1
    assert 'Corroborating evidence is still needed' in report['summary']


def test_remote_discovery_overlaps_database_retrieval_and_failure_preserves_local_evidence(tmp_path, monkeypatch):
    from ares import research
    original = research.hybrid_search
    local_started = threading.Event()
    remote_started = threading.Event()

    class Provider:
        def search(self, query):
            remote_started.set()
            assert local_started.wait(3), 'Project search did not start while remote request was active'
            time.sleep(.04)
            raise ProviderError('Synthetic provider outage')

    def search(*args, **kwargs):
        local_started.set()
        assert remote_started.wait(3), 'Remote lookup did not start while project search was active'
        time.sleep(.04)
        return original(*args, **kwargs)

    monkeypatch.setattr(research, 'hybrid_search', search)
    api = client(tmp_path, provider=Provider())
    pid = project(api)
    add(api, pid, 'local', 'Humidity reduced coating stability during the synthetic experiment.')
    rid = run(api, pid, external=True)
    route = f'/projects/{pid}/runs/{rid}'
    report = api.get(route + '/report').raise_for_status().json()
    assert report['collection']['status'] == 'unavailable'
    assert report['evidence_comparison']['status'] == 'single_source_candidate'
    timing = report['execution']['parallel_work']
    assert 0 < timing['overlap_ms'] <= min(timing['project_evidence_ms'], timing['literature_discovery_ms'])
    events = api.get(route + '/events').json()
    assert next(item['payload'] for item in events if item['stage'] == 'research_branches_joined') == timing


def test_document_tasks_overlap_and_store_success_when_sibling_fails():
    from ares.collection import EvidenceCollector

    barrier = threading.Barrier(2)
    coordinator = threading.get_ident()
    recorded, stored = [], []

    class Provider:
        concurrent_fulltext = True

        def fulltext(self, identifier):
            assert threading.get_ident() != coordinator
            barrier.wait(timeout=3)
            if identifier == 'PMC2':
                raise ProviderError('Synthetic fetch failure')
            return {'text': 'First document', 'license_status': 'fixture',
                    'document': {'references': ['PMC3']}}

    def store(records):
        assert threading.get_ident() == coordinator
        stored.extend(records)
        return ['source1']

    collector = EvidenceCollector(Provider(), store, lambda stage, payload: recorded.append((stage, payload)),
                                  lambda: False, True)
    collector.fetch([('PMC1', 0), ('PMC2', 0), ('PMC1', 0)], 2)
    assert collector.audit['fulltext_attempted'] == 2
    assert collector.audit['fulltext_stored'] == 1
    assert collector.audit['errors'][0]['pmcid'] == 'PMC2'
    assert len(stored) == 1
    assert collector.references == [('PMC3', 1)]
    assert ('parallel_document_fetch', {'documents': ['PMC1', 'PMC2']}) in recorded


def test_explicit_condition_question_excludes_topical_excerpt_without_values(tmp_path):
    api = client(tmp_path)
    pid = project(api)
    matched = add(api, pid, 'methods',
                  'Coating stability increased after the samples were conditioned at 25 °C and 60% RH.')
    add(api, pid, 'topical', 'The coating stability decreased when the conditioning temperature and relative humidity changed.')
    add(api, pid, 'wrong-stage', 'Coating stability increased when samples were tested at 25 °C and 60% RH.')
    question = 'What conditioning temperature and relative humidity were used for coating stability testing?'
    rid = api.post(f'/projects/{pid}/runs', json={'question': question}).raise_for_status().json()['id']
    report = api.get(f'/projects/{pid}/runs/{rid}/report').raise_for_status().json()
    assert len(report['findings']) == 3
    comparison = report['evidence_comparison']
    assert comparison['required_conditions'] == ['temperature', 'relative_humidity']
    assert comparison['required_stage'] == 'conditioning'
    assert comparison['status'] == 'single_source_candidate'
    assert comparison['observations'][0]['source_id'] == matched['id']
    assert '25 °C and 60% RH' in report['summary']
    assert 'conditioning' in report['summary']
    assert report['summary'] in report['markdown']


def test_collector_does_not_count_or_publish_evidence_when_storage_fence_refuses():
    from ares.collection import EvidenceCollector

    events = []
    collector = EvidenceCollector(None, lambda _: [], lambda stage, _: events.append(stage),
                                  lambda: False, True)
    record = {"url": "https://example.org/fixture", "text": "Software fixture", "license_status": "fixture"}
    collector.collect("primary_evidence", "fixture", "Software test", 2,
                      discovery=lambda: ([record], {}))
    assert collector.audit["metadata_records"] == 0 and not collector.records
    collector.collect_abstracts(lambda: [record])
    assert collector.audit["crossref"]["status"] == "budget_exhausted"
    collector.accept_document([], "PMC1", 0, record)
    assert collector.audit["bounded"] and collector.audit["fulltext_stored"] == 0
    assert not {"external_search_completed", "document_ingested"}.intersection(events)
