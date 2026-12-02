"""Boundary tests with mocked inference, not scientific/model accuracy tests."""
import json
from types import SimpleNamespace
import pytest
from ares import local_reasoner as reasoner

QUOTE='The measured coating adhesion decreased.'


def invoke(tmp_path,monkeypatch,payload,citations):
    model=tmp_path/'fixture.gguf';model.write_text('Never loaded')
    monkeypatch.setenv('ARES_REASONER_MODEL',str(model))
    monkeypatch.setattr(reasoner.subprocess,'run',lambda *a,**k:SimpleNamespace(returncode=0,stdout=json.dumps(payload)))
    return reasoner.suggest('Coating adhesion',citations)


def proposal(label='S1',quote=QUOTE,answer=QUOTE):
    return {'model_sha256':'fixture','proposal':{'answer':answer,'hypothesis':'Adhesion may decrease.',
        'mechanism':'Requires review','falsification':'Controlled comparison','citation':label,
        'quote':quote,'limitations':['Synthetic fixture']}}


def citation(label='S1',quote=QUOTE,origin='user_supplied'):
    return {'label':label,'source_id':label,'quote':quote,'origin':origin}


@pytest.mark.parametrize('payload',[None,[],42,'text',{'proposal':None},{'proposal':[]}])
def test_invalid_envelopes_and_proposals_are_rejected(tmp_path,monkeypatch,payload):
    result=invoke(tmp_path,monkeypatch,payload,[citation()])
    assert result['status']=='rejected'
    assert result['proposals']==[]


@pytest.mark.parametrize('excluded',[False,True])
def test_unseen_or_metadata_citation_cannot_ground_proposal(tmp_path,monkeypatch,excluded):
    citations=[citation('S1'),citation('S2'),citation('S3'),citation('S4',origin='europepmc_metadata' if excluded else 'user_supplied')]
    result=invoke(tmp_path,monkeypatch,proposal('S4'),citations)
    assert result['status']=='rejected'
    assert 'supplied to the model' in result['reason']


def test_quote_outside_sent_excerpt_is_rejected(tmp_path,monkeypatch):
    result=invoke(tmp_path,monkeypatch,proposal(),[citation(quote='x'*900+QUOTE)])
    assert result['status']=='rejected'


def test_answer_outside_sent_excerpt_is_not_published(tmp_path,monkeypatch):
    unseen='A different observation outside the model context.'
    result=invoke(tmp_path,monkeypatch,proposal(answer=unseen),[citation(quote=QUOTE+'x'*900+unseen)])
    assert result['status']=='completed'
    assert result['answer'] is None


def test_supplied_exact_quote_remains_candidate_only(tmp_path,monkeypatch):
    result=invoke(tmp_path,monkeypatch,proposal(),[citation()])
    assert result['status']=='completed'
    assert result['answer']==QUOTE
    assert result['scientific_validity']=='unvalidated'


def test_correction_attempt_uses_fixed_flag_and_bounded_timeout(tmp_path, monkeypatch):
    model = tmp_path/'fixture.gguf'; model.write_text('Never loaded')
    monkeypatch.setenv('ARES_REASONER_MODEL', str(model))
    captured = {}
    def fake_run(*args, **kwargs):
        captured.update(kwargs)
        return SimpleNamespace(returncode=0, stdout=json.dumps(proposal()))
    monkeypatch.setattr(reasoner.subprocess, 'run', fake_run)
    result = reasoner.suggest('Coating adhesion', [citation()], retry_opposition=True, timeout_seconds=7)
    sent = json.loads(captured['input'])
    assert result['status'] == 'completed'
    assert sent['retry_opposition'] is True
    assert set(sent) == {'question', 'evidence', 'retry_opposition'}
    assert captured['timeout'] == 7


def test_model_selected_source_id_round_trips_to_original_offsets(tmp_path, monkeypatch):
    monkeypatch.setenv('ARES_PROPOSAL_GROUNDING', 'sentence-id-v1')
    payload = proposal()
    data = payload['proposal']
    del data['quote'], data['citation']
    data['evidence_id'] = 'S1.1'
    result = invoke(tmp_path, monkeypatch, payload, [dict(citation(), start_offset=85)])
    item, = result['proposals']
    assert item['basis_quote'] == QUOTE and item['start_offset'] == 85
    assert item['end_offset'] == 85 + len(QUOTE) and result['grounding_policy'] == 'sentence-id-v1'
    data['evidence_id'] = 'S5.9'
    assert invoke(tmp_path, monkeypatch, payload, [dict(citation(), start_offset=85)])['status'] == 'rejected'
    data['evidence_id'] = 'NONE'
    abstained = invoke(tmp_path, monkeypatch, payload, [dict(citation(), start_offset=85)])
    assert abstained['status'] == 'abstained' and not abstained['proposals']


def test_source_spans_never_offer_metadata_or_a_cutoff_fragment():
    cites = [dict(citation(origin='europepmc_metadata'), start_offset=0),
             dict(citation('S2', 'x'*290 + '. ' + 'y'*610 + '.'), start_offset=7)]
    spans = reasoner.evidence_spans(cites)
    assert list(spans) == ['S2.1']
    assert spans['S2.1']['text'] == 'x'*290 + '.'


def test_replay_detects_changed_model_selected_span():
    from ares.replay import FORMAT, replay_markdown
    import hashlib
    quote = QUOTE
    digest = hashlib.sha256(quote.encode()).hexdigest()
    cites = [dict(citation(), start_offset=0, end_offset=len(quote), digest=digest)]
    hypothesis = {'evidence_id':'S1.1','citation':'S1','source_id':'S1','basis_quote':quote,
                  'start_offset':0,'end_offset':len(quote),'statement':'Test the coating again.'}
    bundle = {'format':FORMAT,'sources':{'S1':{'text':quote,'digest':digest}},'saved_markdown':'Source report',
              'report':{'citations':cites,'hypotheses':[hypothesis]}}
    assert 'Model-selected sentence S1.1' in replay_markdown(bundle)
    hypothesis['start_offset'] = 1
    with pytest.raises(ValueError, match='selected evidence span'):
        replay_markdown(bundle)
