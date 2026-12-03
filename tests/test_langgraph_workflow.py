from ares.replay import verify_findings
from ares.workflow import POLICY, run_evidence_workflow
from test_research import client, project, source


def test_graph_routes_only_owned_external_runs():
    initial = ([], {}, [], {})
    calls = []

    def adapt(evidence):
        calls.append(evidence)
        return evidence

    assert run_evidence_workflow(lambda: initial, adapt, external=False) == initial
    assert run_evidence_workflow(lambda: None, adapt, external=True) is None
    assert not calls
    assert run_evidence_workflow(lambda: initial, adapt, external=True) == initial
    assert calls == [initial]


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
    assert any(f['source_id'] == src['id'] for f in report['findings'])
    replay = verify_findings(c.get(f'{route}/{rid}/replay.json').raise_for_status().json())
    assert replay['match'] and replay['model_identity_verified']
