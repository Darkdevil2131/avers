import io
import json
import urllib.error
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
import pytest
from ares.providers import EuropePMC, ProviderError
from ares.collection import evidence_signals, follow_up
from test_research import client, project, run, source, FixtureProvider
from fastapi.testclient import TestClient


def test_fulltext_failure_reports_provider_outcomes_without_raw_errors(monkeypatch):
    class FailingOpener:
        def open(self, request, timeout):
            if 'europepmc' in request.full_url:
                raise urllib.error.HTTPError(request.full_url, 404, 'private response', {}, None)
            raise urllib.error.URLError('secret transport details')

    provider = EuropePMC()
    provider.opener = FailingOpener()
    with pytest.raises(ProviderError) as exc:
        provider.fulltext('PMC123')
    assert exc.value.attempts == [
        {'provider': 'Europe PMC', 'reason': 'not_found'},
        {'provider': 'NCBI BioC', 'reason': 'network_error'},
    ]
    assert 'secret' not in str(exc.value)


def test_fulltext_fallback_records_license_failure_without_raw_payload(monkeypatch):
    import ares.providers as providers
    from ares.documents import UnsupportedLicense

    class Opener:
        def open(self, request, timeout):
            return io.BytesIO(b'private payload')

    provider = EuropePMC()
    provider.opener = Opener()
    monkeypatch.setattr(providers, 'parse_jats', lambda raw, pmcid: (
        _ for _ in ()).throw(UnsupportedLicense('private license text')))
    monkeypatch.setattr(providers, 'parse_bioc', lambda raw, pmcid: {'document': {}})
    document = provider.fulltext('PMC123')
    assert document['document']['fulltext_attempts'] == [
        {'provider': 'Europe PMC', 'reason': 'unsupported_license'},
        {'provider': 'NCBI BioC', 'reason': 'collected'},
    ]


@pytest.mark.parametrize('retry_after, pause, succeeds', [(None, 15, True), ('4', 4, True), ('4', 4, False)])
def test_fulltext_retries_bioc_once_within_existing_timeout(monkeypatch, retry_after, pause, succeeds):
    import ares.providers as providers

    clock = [100.0]
    calls = []
    def open_request(request, timeout):
        provider = 'Europe PMC' if 'europepmc' in request.full_url else 'NCBI BioC'
        calls.append((provider, clock[0], timeout))
        if provider == 'Europe PMC':
            raise TimeoutError()
        if len(calls) == 2 or not succeeds:
            headers = {'Retry-After': retry_after} if retry_after is not None else {}
            raise urllib.error.HTTPError(request.full_url, 429, 'private response', headers, None)
        return io.BytesIO(b'fixture')

    monkeypatch.setattr(providers.time, 'monotonic', lambda: clock[0])
    monkeypatch.setattr(providers.time, 'sleep', lambda duration: clock.__setitem__(0, clock[0] + duration))
    monkeypatch.setattr(providers, 'parse_bioc', lambda raw, pmcid: {'document': {}})
    provider = EuropePMC()
    monkeypatch.setattr(provider.opener, 'open', open_request)
    limited = {'provider': 'NCBI BioC', 'reason': 'rate_limited',
               **({'retry_after_seconds': pause} if retry_after is not None else {})}
    attempts = [
        {'provider': 'Europe PMC', 'reason': 'timeout'},
        limited,
    ]
    if succeeds:
        document = provider.fulltext('PMC123')
        assert document['document']['fulltext_attempts'] == attempts + [{'provider': 'NCBI BioC', 'reason': 'collected'}]
    else:
        with pytest.raises(ProviderError) as error:
            provider.fulltext('PMC123')
        assert error.value.attempts == attempts + [limited]
    assert calls == [('Europe PMC', 100, 15), ('NCBI BioC', 100, 20),
                     ('NCBI BioC', 100 + pause, 20 - pause)]


def test_long_ncbi_http_date_cooldown_skips_retry_and_other_ncbi_endpoints(monkeypatch):
    import ares.providers as providers

    now = datetime(2026, 12, 3, tzinfo=timezone.utc)
    class FixedDate(datetime):
        @classmethod
        def now(cls, tz=None):
            return now.astimezone(tz)

    clock = [100.0]
    calls = []
    def open_request(request, timeout):
        calls.append(request.full_url)
        if 'europepmc' in request.full_url:
            raise TimeoutError()
        headers = {'Retry-After': format_datetime(now + timedelta(seconds=90), usegmt=True)}
        raise urllib.error.HTTPError(request.full_url, 429, 'private response', headers, None)

    monkeypatch.setattr(providers, 'datetime', FixedDate)
    monkeypatch.setattr(providers.time, 'monotonic', lambda: clock[0])
    monkeypatch.setattr(providers.time, 'sleep', lambda duration: clock.__setitem__(0, clock[0] + duration))
    provider = EuropePMC()
    monkeypatch.setattr(provider.opener, 'open', open_request)
    for identifier in ('PMC123', 'PMC456'):
        with pytest.raises(ProviderError) as error:
            provider.fulltext(identifier)
        assert error.value.attempts[-1]['reason'] == 'rate_limited'
        assert error.value.attempts[-1]['retry_after_seconds'] >= 89
    with pytest.raises(ProviderError):
        provider.ncbi_search('fixture', 1)
    assert len(calls) == 3 and sum('BioC_json' in url for url in calls) == 1
    assert clock[0] == 101


def test_provider_failure_details_reach_report_and_export(tmp_path):
    class Metadata:
        def search(self, query):
            return [{'url': 'https://example.org/record', 'title': 'Fixture', 'text': 'Fixture',
                     'license_status': 'fixture', 'origin': 'fixture_metadata',
                     'is_open_access': True, 'pmcid': 'PMC12'}]

        def fulltext(self, pmcid):
            raise ProviderError('Full text unavailable.', attempts=[
                {'provider': 'Europe PMC', 'reason': 'timeout'},
                {'provider': 'NCBI BioC', 'reason': 'unsupported_license'},
            ])

    api = client(tmp_path, provider=Metadata())
    pid = project(api)
    rid = run(api, pid, external=True)
    report = api.get(f'/projects/{pid}/runs/{rid}/report').json()
    error, = report['collection']['errors']
    assert error['pmcid'] == 'PMC12' and error['attempts'][0]['reason'] == 'timeout'
    assert 'Europe PMC: timeout' in report['markdown']
    assert 'NCBI BioC: unsupported license' in report['markdown']


def test_unreported_identity_is_disclosed_in_report_and_export(tmp_path):
    class Provider:
        def search(self, query):
            return [{'url': 'https://example.org/meta', 'title': 'Fixture', 'text': 'Fixture',
                     'license_status': 'fixture', 'origin': 'fixture_metadata',
                     'is_open_access': True, 'pmcid': 'PMC12'}]

        def fulltext(self, pmcid):
            return {'url': 'https://example.org/full', 'title': 'Fixture',
                    'text': 'Humidity reduced coating stability during the synthetic test.',
                    'license_status': 'fixture', 'origin': 'europepmc_fulltext',
                    'document': {'references': [], 'identity_status': 'not_reported'}}

    api = client(tmp_path, provider=Provider())
    pid = project(api)
    rid = run(api, pid, external=True)
    report = api.get(f'/projects/{pid}/runs/{rid}/report').json()
    assert report['collection']['identity_unverified'][0]['pmcid'] == 'PMC12'
    assert 'article XML did not report a PMC identifier' in report['markdown']


def test_successful_fallback_is_recorded_in_report_and_export(tmp_path):
    class Metadata:
        def search(self, query):
            return [{'url': 'https://example.org/metadata', 'title': 'Fixture', 'text': 'Fixture',
                     'license_status': 'fixture', 'origin': 'fixture_metadata',
                     'is_open_access': True, 'pmcid': 'PMC42'}]

        def fulltext(self, pmcid):
            return {'url': 'https://example.org/fulltext', 'title': 'Fixture',
                    'text': 'Humidity reduced coating stability during the synthetic test.',
                    'license_status': 'fixture', 'origin': 'ncbi_bioc_fulltext',
                    'document': {'references': [], 'fulltext_attempts': [
                        {'provider': 'Europe PMC', 'reason': 'not_found'},
                        {'provider': 'NCBI BioC', 'reason': 'collected'},
                    ]}}

    api = client(tmp_path, provider=Metadata())
    pid = project(api)
    rid = run(api, pid, external=True)
    report = api.get(f'/projects/{pid}/runs/{rid}/report').json()
    fallback, = report['collection']['fallbacks']
    assert fallback['pmcid'] == 'PMC42' and fallback['attempts'][1]['reason'] == 'collected'
    assert 'Europe PMC: not found' in report['markdown']
    assert 'NCBI BioC: collected' in report['markdown']
    response = api.get(f"/projects/{pid}/sources/{fallback['source_id']}/document")
    assert response.status_code == 200 and response.json()['fulltext_attempts'] == fallback['attempts']


class Opener:
    def __init__(self, payload):
        self.payload = payload
        self.calls = 0
    def open(self, *args, **kwargs):
        self.calls += 1
        return io.BytesIO(json.dumps(self.payload).encode())


def test_adaptive_planner_counts_identifier_variants_once():
    findings = [{'citation': label} for label in ('S1', 'S2')]
    citations = [{'label': 'S1', 'study_id': 'doi:10.5555/Coatings'},
                 {'label': 'S2', 'study_id': 'https://doi.org/10.5555/coatings'}]
    signals = evidence_signals(findings, citations, {'potential_disagreements': []})
    assert signals['candidate_study_ids'] == 1
    assert follow_up('Does humidity affect coating adhesion?', signals)[0] == 'broaden_search'


@pytest.mark.parametrize('records', [None, {}, ['invalid'], 42])
def test_bad_search_schema_uses_approved_fallback(monkeypatch, records):
    provider = EuropePMC()
    provider.opener = Opener({'resultList': {'result': records}})
    calls = []
    monkeypatch.setattr(provider, 'ncbi_search', lambda q, n: calls.append((q,n)) or [])
    assert provider.search('coating') == []
    assert calls == [('coating',8)]
    with pytest.raises(ProviderError, match='title search is unavailable'):
        provider.search_titles('coating')
    assert calls == [('coating',8)]


def test_cached_results_are_not_mutated_by_broadened_search():
    provider = EuropePMC()
    provider.opener = Opener({'resultList': {'result': [
        {'id':'1','title':'Coating paper','pmcid': {'invalid':True},'doi':[]},
        {'id':'2','title':None}]}})
    first = provider.search('coating')
    assert len(first) == 1 and first[0]['pmcid'] is None
    assert first[0]['study_id'] == first[0]['url']
    first[0]['title'] = 'tampered'
    first.append({'title':'unrelated'})
    again = provider.search('coating')
    assert len(again) == 1 and again[0]['title'] == 'Coating paper'
    assert provider.opener.calls == 1


def test_search_provenance_distinguishes_empty_primary_and_fallback(monkeypatch):
    provider = EuropePMC()
    provider.opener = Opener({'resultList': {'result': []}})
    records, provenance = provider.search_with_provenance('coating')
    assert records == [] and provenance == {'provider': 'Europe PMC', 'fallback_used': False}
    cached, provenance = provider.search_with_provenance('coating')
    assert cached == [] and provenance['provider'] == 'Europe PMC'
    assert provider.opener.calls == 1

    provider = EuropePMC()
    provider.opener = Opener({'resultList': {'result': None}})
    monkeypatch.setattr(provider, 'ncbi_search', lambda query, limit: [])
    records, provenance = provider.search_with_provenance('coating')
    assert records == [] and provenance == {
        'provider': 'NCBI PMC', 'fallback_used': True,
        'primary_status': 'unavailable_or_invalid_response',
    }
    assert provider.search('coating') == []  # Existing callers still receive a list.
    with pytest.raises(ProviderError):
        provider.search_titles('coating')


def test_fallback_metadata_provider_is_recorded_in_report_and_events(tmp_path, monkeypatch):
    provider = EuropePMC()
    provider.opener = Opener({'resultList': {'result': None}})
    monkeypatch.setattr(provider, 'ncbi_search', lambda query, limit: [{
        'url': 'https://example.org/ncbi', 'title': 'Humidity coating metadata',
        'text': 'Humidity coating metadata', 'license_status': 'synthetic fixture',
        'origin': 'ncbi_metadata', 'is_open_access': False,
    }])
    api = client(tmp_path, provider=provider)
    pid = project(api)
    rid = run(api, pid, external=True)
    route = f'/projects/{pid}/runs/{rid}'
    report = api.get(route + '/report').json()
    query = report['collection']['queries'][0]
    assert query['provider'] == 'NCBI PMC' and query['fallback_used'] is True
    assert 'Metadata provider: NCBI PMC' in report['markdown']
    events = api.get(route + '/events').json()
    completed = next(event for event in events if event['stage'] == 'external_search_completed')
    assert completed['payload']['provider'] == 'NCBI PMC'


@pytest.mark.parametrize('query,limit', [('',8), ('x',0), ('x',11), ('x',True), (None,8)])
def test_invalid_search_input_does_not_make_requests(query, limit):
    provider = EuropePMC()
    provider.opener = Opener({})
    with pytest.raises(ProviderError):provider.search(query,limit)
    assert provider.opener.calls == 0


def test_collection_failure_is_saved_in_report_and_export(tmp_path):
    c = client(tmp_path,provider=FixtureProvider(fail=True))
    pid = project(c);source(c,pid)
    rid = run(c,pid,external=True)
    report = c.get(f'/projects/{pid}/runs/{rid}/report').json()
    assert report['collection']['status'] == 'unavailable'
    assert report['collection']['errors'][0]['stage'] == 'search'
    assert report['citations'] and report['assessment'] == 'inconclusive'
    assert 'Status: unavailable' in report['markdown']


def test_broader_failure_preserves_first_search_and_fulltext(tmp_path):
    class Partial:
        def __init__(self):self.calls=0
        def search(self,query):
            self.calls+=1
            if self.calls==2:raise ProviderError('Broader search unavailable')
            return [{'url':'https://example.org/metadata','title':'Humidity coating','text':'Humidity coating metadata',
                     'license_status':'fixture','origin':'fixture_metadata','is_open_access':True,'pmcid':'PMC1'}]
        def fulltext(self,pmcid):
            return {'url':'https://example.org/fulltext','title':'Humidity coating','text':'Humidity reduced coating stability in this synthetic fixture.',
                    'license_status':'fixture','origin':'fixture_fulltext','document':{'references':[]}}
    c=client(tmp_path,provider=Partial());pid=project(c);rid=run(c,pid,external=True)
    report=c.get(f'/projects/{pid}/runs/{rid}/report').json()
    audit=report['collection']
    assert audit['status']=='partial'
    assert audit['metadata_records']==audit['fulltext_attempted']==audit['fulltext_stored']==1
    assert len(audit['queries'])==2 and report['citations']


def test_no_results_is_distinct_from_not_requested(tmp_path):
    class Empty:
        def search(self,query):return []
    c=client(tmp_path,provider=Empty());pid=project(c)
    for external,expected in [(True,'no_results'),(False,'not_requested')]:
        rid=run(c,pid,external=external)
        report=c.get(f'/projects/{pid}/runs/{rid}/report').json()
        assert report['collection']['status']==expected
        assert report['assessment']=='inconclusive'


@pytest.mark.parametrize('fulltext_allowed', [False, True])
def test_metadata_deduplication_and_rejected_fulltext_are_disclosed(tmp_path, fulltext_allowed):
    class Metadata:
        def search(self,query):
            return [{'url':'https://example.org/metadata','title':'Humidity metadata','text':'Humidity metadata',
                     'license_status':'fixture','origin':'fixture_metadata','is_open_access':fulltext_allowed,'pmcid':'PMC2'}]
        def fulltext(self,pmcid):raise ProviderError('Unsupported full-text license')
    c=client(tmp_path,provider=Metadata());pid=project(c);rid=run(c,pid,external=True)
    report=c.get(f'/projects/{pid}/runs/{rid}/report').json()
    audit=report['collection']
    assert audit['metadata_records']==1  # Same record from both queries is counted once.
    assert audit['fulltext_stored']==0
    assert audit['status']==('partial' if fulltext_allowed else 'metadata_only')
    assert report['findings']==[]  # Bibliographic titles are not scientific findings.
    if fulltext_allowed:
        assert audit['errors'][0]['message']=='Unsupported full-text license'
        assert 'Unsupported full-text license' in report['markdown']


@pytest.mark.parametrize('opposing,expected_strategy', [(False, 'broaden_search'), (True, 'counterevidence')])
def test_follow_up_uses_retrieved_evidence_and_keeps_request_budget(
    tmp_path, monkeypatch, opposing, expected_strategy,
):
    class Provider:
        def __init__(self):
            self.queries = []
            self.fetches = []

        def search(self, query):
            self.queries.append(query)
            # Two hits in round one even when only one study has usable full text.
            ids = ['PMC1', 'PMC2'] if len(self.queries) == 1 else ['PMC3', 'PMC4', 'PMC5']
            return [{'url': f'https://example.org/metadata/{pmcid}', 'title': f'Record {pmcid}',
                     'text': 'Humidity coating stability metadata', 'license_status': 'fixture',
                     'origin': 'fixture_metadata', 'is_open_access': True, 'pmcid': pmcid}
                    for pmcid in ids]

        def fulltext(self, pmcid):
            self.fetches.append(pmcid)
            if pmcid == 'PMC99' or (pmcid == 'PMC2' and not opposing):
                raise ProviderError('No permitted full text')
            direction = {'PMC1': 'increased', 'PMC2': 'decreased', 'PMC3': 'decreased', 'PMC4': 'increased'}[pmcid]
            return {'url': f'https://example.org/fulltext/{pmcid}', 'title': f'Study {pmcid}',
                    'text': f'Humidity {direction} coating stability during the controlled test.',
                    'license_status': 'Synthetic fixture', 'study_id': pmcid,
                    'origin': 'fixture_fulltext', 'document': {'references': ['PMC99']}}

    provider = Provider()
    api = client(tmp_path, provider=provider)
    pid = project(api)
    rid = run(api, pid, external=True)
    route = f'/projects/{pid}/runs/{rid}/report'
    report = api.get(route).json()
    audit = report['collection']
    assert len(provider.queries) == 2
    assert provider.fetches == ['PMC1', 'PMC2', 'PMC3', 'PMC4']
    assert audit['fulltext_attempted'] == 4 and audit['bounded']
    assert audit['queries'][1]['strategy'] == expected_strategy
    assert audit['prior_art_search']['status'] == 'budget_exhausted'
    assert audit['adaptation']['decision'] == expected_strategy
    assert audit['adaptation']['before']['candidate_study_ids'] == (2 if opposing else 1)
    if opposing:
        assert 'replication' in provider.queries[1]
        assert audit['adaptation']['before']['potential_disagreements'] == 1
    else:
        assert audit['adaptation']['after']['candidate_study_ids'] > audit['adaptation']['before']['candidate_study_ids']
    assert report['assessment'] == 'inconclusive'
    assert f'Follow-up decision: {expected_strategy}' in report['markdown']
    exported = api.get(route + '.json')
    assert exported.json() == report
    assert exported.headers['content-disposition'] == 'attachment; filename="ares-report.json"'
    outsider = TestClient(api.app, headers={'Authorization': 'Bearer ' + 'b' * 40})
    assert outsider.get(route + '.json').status_code == 404
    if not opposing:
        import ares.research as research
        monkeypatch.setattr(research, 'follow_up', lambda question, signals: None)
        baseline_dir = tmp_path / 'static'
        baseline_dir.mkdir()
        baseline_provider = Provider()
        baseline = client(baseline_dir, provider=baseline_provider)
        baseline_pid = project(baseline)
        baseline_rid = run(baseline, baseline_pid, external=True)
        baseline_report = baseline.get(f'/projects/{baseline_pid}/runs/{baseline_rid}/report').json()
        assert [entry['strategy'] for entry in baseline_report['collection']['queries']] == ['primary_evidence', 'prior_art']
        assert baseline_report['collection']['adaptation']['after']['candidate_study_ids'] < (
            audit['adaptation']['after']['candidate_study_ids']
        )


def test_archive_response_keeps_original_bytes_and_checks_identity():
    import hashlib
    from ares.documents import DocumentIdentityError, UnsupportedLicense, parse_pmc_record
    article = b'''<article xmlns="https://jats.nlm.nih.gov/ns/archiving/1.4/">
    <front><article-meta><article-id pub-id-type="pmc">12</article-id>
    <permissions><license href="https://creativecommons.org/licenses/by/4.0/"/></permissions>
    </article-meta></front><body><p>Coating thickness was measured under controlled conditions.</p></body></article>'''
    envelope = (b'<OAI-PMH xmlns="http://www.openarchives.org/OAI/2.0/"><GetRecord><record><header>'
                b'<identifier>oai:pubmedcentral.nih.gov:12</identifier></header><metadata>' + article
                + b'</metadata></record></GetRecord></OAI-PMH>')
    doc = parse_pmc_record(envelope, 'PMC12')
    assert doc['document']['original_sha256'] == hashlib.sha256(envelope).hexdigest()
    assert doc['document']['identity_status'] == 'matched'
    assert doc['origin'] == 'ncbi_oai_fulltext'
    with pytest.raises(DocumentIdentityError):
        parse_pmc_record(envelope.replace(b'.gov:12', b'.gov:99'), 'PMC12')
    with pytest.raises(DocumentIdentityError):
        parse_pmc_record(envelope.replace(b'>12<', b'>99<'), 'PMC12')
    with pytest.raises(UnsupportedLicense):
        parse_pmc_record(envelope.replace(b'/by/', b'/by-nc/'), 'PMC12')


def test_title_search_recovers_actual_titles_after_timeout(monkeypatch):
    provider = EuropePMC()
    monkeypatch.setattr(provider, 'pace_request', lambda _: None)
    class Responses:
        def open(self, req, timeout):
            if 'europepmc' in req.full_url:
                raise TimeoutError
            if 'esearch.fcgi' in req.full_url:
                return io.BytesIO(b'{"esearchresult":{"idlist":["12"]}}')
            assert 'esummary.fcgi' in req.full_url
            return io.BytesIO(b'{"result":{"12":{"uid":"12","title":"Measured coating stability"}}}')
    provider.opener = Responses()
    results = provider.search_titles('coating stability')
    assert [(r['pmcid'], r['title'], r['origin']) for r in results] == [
        ('PMC12', 'Measured coating stability', 'ncbi_summary_metadata')]


def test_planner_seeks_missing_measurements_despite_multiple_topical_sources():
    signals = {'disagreement_routes': {'unresolved': 0, 'context_mismatch': 0},
               'candidate_study_ids': 3, 'answerable_source_groups': 0,
               'required_conditions': ['temperature', 'relative_humidity']}
    choice = follow_up('Which temperature and relative humidity were used for coating testing?', signals)
    assert choice[0] == 'find_reported_conditions'


def test_draft_follow_up_uses_deferred_root_and_preserves_four_document_budget():
    from ares.collection import EvidenceCollector

    class Provider:
        def search(self, query):
            ids = range(1, 4) if query == 'primary' else range(4, 7)
            return [{'url': f'https://example.org/{n}', 'pmcid': f'PMC{n}', 'is_open_access': True}
                    for n in ids]

        def fulltext(self, pmcid):
            attempted.append(pmcid)
            raise ProviderError('Synthetic unavailable document')

    attempted = []
    collector = EvidenceCollector(Provider(), lambda sources: ['stored'] * len(sources),
                                  lambda stage, payload: None, lambda: False, True)
    collector.collect('primary_evidence', 'primary', 'software test', 2, retain_next_root=True)
    assert attempted == ['PMC1', 'PMC2']
    collector.collect('counterevidence', 'opposition', 'software test', 4)
    assert attempted == ['PMC1', 'PMC2', 'PMC3', 'PMC4']


def test_wasp_follow_up_anchors_exact_target_and_measurement_in_question_only():
    from ares.collection import draft_counterevidence

    strategy, query, _ = draft_counterevidence("Did JWST detect CO₂, carbon dioxide, on WASP–39 b?")
    assert strategy == "counterevidence"
    assert query.startswith('("WASP-39b" OR "WASP-39 b") AND ("CO2" OR "carbon dioxide")')
    assert '"did"' not in query and '"detect"' not in query
    assert '"non-detection"' in query
    for ambiguous in ("Did WASP-39b and WASP-107b both have CO2?",
                      "Did JWST detect sulphur dioxide on WASP-39b?",
                      "Did JWST detect methane on WASP-39b?",
                      "What do we know about CO2 and SO2 on WASP-39b?",
                      "Did JWST detect CO2 around the host star WASP-39?",
                      "Does humidity affect coating stability?"):
        assert draft_counterevidence(ambiguous)[1].endswith(
            'AND (replication OR disagreement OR "non-detection" OR comparison)')
