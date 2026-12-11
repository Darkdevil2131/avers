"""Telemetry contract tests only; these fixtures are not research evidence."""

import pytest

from scripts.inference_soak_check import report_attempts, verified_model_return

PIN = 'a' * 64


def receipt(**changes):
    return dict({'status': 'completed', 'model_sha256': PIN, 'generation_seconds': 2.5,
                 'peak_process_rss_kib': 1800000}, **changes)


@pytest.mark.parametrize('changes', [
    {'generation_seconds': True}, {'generation_seconds': float('nan')},
    {'generation_seconds': 0}, {'peak_process_rss_kib': False}, {'peak_process_rss_kib': 0},
    {'model_sha256': 'b' * 64}, {'status': 'not_requested'}, {'status': 'unavailable'},
])
def test_inconsistent_telemetry_does_not_count_as_inference(changes):
    assert not verified_model_return(receipt(**changes), PIN)


def test_digest_alone_or_timeout_does_not_count_as_inference():
    assert not verified_model_return({'model_sha256': PIN, 'status': 'rejected'}, PIN)
    assert not verified_model_return(receipt(), None)


def test_attempt_return_is_separate_from_proposal_approval_and_retry():
    attempts = report_attempts(
        {'status': 'rejected', 'reason': 'time budget', 'initial_attempt': receipt(status='rejected')}, PIN)
    assert [a['verified_return'] for a in attempts] == [True, False]
    assert report_attempts(receipt(status='abstained'), PIN)[0]['verified_return'] is True


def test_repeated_sentence_must_be_at_the_annotated_location_in_the_right_source():
    from scripts.inference_soak_check import annotated_location

    source = "Measured result.\n\nMeasured result."
    span = [(0, 16)]
    finding = {'source_id': 'paper', 'start_offset': 0, 'end_offset': 16, 'statement': 'Measured result.'}
    assert annotated_location(finding, 'statement', 'paper', source, span)
    for changed in [
        {'start_offset': 18, 'end_offset': 34}, {'source_id': 'unrelated'},
        {'statement': 'Invented result.'}, {'statement': ''}, {'start_offset': -1}, {'end_offset': True},
    ]:
        assert not annotated_location(dict(finding, **changed), 'statement', 'paper', source, span)


def test_selection_preserves_offsets_after_trimming_source():
    from scripts.qasper_workload import select_cases

    first = 'This is the complete annotated paragraph for the real loader.'
    second = 'A separate paragraph.'
    papers = {'paper': {'title': 'Translation example', 'abstract': '',
                        'full_text': [{'section_name': ' Results  ', 'paragraphs': [first, second, first]}],
                        'qas': [{'question': 'What was the outcome?', 'question_id': 'q',
                                 'answers': [{'answer': {'evidence': [first]}}]}]}}
    case = select_cases(papers, 1)[0]
    assert len(case['gold_spans']) == 2
    assert all(case['source']['text'][left:right] == first for left, right in case['gold_spans'])
