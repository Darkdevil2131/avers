import pytest

from scripts.evaluate_qasper_selection import diagnostic_offsets


GOLD = "These annotated observations answer the paper question."
OTHER = "Another section states an unrelated result in the paper."
TEXT = f"{OTHER}\n\n{GOLD}"


def span(value, key):
    start = TEXT.index(value)
    return {key: value, 'start_offset': start, 'end_offset': start + len(value)}


@pytest.mark.parametrize(('stage', 'expected'), [
    (0, 'retrieved_passage'), (1, 'raw_sentence'), (2, 'eligible_sentence'),
    (3, 'final_three'), (4, 'rank_one'), (5, None),
])
def test_trace_identifies_first_missing_stage(stage, expected):
    case = {'source': {'text': TEXT}, 'gold': [GOLD]}
    good, bad = span(GOLD, 'statement'), span(OTHER, 'statement')
    citations = [span(GOLD if stage >= 1 else OTHER, 'quote')]
    offered = [good] if stage >= 2 else []
    eligible = ([good, bad] if stage == 4 else [good]) if stage >= 3 else []
    if stage == 4:
        citations.append(span(OTHER, 'quote'))
        offered.append(bad)
    final = [bad, good] if stage == 4 else [good] if stage == 5 else []
    trace = diagnostic_offsets(case, citations, offered, eligible, final)
    assert trace['first_missed_stage'] == expected


def test_rejects_span_with_wrong_offset():
    case = {'source': {'text': TEXT}, 'gold': [GOLD]}
    wrong = dict(span(GOLD, 'quote'), start_offset=0, end_offset=len(GOLD))
    with pytest.raises(ValueError, match='does not match'):
        diagnostic_offsets(case, [wrong], [], [], [])
