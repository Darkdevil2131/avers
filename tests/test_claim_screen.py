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


@pytest.mark.parametrize('policy', ['scifact-linear-v1', study_ranker.POLICY, study_ranker.EXPANDED_POLICY])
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


def test_context_has_exact_bounded_offsets_and_does_not_cross_sources(monkeypatch):
    before = 'The translation system used multilingual embeddings.'
    quote = 'It improved the measured score.'
    after = 'Further evaluation is required.'
    text = before + ' ' + quote + ' ' + after
    citation = {'label':'S1','source_id':'one','start_offset':70,'quote':text}
    finding = {'statement':quote,'start_offset':71+len(before),'end_offset':71+len(before)+len(quote)}
    context = review.evidence_context(citation, finding)
    assert context == {'quote':text,'start_offset':70,'end_offset':70+len(text)}
    with pytest.raises(ValueError,match='cited span'):
        review.evidence_context(citation,dict(finding,statement='Invented statement'))
    long = 'x'*1700 + '. '
    extended = dict(citation, quote=long+text)
    finding = {**finding,'start_offset':70+len(long),'end_offset':70+len(long)+len(before),'statement':before}
    assert review.evidence_context(extended,finding)['quote'] == before


def test_context_policy_reaches_model_and_replay_detects_tampering(tmp_path,monkeypatch):
    monkeypatch.setenv('ARES_CLAIM_REVIEW',review.POLICY)
    monkeypatch.setenv('ARES_LEXICAL_ONLY','1')
    monkeypatch.setattr(review,'load',lambda:object())
    examined=[]
    def classify(model,premise,claim):
        examined.append(premise)
        return 'unresolved'
    monkeypatch.setattr(review,'classify',classify)
    api=client(tmp_path)
    api.app.state.engine.claim_review_policy = review.CONTEXT_POLICY
    pid=project(api)
    quote='Humidity reduced coating adhesion. The coating also lost stability during testing.'
    source(api,pid,quote)
    base='/projects/'+pid
    cid=api.post(base+'/claims',json={'statement':'Humidity reduces coating adhesion.','fingerprint':{}}).raise_for_status().json()['id']
    rid=api.post(base+'/runs',json={'question':'Humidity reduces coating adhesion.','claim_id':cid,'mode':'evidence_only'}).raise_for_status().json()['id']
    bundle=api.get(base+'/runs/'+rid+'/replay.json').raise_for_status().json()
    assert examined and all(p==quote for p in examined)
    assert 'Model context' in replay_markdown(bundle)
    missing = deepcopy(bundle)
    del missing['report']['claim_screen']['items'][0]['context']
    with pytest.raises(ValueError,match='missing its source context'):
        replay_markdown(missing)
    outside = deepcopy(bundle)
    outside['report']['claim_screen']['items'][0]['context']['end_offset'] += 1
    with pytest.raises(ValueError,match='invalid source context'):
        replay_markdown(outside)
    bundle['report']['claim_screen']['items'][0]['context']['quote']='Invented context.'
    with pytest.raises(ValueError,match='invalid source context'):
        replay_markdown(bundle)


def test_context_cannot_bypass_selected_sentence_topic_gate(monkeypatch):
    quote = 'Humidity reduces coating adhesion and stability. Sample preparation took several hours.'
    sentence = 'Sample preparation took several hours.'
    citation = {'label':'S1','source_id':'one','start_offset':0,'quote':quote}
    finding = {'citation':'S1','source_id':'one','start_offset':quote.index(sentence),
               'end_offset':len(quote),'statement':sentence}
    monkeypatch.setitem(review.SELECTORS, 'test-selector', (lambda *args:[finding], None))
    monkeypatch.setattr(review,'load',lambda:pytest.fail('context bypassed topic gate'))
    result = review.screen([citation], 'Humidity reduces coating adhesion and stability.',
                           selector_policy='test-selector', policy=review.CONTEXT_POLICY)
    assert result['attempted'] == 0 and result['limited_overlap'] == 1
    assert result['items'][0]['context']['quote'] == quote
    assert result['items'][0]['signal'] == 'unresolved'


def test_deployed_configuration_rejects_regressing_context_policy(tmp_path, monkeypatch):
    monkeypatch.setenv('ARES_CLAIM_REVIEW', review.CONTEXT_POLICY)
    with pytest.raises(ValueError, match='Unknown ARES_CLAIM_REVIEW'):
        client(tmp_path)


@pytest.mark.parametrize('metadata,reason', [
    ({'abstract_ranges': [[10, 26]]}, 'abstract_review_required'),
    ({'origin': 'crossref_abstract'}, 'abstract_review_required'),
    ({'origin': 'user_pdf'}, 'pdf_layout_review_required'),
    ({'pdf_pages': [{'method': 'text_layer'}, {'method': 'ocr'}]}, 'pdf_layout_review_required'),
    ({'pdf_pages': [{'method': 'unverified_text'}]}, 'pdf_layout_review_required'),
])
def test_unverified_premise_never_reaches_model(monkeypatch, metadata, reason):
    # Software fixture. The selected sentence is outside the abstract.
    prefix = 'Abstract fixture. '
    claim = 'Fixture coating adhesion differs across test samples.'
    citation = dict(label='S1', source_id='source', quote=prefix + claim, start_offset=10, **metadata)
    finding = dict(citation='S1', source_id='source', statement=claim,
                   start_offset=10+len(prefix), end_offset=10+len(prefix+claim))
    monkeypatch.setitem(review.SELECTORS, 'fixture', (lambda *args: [finding], None))
    monkeypatch.setattr(review, 'load', lambda: pytest.fail('unverified premise reached model'))
    result = review.screen([citation], claim, selector_policy='fixture', policy=review.CONTEXT_POLICY)
    assert result['attempted'] == 0
    assert result['items'][0]['reason'] == reason
    assert result['items'][0]['signal'] == 'unresolved'
