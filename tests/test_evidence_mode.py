import json
from threading import Event, Thread

from test_research import client, project, source


QUESTION = 'How does humidity affect coating stability?'


def test_evidence_mode_skips_proposals_and_preserves_request_identity(tmp_path, monkeypatch):
    from ares import research
    def unexpected(*args, **kwargs):
        raise AssertionError('Evidence-only research requested a proposal tool')
    for tool in ('suggest', 'propose', 'propose_exposure_test', 'search_prior_art'):
        monkeypatch.setattr(research, tool, unexpected)
    monkeypatch.setenv('ARES_LEXICAL_ONLY', '1')
    c = client(tmp_path)
    pid = project(c)
    src = source(c, pid)
    route = f'/projects/{pid}/runs'
    key = {'Idempotency-Key': 'one-evidence-run'}
    body = {'question': QUESTION, 'mode': 'evidence_only'}
    created = c.post(route, json=body, headers=key)
    assert created.status_code == 201
    rid = created.json()['id']
    assert c.post(route, json=body, headers=key).json()['id'] == rid
    assert c.post(route, json={'question': QUESTION}, headers=key).status_code == 409
    assert c.post(route, json=dict(body, mode='typo')).status_code == 422
    data = c.get(f'{route}/{rid}/report').json()
    assert data['plan']['mode'] == 'evidence_only'
    assert data['hypotheses'] == [] and data['reasoner']['status'] == 'not_requested'
    assert data['findings'][0]['source_id'] == src['id']
    stages = [e['stage'] for e in c.get(f'{route}/{rid}/events').json()]
    assert 'hypotheses_skipped' in stages
    assert not {'reasoner_started', 'reasoner_completed', 'hypothesize'} & set(stages)
    assert c.get(f'{route}/{rid}/report.pdf').content.startswith(b'%PDF-')


def test_checked_quotes_available_during_real_worker_execution(tmp_path, monkeypatch):
    c = client(tmp_path, auto=False)
    pid = project(c)
    original = 'Humidity reduced coating adhesion after exposure to damp air.'
    source(c, pid, original)
    route = f'/projects/{pid}/runs'
    rid = c.post(route, json={'question': QUESTION}).json()['id']
    begun, release = Event(), Event()
    def delayed(*args, **kwargs):
        begun.set()
        assert release.wait(8)
        return {'status': 'unavailable', 'proposals': []}
    monkeypatch.setattr('ares.research.suggest', delayed)
    worker = Thread(target=c.app.state.engine.run_once)
    worker.start()
    try:
        assert begun.wait(8)
        assert c.get(f'{route}/{rid}/report').status_code == 409
        events = c.get(f'{route}/{rid}/events').json()
        preview = next(e['payload'] for e in events if e['stage'] == 'evidence_ready')
        finding = preview['findings'][0]
        assert original[finding['start_offset']:finding['end_offset']] == finding['quote']
        assert preview['sources'] == 1
        assert c.get(f'{route}/{rid}/events', headers={'Authorization': 'Bearer ' + 'b'*40}).status_code == 404
    finally:
        release.set()
        worker.join(10)
    assert c.get(f'{route}/{rid}/report').json()['plan']['mode'] == 'investigate'


def test_terminal_stream_drains_more_than_one_page(tmp_path):
    c = client(tmp_path, auto=False)
    pid = project(c)
    route = f'/projects/{pid}/runs'
    rid = c.post(route, json={'question': QUESTION}).json()['id']
    with c.app.state.storage.connect() as db:
        for index in range(205):
            c.app.state.storage.event(db, rid, 'progress', {'index': index})
    c.post(f'{route}/{rid}/cancel')
    stream = c.get(f'{route}/{rid}/stream').text
    events = [json.loads(line[6:]) for line in stream.splitlines() if line.startswith('data: ')]
    assert [e['payload']['index'] for e in events if e.get('stage') == 'progress'] == list(range(205))
    assert events[-2]['stage'] == events[-1]['status'] == 'cancelled'


def test_lexical_feedback_is_bounded_to_returned_sources_and_similar_questions(tmp_path, monkeypatch):
    monkeypatch.setenv('ARES_LEXICAL_ONLY', '1')
    c = client(tmp_path)
    pid = project(c)
    for label in ['one', 'two', 'three']:
        source(c, pid, f'Humidity reduced coating stability in the measured specimen {label}.')
    route = f'/projects/{pid}'
    rid = c.post(route + '/runs', json={'question': QUESTION, 'mode':'evidence_only'}).json()['id']
    def retrieve(q):
        return c.get(route + '/retrieve', params={'q': q}).json()
    before = retrieve(QUESTION)
    last = before['passages'][-1]['source_id']
    assert c.post(f'{route}/runs/{rid}/feedback', json={'source_id': last, 'relevant': True}).status_code in (200, 201)
    after = retrieve(QUESTION)
    assert after['retrieval']['reviewed_feedback_used'] == 1
    assert after['passages'][-1]['source_id'] != last
    assert {p['source_id'] for p in before['passages']} == {p['source_id'] for p in after['passages']}
    assert retrieve('specimen measured')['retrieval']['reviewed_feedback_used'] == 0
