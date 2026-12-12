"""Mechanical screening fixtures only. No scientific labels or accuracy claims."""
import pytest

from ares import claim_review as review


def citation(quote):
    return {'label': 'S1', 'source_id': 'one', 'start_offset': 40, 'quote': quote}


@pytest.mark.parametrize('when', [
    'at 3 and 12 days', 'at 2 days', 'at 12 hours', 'on day 20', 'on the last visit',
    'at 2.5 days', 'at 1–12 days', 'before 12 days', 'after 2 weeks',
])
def test_off_scope_or_unclear_time_never_reaches_model(monkeypatch, when):
    claim = 'Measured surface coating adhesion increased after 12 days.'
    quote = f'Measured surface coating adhesion decreased {when}.'
    monkeypatch.setattr(review, 'load', lambda: pytest.fail('unverified time point reached model'))
    result = review.screen([citation(quote)], claim)
    item, = result['items']
    assert result['attempted'] == 0
    assert item['reason'] == 'timepoint_review_required'
    assert item['statement'] == quote and item['signal'] == 'unresolved'
    assert (item['start_offset'], item['end_offset']) == (40, 40 + len(quote))


@pytest.mark.parametrize(('requested', 'observed'), [
    ('after 12 days', 'on day 12'), ('at 1 week', 'at 1.0 weeks'),
    ('at hour 6', 'after 6 hours'), ('in a 12-day test', 'after 12\u202fdays'),
    ('at 2 months', 'at 2‐month follow-up'), ('at 3 years', 'at year 3'),
])
def test_same_explicit_time_can_be_screened(monkeypatch, requested, observed):
    quote = f'Coating adhesion increased {observed}.'
    monkeypatch.setattr(review, 'load', object)
    monkeypatch.setattr(review, 'classify', lambda *args: 'unresolved')
    result = review.screen([citation(quote)], 'Coating adhesion increased ' + requested + '.')
    assert result['attempted'] == 1
    assert result['items'][0]['reason'] == 'model_prediction'


def test_adjacent_time_cannot_qualify_selection(monkeypatch):
    quote = 'Coating adhesion decreased after 3 days.'
    text = quote + ' At 12 days.'
    monkeypatch.setattr(review, 'load', lambda: pytest.fail('context rescued a wrong time point'))
    result = review.screen([citation(text)], 'Coating adhesion increased after 12 days.',
                           policy=review.CONTEXT_POLICY)
    item = next(i for i in result['items'] if i['statement'] == quote)
    assert item['context']['quote'] == text
    assert item['reason'] == 'timepoint_review_required'


def test_time_hold_is_a_failed_prediction_in_archived_run(tmp_path, monkeypatch):
    from scripts.export_release_outputs import automated_stance
    from test_research import client, project, source

    monkeypatch.setenv('ARES_CLAIM_REVIEW', review.POLICY)
    monkeypatch.setenv('ARES_LEXICAL_ONLY', '1')
    monkeypatch.setattr(review, 'load', lambda: pytest.fail('time hold reached model'))
    api = client(tmp_path)
    pid = project(api)
    source(api, pid, 'Coating adhesion decreased after 3 days of exposure.')
    root = '/projects/' + pid
    claim = 'Coating adhesion increased after 12 days of exposure.'
    cid = api.post(root + '/claims', json={'statement': claim, 'fingerprint': {}}).raise_for_status().json()['id']
    rid = api.post(root + '/runs', json={'question': claim, 'mode': 'evidence_only',
                                         'claim_id': cid}).raise_for_status().json()['id']
    path = root + '/runs/' + rid
    report = api.get(path + '/report').raise_for_status().json()
    saved = api.get(path + '/replay.json').raise_for_status().json()['report']
    assert report['claim_screen'] == saved['claim_screen']
    assert report['assessment'] == 'inconclusive'
    assert saved['claim_screen']['timepoint_policy'] == 'explicit-single-time-v1'
    item, = saved['claim_screen']['items']
    assert item['reason'] == 'timepoint_review_required'
    assert automated_stance(saved, {item['source_id']}) == (None, 'no_verified_automated_prediction')
