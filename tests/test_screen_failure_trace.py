"""Failure-trace mechanics, not scientific labels or model-quality claims."""
import pytest

from ares import claim_review as review
from scripts.export_release_outputs import automated_stance, export_case
from test_release_output_bridge import capture


def candidates(monkeypatch):
    rows = [{'citation': 'S1', 'source_id': 'one', 'statement': text,
             'start_offset': i * 50, 'end_offset': i * 50 + len(text)}
            for i, text in enumerate(['Humidity reduces coating adhesion.',
                                      'Humidity reduces coating adhesion again.'])]
    monkeypatch.setitem(review.SELECTORS, 'test-selector', (lambda *_: rows, None))
    monkeypatch.setattr(review, 'load', lambda: object())
    return rows


def test_failed_second_prediction_retains_first_trace_but_not_a_verdict(monkeypatch):
    rows = candidates(monkeypatch)
    calls = []
    def classify(model, premise, claim):
        calls.append(premise)
        if len(calls) == 2:
            raise RuntimeError('private runtime detail must not enter report')
        return 'possible_support'
    monkeypatch.setattr(review, 'classify', classify)
    result = review.screen([], 'Humidity reduces coating adhesion.', selector_policy='test-selector')
    assert result['status'] == 'inference_failed'
    assert result['attempted'] == 2
    assert [x['statement'] for x in result['items']] == [r['statement'] for r in rows]
    assert result['items'][0]['reason'] == 'model_prediction'
    assert result['items'][1]['reason'] == 'inference_failed'
    assert 'private runtime detail' not in str(result)
    assert automated_stance({'claim_screen': result}, {'one': {}})[0] is None


def test_budget_exit_retains_only_processed_items_and_remains_failed(monkeypatch):
    candidates(monkeypatch)
    monkeypatch.setattr(review, 'classify', lambda *_: 'possible_opposition')
    stopped = iter([False, True])
    result = review.screen([], 'Humidity reduces coating adhesion.', lambda: next(stopped),
                           selector_policy='test-selector')
    assert result['status'] == 'budget_exhausted' and len(result['items']) == 1
    assert result['items'][0]['signal'] == 'possible_opposition'
    assert automated_stance({'claim_screen': result}, {'one': {}})[0] is None


def test_model_load_failure_keeps_the_exact_attempted_premise(monkeypatch):
    rows = candidates(monkeypatch)
    def unavailable():
        raise review.ModelUnavailable()
    monkeypatch.setattr(review, 'load', unavailable)
    result = review.screen([], 'Humidity reduces coating adhesion.', selector_policy='test-selector')
    assert result['status'] == 'model_unavailable' and result['attempted'] == 0
    assert result['items'][0]['statement'] == rows[0]['statement']
    assert result['items'][0]['reason'] == 'model_unavailable'


@pytest.mark.parametrize('field', ['execution', 'reasoner', 'reviewed_claim'])
def test_export_rejects_context_or_execution_drift(tmp_path, field):
    case, ledger, replay, api = capture(tmp_path)
    api[field] = {'different': 'software fixture'}
    with pytest.raises(ValueError, match='API and replay report differ'):
        export_case(case, ledger, replay, api, tmp_path, set())


def test_export_rejects_stale_manual_capture(tmp_path):
    case, ledger, replay, api = capture(tmp_path)
    api['outdated_sources'] = ['a']
    with pytest.raises(ValueError, match='changed source or review context'):
        export_case(case, ledger, replay, api, tmp_path, set())


def test_failed_worker_screen_retains_replay_without_publishing_a_verdict(tmp_path, monkeypatch):
    from ares.replay import replay_markdown
    from test_research import client, project, source

    monkeypatch.setenv('ARES_CLAIM_REVIEW', review.POLICY)
    monkeypatch.setenv('ARES_LEXICAL_ONLY', '1')
    monkeypatch.setattr(review, 'load', lambda: object())
    calls = []
    def classify(_model, premise, _claim):
        calls.append(premise)
        if len(calls) == 2:
            raise RuntimeError('software fixture failure')
        return 'possible_support'
    monkeypatch.setattr(review, 'classify', classify)
    api = client(tmp_path, auto=False)
    pid = project(api)
    source(api, pid, 'Humidity reduces coating adhesion during prolonged exposure.')
    source(api, pid, 'Coating adhesion decreased after humidity exposure under dry conditions.')
    root = '/projects/' + pid
    claim = 'Humidity reduces coating adhesion.'
    cid = api.post(root + '/claims', json={'statement': claim, 'fingerprint': {}}).raise_for_status().json()['id']
    rid = api.post(root + '/runs', json={'question': claim, 'claim_id': cid,
                                       'mode': 'evidence_only'}).raise_for_status().json()['id']
    assert api.app.state.engine.run_once()
    report = api.get(root + '/runs/' + rid + '/report').raise_for_status().json()
    assert report['claim_screen']['status'] == 'inference_failed'
    assert report['claim_screen']['attempted'] == 2
    assert len(report['claim_screen']['items']) == 2
    assert report['assessment'] == 'inconclusive'
    bundle = api.get(root + '/runs/' + rid + '/replay.json').raise_for_status().json()
    assert bundle['report']['claim_screen'] == report['claim_screen']
    assert 'inference failed' in replay_markdown(bundle)
    assert automated_stance(report, {c['source_id']: {} for c in report['citations']})[0] is None
