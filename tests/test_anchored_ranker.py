"""Regression tests for the opt-in exact-evidence backfill boundary."""

import pytest
from ares import anchored_ranker, study_ranker
from ares.retrieval import _hybrid_search


def citation(n, quote, tier=False, source='paper'):
    return {'label': f'S{n}', 'quote': quote, 'origin': 'user_supplied',
            'source_id': source, 'start_offset': n * 500, anchored_ranker.TIER: tier}


def test_reserves_at_most_one_additional_slot_and_keeps_first_two():
    primary = [citation(1, 'The accuracy of the parser was measured on 400 sentences. '
                           'Parser accuracy increased with token normalization. '
                           'The average parser accuracy was 86 percent.')]
    extra = [citation(2, 'The parser accuracy was measured independently on Dataset X.', True)]
    question = 'How did the authors measure parser accuracy?'
    expected = study_ranker.extract(primary, question)
    result = anchored_ranker.extract(primary + extra, question)
    assert len(expected) == len(result) == 3
    assert result[:2] == expected[:2]
    assert result[-1]['citation'] == extra[0]['label']
    assert extra[0]['quote'] == result[-1]['statement']
    assert result[-1]['method'] == anchored_ranker.POLICY
    assert result[-1]['status'] == 'candidate'


def test_never_introduces_a_different_source_under_a_supplemental_label():
    question = 'How was parser accuracy measured?'
    citations = [citation(1, 'Saunders measured parser accuracy with a tagged corpus.'),
                 citation(2, 'The authors measured parser accuracy with a different corpus.', True, source='other')]
    with pytest.raises(ValueError, match='same|single primary'):
        anchored_ranker.extract(citations, question)


@pytest.mark.parametrize('draft, lexical, origin, multiple, expected',
                         [(False, True, 'user_supplied', False, True),
                          (True, True, 'user_supplied', False, False),
                          (False, True, 'provider_abstract', False, False),
                          (False, True, 'user_supplied', True, False)])
def test_backfill_is_bounded_and_requires_a_single_document(monkeypatch, draft, lexical, origin, multiple, expected):
    import ares.retrieval

    monkeypatch.setenv('ARES_LEXICAL_ONLY', '1' if lexical else '0')
    monkeypatch.setattr(ares.retrieval, 'matching_feedback', lambda *args: {})
    commands = []

    class Storage:
        def search(self, db, project, question, *, limit, per_snapshot, **scope):
            commands.append((limit, per_snapshot, scope))
            return [{'id': str(i), 'source_id': ('other' if i == 2 and multiple else 'same'),
                     'origin': origin, 'text': f'passage {i}'}
                    for i in range(per_snapshot)]

    passages, trace = _hybrid_search(Storage(), None, 'project', 'question', diversify=True,
                                     backfill_sparse='anchored-v1', exclude_draft_inputs=draft)
    assert bool([p for p in passages if p.get(anchored_ranker.TIER)]) == expected
    assert len(passages) == (8 if expected else 3)
    assert len(commands) == (2 if expected else 1)
    assert commands[0][2] == ({'exclude_draft_inputs': True} if draft else {})
    assert trace['sparse_backfill']['policy'] == anchored_ranker.POLICY


def test_model_sees_bounded_selected_supplement_not_unverified_context():
    citations = [citation(1, 'primary 1'), citation(2, 'primary 2'), citation(3, 'primary 3'),
                 citation(4, 'other extra', True), citation(5, 'selected extra', True)]
    findings = [{'citation': 'S5', 'method': anchored_ranker.POLICY}]
    chosen, label = anchored_ranker.reasoner_context(citations, findings)
    assert [c['label'] for c in chosen] == ['S1', 'S2', 'S5']
    assert label == 'S5'
    citations[-1]['source_trace'] = {'status': 'original_unverified'}
    assert anchored_ranker.reasoner_context(citations, findings) == (citations, None)
