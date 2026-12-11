"""Synthetic software boundary checks, not evidence of scientific accuracy."""

import pytest
import os

from ares.retrieval import DENSE
from ares.study_ranker import SELECTORS
from scripts import joint_context_candidate as candidate
from scripts.evaluate_semantic_evidence import cohort_manifest, evaluate_partition


def citation(text, **changes):
    return dict({'label': 'S1', 'source_id': 'paper', 'start_offset': 100,
                 'quote': text, 'origin': 'user_supplied',
                 'source_trace': {'status': 'project_excerpt'}}, **changes)


def test_joint_scoring_keeps_original_coordinates_and_three_slots(monkeypatch):
    text = '\n\n'.join(f'The instrument recorded measurement number {i} during the observed experiment.'
                       for i in range(5))
    seen = []

    def score(question, inputs):
        assert question == 'Which measurement was recorded?'
        seen.extend(inputs)
        return list(range(len(inputs)))

    monkeypatch.setattr(DENSE, 'rerank', score)
    result = candidate.extract([citation(text)], 'Which measurement was recorded?')
    assert len(result) == 3
    assert any(t.startswith('Evidence sentence: ') and '\nContext: ' in t for t in seen)
    for item in result:
        assert text[item['start_offset'] - 100:item['end_offset'] - 100] == item['statement']
        assert item['method'] == candidate.POLICY and item['status'] == 'candidate'
    assert candidate.POLICY not in SELECTORS


@pytest.mark.parametrize('values', [[], [float('nan')], [float('inf')]])
def test_invalid_scores_fail_closed(monkeypatch, values):
    monkeypatch.setattr(DENSE, 'rerank', lambda *args: values)
    with pytest.raises(ValueError, match='invalid scores'):
        candidate.extract([citation('The experiment measured the instrument under controlled conditions.')], 'Which instrument?')


def test_nonprimary_text_never_reaches_model(monkeypatch):
    def forbidden(*args):
        raise AssertionError('Unverified source was scored')
    monkeypatch.setattr(DENSE, 'rerank', forbidden)
    text = 'This record describes an apparently relevant experiment and its results.'
    assert candidate.extract([citation(text, origin='provider_abstract'),
                              citation(text, source_trace={'status': 'original_unverified'})],
                             'Which experiment?') == []


def test_authenticated_queue_and_registration_cleanup(tmp_path, monkeypatch):
    monkeypatch.setenv('ARES_FINDING_SELECTOR', 'scifact-study-v2')
    monkeypatch.setattr(DENSE, 'rerank', lambda q, inputs: [1.0] * len(inputs))
    monkeypatch.setattr(DENSE, 'reranker_identity', lambda: 'a' * 64)
    text = 'The sensor recorded a higher measurement during the controlled experiment.'
    case = {'paper_id': 'software-only', 'question_id': 'fixture',
            'question': 'What measurement did the sensor record?',
            'source': {'url': 'https://example.org/software-fixture', 'text': text,
                       'license_status': 'Synthetic software fixture'},
            'gold_spans': [(0, len(text))]}
    rows, durations = evaluate_partition([case], candidate.POLICY, False, False, False)
    assert rows[0]['first'] and rows[0]['any'] and rows[0]['status'] == 'completed'
    assert len(durations) == 1 and durations[0] > 0
    assert candidate.POLICY not in SELECTORS
    assert os.environ['ARES_FINDING_SELECTOR'] == 'scifact-study-v2'


def test_failed_evaluation_restores_configuration(monkeypatch):
    import scripts.evaluate_semantic_evidence as evaluator
    monkeypatch.setenv('ARES_FINDING_SELECTOR', 'scifact-study-v2')

    def fail(*args, **kwargs):
        os.environ['ARES_FINDING_SELECTOR'] = candidate.POLICY
        raise RuntimeError('Software failure')

    monkeypatch.setattr(evaluator, 'evaluate_group', fail)
    with pytest.raises(RuntimeError, match='Software failure'):
        evaluate_partition([], candidate.POLICY, False, False, False)
    assert candidate.POLICY not in SELECTORS
    assert os.environ['ARES_FINDING_SELECTOR'] == 'scifact-study-v2'


def test_manifest_excludes_labels_and_binds_input_bytes():
    case = {'paper_id': 'p', 'question_id': 'q', 'question': 'Which result?',
            'source': {'text': 'Original source'}, 'gold_spans': [(0, 2)], 'gold': ['secret']}
    original = cohort_manifest([case])
    assert cohort_manifest([dict(case, gold=['changed'], gold_spans=[(1, 3)])]) == original
    assert cohort_manifest([dict(case, question='Another question')]) != original
    assert 'secret' not in str(original) and 'gold' not in str(original)
