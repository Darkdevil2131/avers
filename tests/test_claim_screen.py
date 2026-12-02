from copy import deepcopy
from types import SimpleNamespace

import numpy as np
import pytest

from ares import claim_review as review, study_ranker
from ares.replay import replay_markdown
from test_research import client, project, source


def test_offered_premise_precedes_claim_and_long_inputs_abstain():
    calls = []
    def encode(premise, claim):
        calls.append((premise, claim))
        return SimpleNamespace(ids=[1] * len(premise), attention_mask=[1] * len(premise), type_ids=[0]*len(premise))
    session = SimpleNamespace(get_inputs=lambda:[SimpleNamespace(name='input_ids')],
                              run=lambda *args:[np.array([[6, 0, 0]])])
    model = SimpleNamespace(encode=encode), session
    assert review.classify(model, 'Source sentence.', 'Claim.') == 'possible_opposition'
    assert calls == [('Source sentence.', 'Claim.')]
    assert review.classify(model, 'x' * (review.MAX_TOKENS+1), 'Claim.') is None
    session.run = lambda *args: [np.array([[.1, .2, 0]])]
    assert review.classify(model, 'Source.', 'Claim.') == 'unresolved'


@pytest.mark.parametrize('policy', ['scifact-linear-v1', study_ranker.POLICY])
def test_claim_workflow_preserves_human_assessment_and_integrity(tmp_path,monkeypatch,policy):
    monkeypatch.setenv('ARES_FINDING_SELECTOR',policy)
    monkeypatch.setenv('ARES_CLAIM_REVIEW',review.POLICY)
    monkeypatch.setenv('ARES_LEXICAL_ONLY','1')
    monkeypatch.setattr(review,'load',lambda:object())
    monkeypatch.setattr(review,'classify',lambda model,premise,claim:'possible_opposition')
    api = client(tmp_path)
    pid = project(api)
    quote = 'Coating adhesion decreased after prolonged humidity exposure.'
    source(api,pid,quote)
    base = '/projects/'+pid
    cid = api.post(base+'/claims',json={'statement':'Humidity improves coating adhesion.', 'fingerprint':{}}).raise_for_status().json()['id']
    def run(**kwargs):
        body = dict(question='How does humidity affect coating adhesion?', mode='evidence_only', **kwargs)
        rid = api.post(base+'/runs',json=body).raise_for_status().json()['id']
        return base+'/runs/'+rid
    assert 'claim_screen' not in api.get(run()+'/report').json()
    path = run(claim_id=cid)
    report = api.get(path+'/report').raise_for_status().json()
    assert report['claim_screen']['selector'] == policy
    item, = report['claim_screen']['items']
    assert item['statement'] == quote and item['signal'] == 'possible_opposition'
    assert report['assessment'] == 'inconclusive'
    bundle = api.get(path+'/replay.json').raise_for_status().json()
    assert 'Automated claim screening' in replay_markdown(bundle)
    corrupt = deepcopy(bundle)
    corrupt['report']['claim_screen']['items'][0]['start_offset'] += 1
    with pytest.raises(ValueError, match='invalid evidence span'):
        replay_markdown(corrupt)
    assert api.get(path+'/report',headers={'Authorization':'Bearer '+'b'*40}).status_code == 404
    def missing():
        raise review.ModelUnavailable()
    monkeypatch.setattr(review,'load',missing)
    result = api.get(run(claim_id=cid)+'/report').raise_for_status().json()
    assert result['claim_screen']['status'] == 'model_unavailable'
    assert result['assessment'] == 'inconclusive'


def test_budget_and_metadata_do_not_reach_model(monkeypatch):
    c = {'source_id':'one','label':'S1','start_offset':0,'quote':'Coating adhesion decreased with humidity.'}
    monkeypatch.setattr(review,'load',lambda:pytest.fail('model loaded'))
    assert review.screen([dict(c, origin='crossref_metadata')], 'Coating adhesion')['status'] == 'no_candidates'
    assert review.screen([c], 'Coating adhesion',lambda:True)['status'] == 'budget_exhausted'


def test_topic_gate_keeps_source_order_and_skips_inapplicable_inference(monkeypatch):
    claim = 'Humidity reduces coating adhesion and film stability.'
    assert not review.topical_overlap('This coating contained substantially less solvent.', claim)
    quote = 'This coating contained substantially less solvent.'
    row = {'source_id':'one','label':'S1','start_offset':0,'title':'Film study','quote':quote}
    monkeypatch.setattr(review,'load',lambda:pytest.fail('unrelated claim reached the model'))
    result = review.screen([row], claim)
    assert result['status'] == 'completed' and result['attempted'] == 0 and result['limited_overlap'] == 1
    assert result['items'][0]['signal'] == 'unresolved'
