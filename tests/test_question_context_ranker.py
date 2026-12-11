"""Software contracts; scientific relevance is scored only on real papers."""

from ares import question_context_ranker as ranker, study_ranker


def citation(label, quote, origin='user_supplied', offset=100):
    return {'label': label, 'source_id': label, 'quote': quote, 'start_offset': offset,
            'end_offset': offset + len(quote), 'url': 'https://example.org/' + label,
            'origin': origin, 'title': 'Parser Evaluation'}


def test_context_ranking_uses_only_bounded_real_source_spans():
    paper = citation('S1', 'The earlier section explains parser coverage.\n\n'
                          'The evaluation measured parser accuracy on the baseline at 81 percent. '
                          'We report parser accuracy separately for each dialect.')
    metadata = citation('S2', 'The baseline used a parser to measure accuracy on this record.',
                        origin='catalogue_metadata')
    findings = ranker.extract([paper, metadata], 'What was the baseline parser accuracy?')
    assert 0 < len(findings) <= 3
    assert all(row['source_id'] == 'S1' and row['status'] == 'candidate' for row in findings)
    for row in findings:
        i, j = row['start_offset'] - 100, row['end_offset'] - 100
        assert row['method'] == ranker.POLICY
        assert row['statement'] == paper['quote'][i:j]


def test_experimental_weights_are_replayable_but_not_served():
    assert study_ranker.POLICY == 'scifact-study-v2'
    assert ranker.POLICY not in study_ranker.SELECTORS
    weights, sha = ranker.load_model()
    assert len(weights) == len(ranker.FEATURES)
    assert len(sha) == 64 and ranker.extract([], 'a question') == []
