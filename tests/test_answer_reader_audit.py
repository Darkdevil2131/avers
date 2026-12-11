"""Mechanical parser tests; fixtures are not scientific evidence."""

import hashlib
import json
from zipfile import ZipFile

import pytest

from scripts.audit_answer_reader import MAX_BYTES, digest, measure_flags, phrase_support, read_artifact


def test_bounded_artifact_parser_does_not_read_additional_members(tmp_path):
    path = tmp_path / 'receipt.zip'
    data = json.dumps({'sample': 'software fixture'}).encode()
    with ZipFile(path, 'w') as handle:
        handle.writestr('answer-order-results.json', data)
    assert read_artifact(path, {'answer-order-results.json'}) == (
        {'sample': 'software fixture'}, hashlib.sha256(data).hexdigest(),
    )
    with ZipFile(path, 'a') as handle:
        handle.writestr('second.json', '{}')
    with pytest.raises(ValueError, match='envelope'):
        read_artifact(path, {'answer-order-results.json'})


def test_oversized_json_artifact_fails_before_read(tmp_path):
    path = tmp_path / 'receipt.zip'
    with ZipFile(path, 'w') as handle:
        handle.writestr('answer-order-results.json', 'x' * (MAX_BYTES + 1))
    with pytest.raises(ValueError, match='envelope'):
        read_artifact(path, {'answer-order-results.json'})


def test_phrase_support_keeps_annotations_separate_and_checks_boundaries():
    # Matching “cat” inside “catalog” would inflate this mechanical count.
    assert phrase_support(['CATALOG', 'dog is here'], [['cat', 'dog'], ['DOG'], []]) == [
        {'matched_phrases': 1, 'annotated_phrases': 2},
        {'matched_phrases': 1, 'annotated_phrases': 1},
    ]


def test_receipt_flags_depend_on_exact_source_hash_and_gold_bounds():
    text = 'Intro. Measured paragraph sentence. Summary.'
    a, b = 7, len(text) - 9
    case = {'source': {'text': text}, 'gold_spans': [(a, b)]}
    row = {'citation_coordinates': [[0, len(text), digest(text)]],
           'selected_spans': [{'start_offset': a, 'end_offset': b,
                               'statement_sha256': digest(text[a:b]), 'annotated_match': True}],
           'first': True, 'any': True}
    assert measure_flags(case, row) == (True, True)
    row['selected_spans'][0]['annotated_match'] = False
    with pytest.raises(ValueError, match='does not reproduce'):
        measure_flags(case, row)
    row['citation_coordinates'][0][2] = '0' * 64
    with pytest.raises(ValueError, match='citation hash'):
        measure_flags(case, row)


def _anchor(statement, span):
    left = statement.index(span)
    return {'statement': statement, 'start_offset': 100,
            'answer_anchor': {'start_offset': 100 + left, 'end_offset': 100 + left + len(span)}}


@pytest.mark.parametrize('span', ['sec:methods-overview', 'methods-overview', 'TABREF14'])
def test_reject_serialized_references_even_if_the_reader_omits_the_prefix(span):
    from scripts.answer_span_candidate import anchor_is_reference

    row = _anchor('See sec:methods-overview and TABREF14 for context.', span)
    assert anchor_is_reference(row)


def test_normal_section_labels_remain_usable():
    from scripts.answer_span_candidate import anchor_is_reference

    assert not anchor_is_reference(_anchor('Figure 2 shows the sampling plan.', 'Figure 2'))


def test_reference_veto_abstains_instead_of_promoting_the_runner_up():
    from scripts.answer_span_candidate import pick

    marker = _anchor('The account in sec:method notes related limits.', 'sec:method')
    real = _anchor('Figure 2 shows the sampling plan.', 'Figure 2')
    trials = [(marker, 10., 0.), (real, 8., 0.)]
    assert pick(trials, 'reader_margin', 4.) is None
    assert pick(trials, 'reader_margin', 4., legacy_reference_anchors=True) == 0
    assert pick([trials[1]], 'reader_margin', 4.) == 0
    # Calibrator uses the same decision with no source text in its score rows.
    assert pick([({'unresolved_reference': True}, 10., 0.)], 'reader_margin', 4.) is None
