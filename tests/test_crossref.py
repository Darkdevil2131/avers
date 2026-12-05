import pytest

from ares.crossref import LICENSE, licensed_abstract
from ares.providers import ProviderError
from ares.replay import replay_markdown, verify_findings
from test_research import FixtureProvider, client, project, source


def deposit():
    return {
        'DOI': '10.5555/EXAMPLE', 'type': 'journal-article', 'title': ['Coating study'],
        'abstract': '<jats:p>Humidity decreased coating stability in the reported laboratory test.</jats:p>',
        'author': [{'given': 'Example', 'family': 'Author'}],
        'license': [{'URL': LICENSE, 'start': {'timestamp': 10}, 'content-version': 'vor'}],
    }


@pytest.mark.parametrize('change', [
    {'URL': LICENSE.replace('/by/', '/by-nc/')}, {'content-version': 'tdm'},
    {'start': {'timestamp': 21}}, {'start': None}, {'URL': LICENSE + '?other'},
])
def test_rights_gate(change):
    item = deposit()
    item['license'][0].update(change)
    assert licensed_abstract(item, 20) is None


def test_crossref_survives_primary_outage_and_reaches_download(tmp_path, monkeypatch):
    submitted = []
    def secondary(question):
        submitted.append(question)
        return [licensed_abstract(deposit(), 20)]
    monkeypatch.setattr('ares.research.search_abstracts', secondary)
    api = client(tmp_path, provider=FixtureProvider(fail=True))
    pid = project(api)
    source(api, pid, 'Private observation: humidity improved the stability of coating samples.')
    route = f'/projects/{pid}/runs'
    question = 'How does humidity affect coating stability?'
    body = {'question': question, 'external': True, 'crossref': True}
    headers = {'Idempotency-Key': 'catalogues'}
    rid = api.post(route, json=body, headers=headers).raise_for_status().json()['id']
    assert api.post(route, json=body, headers=headers).raise_for_status().json()['id'] == rid
    assert api.post(route, json={**body, 'crossref': False}, headers=headers).status_code == 409
    report = api.get(f'{route}/{rid}/report').raise_for_status().json()
    assert submitted == [question]
    assert report['collection']['status'] == 'partial'
    assert report['collection']['abstracts_stored'] == 1
    assert report['collection']['fulltext_stored'] == 0
    assert report['evidence_comparison']['study_identifiers'] == 1
    abstract = next(c for c in report['citations'] if c['origin'] == 'crossref_abstract')
    assert abstract['source_trace']['status'] == 'abstract_only'
    assert any(step['code'] == 'original_results_needed' for step in report['evidence_next_steps'])
    citation, = [c for c in report['citations'] if c['origin'] == 'crossref_abstract']
    assert citation['study_id'] == '10.5555/example'
    assert citation['attribution'] == ['Example Author']
    assert citation['quote'] == licensed_abstract(deposit(), 20)['text']
    exported = api.get(f'{route}/{rid}/report.md').text
    assert 'Example Author' in exported and LICENSE in exported
    bundle = api.get(f'{route}/{rid}/replay.json').json()
    assert replay_markdown(bundle) == exported
    assert verify_findings(bundle)['match']


def test_legacy_and_private_runs_do_not_send_to_crossref(tmp_path, monkeypatch):
    def unexpected(question):
        pytest.fail('Run did not authorize a Crossref search')
    monkeypatch.setattr('ares.research.search_abstracts', unexpected)
    api = client(tmp_path)
    route = '/projects/' + project(api) + '/runs'
    question = {'question': 'How does humidity affect coating stability?'}
    assert api.post(route, json={**question, 'crossref': True}).status_code == 422
    for options in ({}, {'external': True}):
        api.post(route, json={**question, **options}).raise_for_status()


def test_secondary_outage_is_visible_and_keeps_local_findings(tmp_path, monkeypatch):
    def outage(question):
        raise ProviderError('Crossref abstract search was unavailable.')
    monkeypatch.setattr('ares.research.search_abstracts', outage)
    api = client(tmp_path)
    pid = project(api)
    source(api, pid)
    route = f'/projects/{pid}/runs'
    rid = api.post(route, json={'question': 'How does humidity affect coating stability?',
                               'external': True, 'crossref': True}).raise_for_status().json()['id']
    report = api.get(f'{route}/{rid}/report').json()
    assert report['collection']['crossref']['status'] == 'unavailable'
    assert report['collection']['abstracts_stored'] == 0
    assert report['findings']
