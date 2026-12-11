"""Coordinate-only checks for retrieval attribution."""

import pytest

from scripts.trace_passage_misses import explain, rank_stage


def test_rank_is_one_based_and_excludes_short_overlaps():
    offsets = [('source', 0, 110), ('source', 90, 145)]
    assert rank_stage(offsets, [(100, 160)], 'source', 200) == 2
    assert rank_stage(offsets[:1], [(100, 160)], 'source', 200) is None


def test_trace_cannot_include_other_source_or_out_of_range():
    with pytest.raises(ValueError, match='source or coordinates'):
        rank_stage([('source', 0, 150), ('other', 0, 100)], [(0, 100)], 'source', 200)
    with pytest.raises(ValueError, match='source or coordinates'):
        rank_stage([('source', 0, 201)], [(0, 100)], 'source', 200)


@pytest.mark.parametrize(('stage', 'reason'), [
    ('indexed', 'no_indexed_chunk'),
    ('fusion', 'outside_lexical_and_dense_pool'),
    ('shortlist', 'dropped_at_fusion_cap'),
    ('selected', 'below_final_passage_budget'),
    ('expanded', 'lost_after_selection'),
])
def test_first_missing_stage(stage, reason):
    ranks = dict.fromkeys(('indexed', 'fusion', 'shortlist', 'selected', 'expanded'), 1)
    ranks['expanded'] = ranks[stage] = None
    assert explain(ranks) == reason
