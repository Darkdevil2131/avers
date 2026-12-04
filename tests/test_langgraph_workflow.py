import pytest

from ares.replay import verify_findings
from ares.workflow import POLICY, run_evidence_workflow
from test_research import client, project, source


def test_graph_routes_only_owned_external_runs():
    passages = ([], {})
    initial = ([], {}, [], {})
    completed = []

    def run(*, external, owned=lambda: True, gather=lambda: passages, extract=lambda _: []):
        result = run_evidence_workflow(gather, extract, lambda *_: initial, lambda e: e,
                                     external=external, owned=owned, record=completed.append)
        return result["evidence"] if result else None

    assert run(external=True, owned=lambda: False) is None
    assert run(external=True, gather=lambda: None) is None
    assert not completed
    assert run(external=False) == initial
    assert completed == ["gather_evidence", "extract_findings", "critique_evidence"]
    completed.clear()
    assert run(external=True) == initial
    assert completed == ["gather_evidence", "extract_findings", "critique_evidence", "follow_up"]

    active = True
    def lose_lease(_):
        nonlocal active
        active = False
        return []
    completed.clear()
    assert run(external=True, owned=lambda: active, extract=lose_lease) is None
    assert completed == ["gather_evidence"]


def test_queued_langgraph_report_preserves_citations_and_replay(tmp_path, monkeypatch):
    monkeypatch.setenv('ARES_ORCHESTRATION', 'langgraph')
    monkeypatch.setenv('ARES_LEXICAL_ONLY', '1')
    monkeypatch.setenv('LANGSMITH_TRACING', 'true')
    c = client(tmp_path, auto=False)
    pid = project(c)
    src = source(c, pid)
    route = f'/projects/{pid}/runs'
    rid = c.post(route, json={'question': 'How does humidity affect coating stability?',
                              'mode': 'evidence_only'}).raise_for_status().json()['id']
    assert c.app.state.engine.run_once()
    report = c.get(f'{route}/{rid}/report').raise_for_status().json()
    assert report['execution']['orchestration_policy'] == POLICY
    expected = ['gather_evidence', 'extract_findings', 'critique_evidence', 'synthesize_report']
    assert report['execution']['orchestration_stages'] == expected
    events = c.get(f'{route}/{rid}/events').raise_for_status().json()
    assert [event['stage'] for event in events if event['stage'].startswith('workflow_')] == [
        'workflow_' + stage for stage in expected
    ]
    assert any(f['source_id'] == src['id'] for f in report['findings'])
    replay = verify_findings(c.get(f'{route}/{rid}/replay.json').raise_for_status().json())
    assert replay['match'] and replay['model_identity_verified']


@pytest.mark.parametrize("loss", ["cancel", "lease_takeover"])
def test_interrupted_discovery_cannot_emit_stale_events_or_publish(tmp_path, monkeypatch, loss):
    from ares import research
    monkeypatch.setenv("ARES_ORCHESTRATION", "langgraph")
    monkeypatch.setenv("ARES_LEXICAL_ONLY", "1")
    c = client(tmp_path, auto=False)
    pid = project(c)
    source(c, pid)
    route = f"/projects/{pid}/runs"
    rid = c.post(route, json={"question": "How does humidity affect coating stability?"}).raise_for_status().json()["id"]
    engine = c.app.state.engine

    def race(*_):
        if loss == "cancel":
            c.post(f"{route}/{rid}/cancel").raise_for_status()
        else:
            with engine.database.connect() as db:
                db.execute("UPDATE run_state SET attempts=2 WHERE run_id=?", (rid,))
        return {"status": "test_only"}, [{"kind": "test"}], []

    def prior_art(_question, _collection, _provider, stopped, event):
        assert stopped()
        event("late_test_event", {})
        return {"status": "not_requested"}, []

    monkeypatch.setattr(research, "generate_proposals", race)
    monkeypatch.setattr(research, "search_prior_art", prior_art)
    monkeypatch.setattr(research, "screen_prior_art", lambda *_: {})
    assert engine.execute(rid) is False
    with engine.database.connect() as db:
        assert db.execute("SELECT 1 FROM reports WHERE run_id=?", (rid,)).fetchone() is None
        assert db.execute("SELECT 1 FROM research_memory WHERE run_id=?", (rid,)).fetchone() is None
    stages = {e["stage"] for e in c.get(f"{route}/{rid}/events").raise_for_status().json()}
    assert {"evidence_ready", "reasoner_started"} <= stages
    assert not stages & {"late_test_event", "workflow_investigate_hypotheses", "workflow_synthesize_report", "report"}


@pytest.mark.parametrize("configured", [None, "legacy", "langgraph"])
def test_all_configurations_use_one_authenticated_queue(tmp_path, monkeypatch, configured):
    from ares import api as api_module
    from test_research import KEYS

    if configured is None:
        monkeypatch.delenv("ARES_ORCHESTRATION", raising=False)
    else:
        monkeypatch.setenv("ARES_ORCHESTRATION", configured)
    monkeypatch.setenv("ARES_LEXICAL_ONLY", "1")
    c = client(tmp_path, auto=False)
    pid = project(c)
    root = f"/projects/{pid}"
    source(c, pid)
    packet = {"question": "How does humidity affect coating stability?", "mode": "evidence_only"}
    outside = {"Authorization": "Bearer " + KEYS["bob"]}
    assert c.post(root + "/runs", headers={"Authorization": ""}, json=packet).status_code == 401
    assert c.post(root + "/runs", headers=outside, json=packet).status_code == 404
    assert c.post(root + "/runs", json={**packet, "question": ""}).status_code == 422

    # A valid user outside the project must not trigger PDF parsing or agent work.
    def unexpected_parser(*unused):
        pytest.fail("An outsider's document reached the parser")

    monkeypatch.setattr(api_module, "parse_pdf", unexpected_parser)
    assert c.post(root + "/sources/pdf", params={"license_status": "fixture"}, content=b"%PDF-fixture",
                  headers={**outside, "Content-Type": "application/pdf"}).status_code == 404
    engine = c.app.state.engine
    assert not engine.run_once()

    run_id = c.post(root + "/runs", json=packet).raise_for_status().json()["id"]
    prefix = f"{root}/runs/{run_id}"
    assert c.get(prefix).raise_for_status().json()["status"] == "queued"
    assert engine.run_once()
    report = c.get(prefix + "/report").raise_for_status().json()
    assert report["execution"]["orchestration_policy"] == POLICY
    assert report["execution"]["orchestration_stages"] == [
        "gather_evidence", "extract_findings", "critique_evidence", "synthesize_report"]
