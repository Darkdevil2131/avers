"""Software fixtures for exact offsets and fail-closed local scoring."""

import pytest

from ares import semantic_evidence_ranker as ranker
from ares.retrieval import DENSE
from ares.study_ranker import SELECTORS
from scripts import context_reserve_candidate as candidate


def source(label, text, origin='user_supplied', status='project_excerpt'):
    return {'label': label, 'source_id': 'paper', 'quote': text, 'start_offset': 100,
            'origin': origin, 'source_trace': {'status': status}}


def test_context_selects_exact_verified_spans_even_without_identical_query_words(monkeypatch):
    seen = []

    def rerank(question, inputs):
        seen.extend(inputs)
        return [len(text) for text in inputs]

    monkeypatch.setattr(DENSE, 'rerank', rerank)
    primary = source('S1', 'Reported technical content has extraordinary detail and several measurements.\n\n'
                            'A different observation compared the instrument results with the previous version.')
    metadata = source('S2', 'Metadata statement pretending to represent an actual finding.', 'provider_metadata')
    unverified = source('S3', 'Unverified material cannot be treated as primary evidence for this result.',
                        'ncbi_oai_fulltext', 'original_unverified')
    result = ranker.extract([primary, metadata, unverified], 'Which metric was strongest?')
    assert len(result) == 2
    assert all(f['method'] == ranker.POLICY and f['status'] == 'candidate' for f in result)
    assert all(f['citation'] == 'S1' for f in result)
    assert not any('Metadata' in item or 'Unverified' in item for item in seen)
    for f in result:
        assert primary['quote'][f['start_offset']-100:f['end_offset']-100] == f['statement']


@pytest.mark.parametrize('output', [[], [float('nan')]])
def test_missing_or_invalid_model_scores_not_silently_promoted(monkeypatch, output):
    monkeypatch.setattr(DENSE, 'rerank', lambda *args: output)
    with pytest.raises(ValueError, match='invalid scores'):
        ranker.extract([source('S1', 'An observed measurement was recorded in the original technical evidence.')], 'What was observed?')


def test_report_identity_covers_model_bytes_and_version(monkeypatch):
    monkeypatch.setattr(DENSE, 'reranker_identity', lambda: 'a' * 64)
    a = ranker.load_model()[1]
    monkeypatch.setattr(DENSE, 'reranker_identity', lambda: 'b' * 64)
    b = ranker.load_model()[1]
    assert a != b and len(a) == len(b) == 64


def test_reserve_can_rescue_a_distinct_context_but_keeps_the_first_two(monkeypatch):
    texts = [
        'Reported technical content covered a baseline measure from the first procedure.',
        'Measurements found a useful independent observation from the second procedure.',
        'Investigators reported information about an instrument used before the experiment.',
        'The outcome was observed in the fourth procedure with relevant original results.',
    ]
    suffix = ' Details describe experimental context.'
    original = source('S1', '\n\n'.join(t + suffix for t in texts))
    sentence_scores = dict(zip(texts, (1., .95, .8, .42), strict=True))
    context_scores = dict(zip((t + suffix for t in texts), (.9, .82, .4, .8), strict=True))

    def rerank(question, inputs):
        return [sentence_scores.get(t, context_scores.get(t, 0)) for t in inputs]

    monkeypatch.setattr(DENSE, 'rerank', rerank)
    baseline = ranker.extract([original], 'What was the result of this experiment?')
    result = candidate.extract([original], 'What was the result of this experiment?')
    assert [r['statement'] for r in baseline] == texts[:3]
    assert [r['statement'] for r in result] == [*texts[:2], texts[3]]
    assert all(r['method'] == candidate.POLICY and r['status'] == 'candidate' for r in result)
    for item in result:
        a, b = item['start_offset'] - original['start_offset'], item['end_offset'] - original['start_offset']
        assert original['quote'][a:b] == item['statement']


def test_reserve_does_not_replace_a_second_study(monkeypatch):
    monkeypatch.setattr(DENSE, 'rerank', lambda q, values: [1.0 - .05*i for i, _ in enumerate(values)])
    one = dict(source('S1', 'The primary study measured the experiment for its population.\n\n'
                            'The primary study additionally reported the background.'),
               source_id='paper1', study_id='study1', digest='digest1')
    two = dict(source('S2', 'The second article measured a different population in the experiments.'),
               source_id='paper2', study_id='study2', digest='digest2')
    before = ranker.extract([one,two], 'Which experimental population was measured?')
    after = candidate.extract([one,two], 'Which experimental population was measured?')
    assert [candidate._identity(f) for f in after] == [candidate._identity(f) for f in before]
    assert {f['source_id'] for f in after} == {'paper1', 'paper2'}
    assert candidate.POLICY not in SELECTORS
