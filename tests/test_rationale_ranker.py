from copy import deepcopy
import json

import pytest

from ares import rationale_ranker as ranker, study_ranker
from ares.replay import verify_findings
from test_research import client, project, source


@pytest.mark.parametrize('selector', [ranker, study_ranker])
def test_ranker_is_explicit_project_scoped_and_replayable(tmp_path, monkeypatch, selector):
    monkeypatch.setenv('ARES_LEXICAL_ONLY', '1')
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
