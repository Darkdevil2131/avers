from ares.replay import verify_findings
from ares.workflow import POLICY, run_evidence_workflow
from test_research import client, project, source


def test_graph_routes_only_owned_external_runs():
    passages = ([], {})
    initial = ([], {}, [], {})
    completed = []

    def run(*, external, owned=lambda: True, gather=lambda: passages, extract=lambda _: []):
        return run_evidence_workflow(gather, extract, lambda *_: initial, lambda e: e,
                                     external=external, owned=owned, record=completed.append)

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
    expected = ['gather_evidence', 'extract_findings', 'critique_evidence']
    assert report['execution']['orchestration_stages'] == expected
    events = c.get(f'{route}/{rid}/events').raise_for_status().json()
    assert [event['stage'] for event in events if event['stage'].startswith('workflow_')] == [
        'workflow_' + stage for stage in expected
    ]
    assert any(f['source_id'] == src['id'] for f in report['findings'])
    replay = verify_findings(c.get(f'{route}/{rid}/replay.json').raise_for_status().json())
    assert replay['match'] and replay['model_identity_verified']
