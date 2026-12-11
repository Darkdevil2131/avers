"""Software fixtures for the local evaluation candidate."""
from types import SimpleNamespace

import pytest

from ares import research
from scripts import lexical_coverage_candidate as candidate


def passage(index, source='paper', *, start=None, origin='user_supplied'):
    start = index * 1000 if start is None else start
    return {'id': f'{source}:{index}', 'source_id': source, 'origin': origin,
            'digest': source, 'start_offset': start, 'end_offset': start + 700,
            'text': f'Indexed window {index}', 'license_status': 'project excerpt'}


DETAIL = {'mode': 'hybrid', 'reranked': True}


def test_bounded_recovery_preserves_anchors_and_search_scope(monkeypatch):
    baseline = [passage(i) for i in range(8)]
    # Candidate 88 merely overlaps the previously cited context. The other
    # source, abstract, and changed snapshot must be ignored before scoring.
    wider = [passage(88, start=400), passage(9, 'other'), passage(10),
             passage(11), passage(12, origin='provider_abstract'),
             dict(passage(14), digest='changed'), *[passage(20+i) for i in range(40)]]
    calls = []

    def search(connection, project, question, **opts):
        calls.append((connection, project, question, opts))
        return wider

    scored = []
    def rerank(question, texts):
        scored.extend(texts)
        return [1. if t.endswith((' 10', ' 11')) else 0. for t in texts]

    monkeypatch.setattr(candidate.retrieval, 'expand_passages', lambda db, rows: rows)
    monkeypatch.setattr(candidate.retrieval.DENSE, 'rerank', rerank)
    output, trace = candidate.recover(SimpleNamespace(search=search), 'db', 'owner-project', 'query',
                                      baseline, DETAIL, limit=8, exclude_digest='excluded',
                                      exclude_draft_inputs=True)
    assert calls == [('db', 'owner-project', 'query', {'limit': 32, 'per_snapshot': 16,
                                                      'exclude_digest': 'excluded', 'exclude_draft_inputs': True})]
    assert output[:6] == baseline[:6]
    assert [r['id'] for r in output[6:]] == ['paper:10', 'paper:11']
    assert all(r['coverage_origin'] == candidate.POLICY for r in output[6:])
    assert len(output) == 8 and trace['added'] == 2 and trace['candidates'] == 12
    assert len(scored) == 14
    for number in (88, 9, 12, 14):
        assert f'Indexed window {number}' not in scored


@pytest.mark.parametrize(('baseline', 'details'), [
    ([passage(0), passage(1, 'second')], DETAIL),
    ([passage(0, origin='provider_abstract')], DETAIL),
    ([passage(0)], {'mode': 'lexical'}),
])
def test_never_changes_multi_source_or_non_primary_or_lexical_report(baseline, details):
    result, trace = candidate.recover(object(), object(), 'project', 'query',
                                      baseline, details, limit=8)
    assert result is baseline and trace['added'] == 0


def test_reranker_failure_keeps_original(monkeypatch):
    baseline = [passage(i) for i in range(8)]
    monkeypatch.setattr(candidate.retrieval, 'expand_passages', lambda db, rows: rows)
    monkeypatch.setattr(candidate.retrieval.DENSE, 'rerank', lambda *_: [float('nan')] * 3)
    result, trace = candidate.recover(SimpleNamespace(search=lambda *_, **__: [passage(10)]),
                                      'db', 'project', 'query', baseline, DETAIL, limit=8)
    assert result is baseline and trace['outcome'] == 'reranker_unavailable'


def test_candidate_not_installed_in_application():
    assert research.hybrid_search is candidate.retrieval.hybrid_search



def test_sparse_baseline_cannot_fill_more_than_two_slots(monkeypatch):
    baseline = [passage(0)]
    wider = [passage(i) for i in range(1, 8)]
    monkeypatch.setattr(candidate.retrieval, 'expand_passages', lambda db, rows: rows)
    monkeypatch.setattr(candidate.retrieval.DENSE, 'rerank', lambda _, texts: [1.0] * len(texts))
    output, trace = candidate.recover(SimpleNamespace(search=lambda *_, **__: wider), 'db',
                                      'project', 'query', baseline, DETAIL, limit=8)
    assert output == [baseline[0], *[dict(p, rerank_score=1.0, coverage_origin=candidate.POLICY)
                                    for p in wider[:2]]]
    assert trace['added'] == 2
