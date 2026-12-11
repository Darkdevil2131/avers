"""Software fixtures for exact offsets and fail-closed local scoring."""

import pytest

from ares import semantic_evidence_ranker as ranker
from ares.retrieval import DENSE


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
