from scripts.audit_extractive_coverage import aligned_groups, by_selection, covers, occurrences
from scripts.calibrate_answer_span import choose


def test_occurrences_keep_verified_coordinates_and_reject_partial_numbers():
    original = '113 13.5 0.13 13; word\n similarity and word similarities'
    assert [original[a:b] for a, b in occurrences(original, '13')] == ['13']
    assert [original[a:b] for a, b in occurrences(original, 'Word similarity')] == ['word\n similarity']


def test_no_unannotated_occurrence_and_no_switch_to_another_annotators_gold():
    text = 'Earlier 13. Later 13. Other metric 19.'
    earlier, later, other = 'Earlier 13.', 'Later 13.', 'Other metric 19.'
    case = {'source': {'text': text}, 'gold_spans': [(12, 21), (22, len(text))]}
    count, groups = aligned_groups(case, [
        {'extractive_spans': ['13', '19'], 'evidence': [earlier, later]},
        {'extractive_spans': ['19'], 'evidence': [other]},
    ])
    assert count == 2 and len(groups) == 1
    assert covers(groups, [(22, len(text))])
    assert not covers(groups, [(0, 21)])


def test_same_answer_must_fit_visible_windows():
    g = [[[(8, 13)], [(20, 24)]]]
    assert not covers(g, [(8, 10), (10, 13), (20, 24)])
    assert covers(g, [(8, 13), (20, 24)])
    assert by_selection(g, [(8, 13), (20, 24)], True, False, True)['stage'] == 'complete_only_across_quotes'
    assert by_selection(g, [(8, 13)], True, True, True)['stage'] == 'eligible_complete_quote_not_selected'
    assert by_selection(g, [(0, 2), (8, 25)], True, True, True)['stage'] == 'complete_quote_ranked_lower'
    assert by_selection(g, [(8, 25)], True, True, True)['stage'] == 'complete_first'
    assert by_selection(g, [], True, False, True)['stage'] == 'eligible_fragments_only'
    assert by_selection(g, [], True, False, False)['stage'] == 'lost_at_candidate_eligibility'
    assert by_selection(g, [], False, False, False)['stage'] == 'not_in_locked_citations'


def test_unanswerable_and_yes_no_are_not_extractive_qualifications():
    case = {'source': {'text': 'It improved'}, 'gold_spans': [(0, 11)]}
    count, groups = aligned_groups(case, [
        {'extractive_spans': ['improved'], 'evidence': ['It improved'], 'unanswerable': True},
        {'extractive_spans': ['improved'], 'evidence': ['It improved'], 'yes_no': False},
    ])
    assert count == 2 and not groups


def test_calibration_exact_mode_requires_real_gain_and_blocks_either_loss():
    candidate = [({'unresolved_reference': False}, 8, 0)]
    assert choose([(candidate, [1], [0])], exact_objective=True)[1] is None
    assert choose([(candidate, [1], [0])])[1] == 8
    assert choose([(candidate, [0], [1])], exact_objective=True)[1] == 8
    for paragraph, exact in [([-1], [0]), ([0], [-1])]:
        assert choose([(candidate, [0], [1]), (candidate, paragraph, exact)],
                      exact_objective=True)[1] is None
