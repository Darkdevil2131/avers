from ares.space_review import examine, review

CLAIM = {'subject': 'WASP-39b', 'variable': 'sulfur dioxide',
         'measurement': 'MIRI', 'study_design': 'transmission spectroscopy',
         'conditions': 'successive primary transits'}


def passage(label, quote):
    return {'label': label, 'source_id': 'a', 'study_id': '10.1234/example', 'quote': quote,
            'start_offset': 0, 'end_offset': len(quote), 'space_observation': examine({'quote': quote}, CLAIM)}


def test_space_context_and_critic_require_a_reviewed_direction_and_group_one_study():
    primary = passage('S1', 'MIRI reports SO₂ in the transmission spectrum of WASP-39b.')
    other = passage('S2', 'NIRSpec reports CO₂ in the transmission spectrum of WASP-39b.')
    assert primary['space_observation'] == {
        'object': 'reported', 'quantity': 'reported', 'instrument': 'reported',
        'method': 'reported', 'conditions': 'unknown',
    }
    assert [entry['decision'] for entry in review([primary, other], None)] == [
        'insufficient_evidence', 'context_mismatch',
    ]
    links = {'evidence': [{'source_id': 'a', 'stance': 'contradicts', 'start_offset': 0,
                           'end_offset': 9, 'exclusions': []}]}
    decisions = review([primary, other], links)
    assert decisions[0]['decision'] == 'reviewed_opposition'
    assert decisions[1]['decision'] == 'context_mismatch'
    assert all(entry['reused_study'] for entry in decisions)
