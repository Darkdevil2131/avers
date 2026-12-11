"""Software fixtures for auditing results, not scientific evaluation."""

import pytest

from scripts.evidence_stage_audit import evidence_stage


QUOTE = 'This is the original annotated evidence and not a model response.'
CASE = {'source': {'text': QUOTE}, 'gold_spans': [(0, len(QUOTE))]}
CITATION = {'start_offset': 0, 'end_offset': len(QUOTE), 'quote': QUOTE}
FINDING = {'start_offset': 0, 'end_offset': len(QUOTE), 'statement': QUOTE}


@pytest.mark.parametrize(('citations', 'raw', 'eligible', 'findings', 'expected'), [
    ([], [], [], [], 'retrieval'),
    ([CITATION], [], [], [], 'capture'),
    ([CITATION], [FINDING], [], [], 'eligibility'),
    ([CITATION], [FINDING], [FINDING], [], 'top_three'),
    ([CITATION], [FINDING], [FINDING], [FINDING], 'rank_one'),
])
def test_stage_boundaries(citations, raw, eligible, findings, expected):
    assert evidence_stage(CASE, citations, raw, eligible, findings) == expected


def test_mismatched_source_rejected_even_after_valid_citation():
    with pytest.raises(ValueError, match='original paper'):
        evidence_stage(CASE, [CITATION, dict(CITATION, quote='fake')], [], [], [])
