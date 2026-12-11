"""Requires a disposable PostgreSQL service; never points to production data."""
import os
import pytest
from fastapi.testclient import TestClient

pytestmark=pytest.mark.skipif(not os.environ.get('ARES_TEST_POSTGRES'),reason='Disposable PostgreSQL service not configured')

def test_database_rls_and_research_end_to_end():
    from ares.api import create_app
    from ares.postgres import PRINCIPAL
    app=create_app(os.environ['ARES_TEST_POSTGRES'],{'alice':'a'*40,'bob':'b'*40,'charlie':'c'*40})
    alice=TestClient(app,headers={'Authorization':'Bearer '+'a'*40})
    bob=TestClient(app,headers={'Authorization':'Bearer '+'b'*40})
    p=alice.post('/projects',json={'name':'Alice isolated research'}).json()['id']
    s=alice.post(f'/projects/{p}/sources',json={'url':'https://example.org/rls','text':'Humidity reduced coating stability in the synthetic database isolation test.','license_status':'synthetic fixture'}).json()
    assert s.get('id'),s
    assert bob.get(f'/projects/{p}/sources').status_code==404
    token=PRINCIPAL.set('bob')
    try:
        with app.state.storage.connect() as db:
            # Deliberately omit project scope: RLS must still protect Alice's source.
            assert not db.execute('SELECT * FROM sources WHERE id=?',(s['id'],)).fetchall()
            assert not db.execute('SELECT * FROM projects WHERE id=?',(p,)).fetchall()
        with pytest.raises(Exception):
            with app.state.storage.connect() as db:
                db.execute('INSERT INTO sources VALUES(?,?,?,?,?,?,?)',('forbidden',p,'x','x','x','x','x'))
    finally:PRINCIPAL.reset(token)
    r=alice.post(f'/projects/{p}/runs',json={'question':'How does humidity affect coating stability?'}).json()
    assert r.get('id'),r
    report=alice.get(f"/projects/{p}/runs/{r['id']}/report")
    assert report.status_code==200,report.text
    assert report.json()['citations']
    assert alice.put(f'/projects/{p}/members',json={'username':'bob','role':'viewer'}).status_code==200
    token=PRINCIPAL.set('bob')
    try:
        with app.state.storage.connect() as db:assert db.execute('SELECT id FROM sources WHERE id=?',(s['id'],)).fetchone()
        with pytest.raises(Exception):
            with app.state.storage.connect() as db:
                db.execute('INSERT INTO source_reviews(source_id,status,reason,actor,created_at) VALUES(?,?,?,?,?)',(s['id'],'active','unauthorized viewer write','bob','now'))
    finally:PRINCIPAL.reset(token)
    assert bob.post(f'/projects/{p}/runs',json={'question':'Can a viewer write a run?'}).status_code==404
    assert bob.get(f"/projects/{p}/runs/{r['id']}/report").status_code==200
    assert bob.get(f'/projects/{p}/audit').status_code==404

    charlie=TestClient(app,headers={'Authorization':'Bearer '+'c'*40})
    other=charlie.post('/projects',json={'name':'Charlie isolated research'}).json()['id']
    secret=charlie.post(f'/projects/{other}/sources',json={'url':'https://example.org/other','text':'Separate tenant source.','license_status':'synthetic fixture'}).json()['id']
    from concurrent.futures import ThreadPoolExecutor
    def unscoped_read(user):
        token=PRINCIPAL.set(user)
        try:
            with app.state.storage.connect() as db:return {r['id'] for r in db.execute('SELECT id FROM sources')}
        finally:PRINCIPAL.reset(token)
    users=['alice','charlie']*16
    with ThreadPoolExecutor(max_workers=8) as pool:
        rows=list(pool.map(unscoped_read,users))
    for user,ids in zip(users,rows):assert ids==({s['id']} if user=='alice' else {secret})

def test_postgres_concurrent_queue_admission():
    from test_worker_resilience import check_queue_admission
    from ares.api import create_app
    check_queue_admission(create_app(os.environ['ARES_TEST_POSTGRES'],{'queue':'q'*40},auto_process=False))

def test_postgres_worker_lease_fencing(monkeypatch):
    from test_worker_resilience import check_lease_fencing
    from ares.api import create_app
    app = create_app(os.environ['ARES_TEST_POSTGRES'], {'fence': 'f'*40}, auto_process=False)
    for outcome in ['replacement', 'replacement_then_error', 'cancel_then_error', 'expire_only']:
        check_lease_fencing(app, monkeypatch, outcome)


def test_postgres_report_uses_reviewed_context():
    from ares.api import create_app
    from test_critic_disagreements import check_report_context

    credentials = {'context-review': 'r' * 40}
    app = create_app(os.environ['ARES_TEST_POSTGRES'], credentials)
    with TestClient(app, headers={'Authorization': 'Bearer ' + credentials['context-review']}) as api:
        check_report_context(api)


def test_postgres_reviewed_claim_report_lifecycle():
    from ares.api import create_app
    from test_claim_runs import exercise_claim_run
    from test_research import KEYS

    credentials = {'claim-review': 'v' * 40, 'bob': KEYS['bob']}
    app = create_app(os.environ['ARES_TEST_POSTGRES'], credentials)
    with TestClient(app, headers={'Authorization': 'Bearer ' + credentials['claim-review']}) as api:
        exercise_claim_run(api)


def test_postgres_worker_heartbeat_cannot_be_forged_by_api():
    from ares.database import Database
    from ares.runtime import WorkerHeartbeat, record_heartbeat, runtime_status
    from uuid import uuid4
    from psycopg.errors import InsufficientPrivilege

    worker_dsn = os.environ.get('ARES_TEST_POSTGRES_WORKER')
    if not worker_dsn:
        pytest.skip('Disposable worker role not configured')
    app_db = Database(os.environ['ARES_TEST_POSTGRES'])
    worker_db = Database(worker_dsn)
    with pytest.raises(InsufficientPrivilege):
        record_heartbeat(app_db, str(uuid4()))
    with WorkerHeartbeat(worker_db):
        assert runtime_status(app_db, False)['worker'] == 'connected'
        for statement in ('UPDATE worker_status SET last_seen=0', 'DELETE FROM worker_status'):
            with pytest.raises(InsufficientPrivilege):
                with app_db.connect() as db:
                    db.execute(statement)
    assert runtime_status(app_db, False)['ready'] is False


def test_postgres_evidence_mode_and_isolated_progress(monkeypatch):
    from ares.api import create_app
    from ares.postgres import PRINCIPAL
    from test_evidence_mode import QUESTION
    from test_research import source

    monkeypatch.setenv('ARES_LEXICAL_ONLY', '1')
    app = create_app(os.environ['ARES_TEST_POSTGRES'], {'progress-owner':'p'*40,'outsider':'x'*40})
    c = TestClient(app, headers={'Authorization':'Bearer '+'p'*40})
    pid = c.post('/projects', json={'name':'Progress and storage'}).json()['id']
    source(c, pid)
    url = f'/projects/{pid}/runs'
    rid = c.post(url, json={'question':QUESTION, 'mode':'evidence_only'}).json()['id']
    assert c.get(f'{url}/{rid}/report').json()['reasoner']['status'] == 'not_requested'
    principal = PRINCIPAL.set('outsider')
    try:
        with app.state.storage.connect() as db:
            assert db.execute('SELECT run_id FROM evidence_only_runs WHERE run_id=?', (rid,)).fetchone() is None
            assert db.execute('SELECT payload FROM run_events WHERE run_id=?', (rid,)).fetchone() is None
    finally:
        PRINCIPAL.reset(principal)


def test_postgres_excludes_registered_drafts_from_draft_evidence(monkeypatch):
    from ares.api import create_app
    from test_draft_review import check_project_drafts_are_not_independent

    monkeypatch.setenv("ARES_LEXICAL_ONLY", "1")
    monkeypatch.setenv("ARES_ORCHESTRATION", "langgraph")
    app = create_app(os.environ["ARES_TEST_POSTGRES"], {"draft-regression": "d" * 40})
    with TestClient(app, headers={"Authorization": "Bearer " + "d" * 40}) as api:
        check_project_drafts_are_not_independent(api)


def test_postgres_concurrent_draft_retry(monkeypatch):
    from ares.api import create_app
    from ares.postgres import PRINCIPAL
    from test_draft_packet import check_draft_retry, pytestmark as pdf_requirement

    if pdf_requirement.args[0]:
        pytest.skip("PDF tools are required for the retry integration test")
    monkeypatch.setenv("ARES_LEXICAL_ONLY", "1")
    keys = {"retry-owner": "q"*40, "retry-outsider": "b"*40}
    context = PRINCIPAL.set("retry-owner")
    try:
        with TestClient(create_app(os.environ["ARES_TEST_POSTGRES"], keys, auto_process=False),
                        headers={"Authorization": "Bearer " + keys["retry-owner"]}) as api:
            check_draft_retry(api, external=False)
    finally:
        PRINCIPAL.reset(context)


def test_owner_can_revoke_editor_in_postgres():
    from ares.api import create_app
    from ares.postgres import PRINCIPAL
    from test_api import check_membership_revocation

    app = create_app(os.environ["ARES_TEST_POSTGRES"],
                     {"alice": "a" * 40, "bob": "b" * 40, "charlie": "c" * 40},
                     auto_process=False)
    project = check_membership_revocation(app)
    token = PRINCIPAL.set("bob")
    try:
        with app.state.storage.connect() as db:
            assert db.execute("SELECT id FROM projects WHERE id=?", (project,)).fetchone() is None
            assert not db.execute(
                "SELECT has_table_privilege('ares_worker','memberships','DELETE')"
            ).fetchone()[0]
    finally:
        PRINCIPAL.reset(token)
