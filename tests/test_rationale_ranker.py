from copy import deepcopy
import json
from types import SimpleNamespace

import pytest

from ares import rationale_ranker as ranker, study_ranker
from ares.replay import verify_findings
from test_research import client, project, source


@pytest.mark.parametrize('selector', [None, ranker, study_ranker,
    SimpleNamespace(POLICY=study_ranker.EXPANDED_POLICY,load_model=study_ranker.load_expanded_model)])
def test_ranker_is_explicit_project_scoped_and_replayable(tmp_path, monkeypatch, selector):
    monkeypatch.setenv('ARES_LEXICAL_ONLY', '1')
    if selector is None:
        monkeypatch.delenv('ARES_FINDING_SELECTOR', raising=False)
        selector = study_ranker
    else:
        monkeypatch.setenv('ARES_FINDING_SELECTOR', selector.POLICY)
    api = client(tmp_path)
    pid = project(api)
    quote = 'After 30 days, measured coating adhesion decreased under sustained humidity.'
    source(api, pid, quote)
    root = f'/projects/{pid}/runs'
    rid = api.post(root, json={'question': 'How does humidity affect measured coating adhesion?',
                               'mode': 'evidence_only'}).raise_for_status().json()['id']
    report = api.get(f'{root}/{rid}/report').raise_for_status().json()
    assert report['execution']['finding_selection'] == selector.POLICY
    assert report['execution']['selector_sha256'] == selector.load_model()[1]
    f = report['findings'][0]
    assert f['method'] == selector.POLICY
    assert f['statement'] == quote[f['start_offset']:f['end_offset']]
    archive = api.get(f'{root}/{rid}/replay.json').raise_for_status().json()
    monkeypatch.setenv('ARES_FINDING_SELECTOR', ranker.BASELINE)
    replay = verify_findings(archive)
    assert replay['match'] and replay['model_identity_verified']
    corrupt = deepcopy(archive)
    corrupt['report']['execution']['selector_sha256'] = '0' * 64
    assert not verify_findings(corrupt)['match']
    assert api.get(f'{root}/{rid}/report', headers={'Authorization':'Bearer '+'b'*40}).status_code == 404


def test_unknown_selector_fails_before_accepting_work(tmp_path, monkeypatch):
    monkeypatch.setenv('ARES_FINDING_SELECTOR', 'typo')
    with pytest.raises(ValueError, match='ARES_FINDING_SELECTOR'):
        client(tmp_path)


def test_metadata_unrelated_text_and_plans_do_not_become_observations():
    base = {'label':'S1', 'source_id':'paper', 'start_offset':0, 'title':'Coating research'}
    for change in [
        {'origin':'example_metadata', 'quote':'Humidity reduced coating adhesion during testing.'},
        {'quote':'We will test the coating during the planned follow-up investigation.'},
        {'quote':'A telescope recorded light emitted by the distant star.'},
    ]:
        assert ranker.extract([dict(base, **change)], 'What did the coating test show?') == []


def test_publication_workload_keeps_evidence_labels_out_of_submitted_source():
    from scripts.qasper_workload import select_cases
    passage = 'The translation model produced shorter sentences in the second corpus.'
    paper = {'title':'Machine translation across two corpora', 'abstract':'Abstract text.',
             'full_text':[{'section_name':'Results', 'paragraphs':[passage]}],
             'qas':[{'question_id':'reader-question', 'question':'How did sentence length change?',
                     'answers':[{'answer':{'evidence':[passage]}}]}]}
    cases = select_cases({'1234.5678':paper}, 1)
    assert cases[0]['gold'] == [passage] and cases[0]['source']['text'].endswith(passage)
    assert 'reader-question' not in json.dumps(cases[0]['source'])
    assert 'gold' not in cases[0]['source']


def test_expanded_training_excludes_evaluation_studies_duplicates_and_questions(monkeypatch):
    from pathlib import Path
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]/'scripts'))
    import evaluate_expanded_ranker as experiment
    corpus = {name:{'abstract':[text]} for name,text in {
        'ref':'Reference abstract', 'extra':'Additional abstract', 'copy':'Reference abstract',
        'distractor':'Evaluation distractor', 'safe':'Training abstract'}.items()}
    def claim(i,question,doc):
        return {'id':i,'claim':question,'evidence':{doc:[]} if doc else {}}
    reference=[claim(1,'Reference question','ref')]
    additional=[claim(2,'Additional question','extra')]
    training=reference+additional+[
        claim(3,'Duplicate study','copy'),claim(4,'REFERENCE QUESTION','safe'),
        claim(5,'Training question','safe'),claim(6,'Unannotated',None),
        claim(7,'Distractor question','distractor')]
    monkeypatch.setattr(experiment,'partitions',lambda:(corpus,[],[],reference,['ref','distractor']))
    monkeypatch.setattr(experiment,'additional_cases',lambda *args:(additional,['extra']))
    monkeypatch.setattr(experiment,'load_corpus',lambda *args:(training,corpus))
    _,selected,docs,_=experiment.split()
    assert [c['id'] for c in selected] == [5]
    assert docs == ['safe']


def test_fulltext_comparison_exercises_worker_and_verified_spans(monkeypatch):
    from pathlib import Path
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]/'scripts'))
    from evaluate_qasper_selection import evaluate
    monkeypatch.setenv('ARES_LEXICAL_ONLY','1')
    monkeypatch.setenv('ARES_FINDING_SELECTOR',study_ranker.EXPANDED_POLICY)
    monkeypatch.setenv('ARES_CLAIM_REVIEW','off')
    text='Humidity reduced measured coating adhesion after thirty days of exposure.'
    case={'paper_id':'software-fixture','question_id':'fixture-query','question':'How does humidity affect coating adhesion?',
          'gold':[text],'source':{'url':'https://example.org/test-paper','title':'Coating humidity study',
          'text':text,'license_status':'user-provided test fixture'}}
    result=evaluate([case])
    assert result['totals']['questions']==1
    for policy in ('default','v2','v3'):
        assert result['totals'][policy+'_spans']==1
        assert result['cases'][0]['selections'][policy][0]['end_offset']==len(text)
