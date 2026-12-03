import pytest

from ares.replay import replay_markdown
from test_research import client, project, source


def test_sparse_project_backfills_within_budget_and_preserves_source_spans(tmp_path,monkeypatch):
    monkeypatch.setenv('ARES_LEXICAL_ONLY','1')
    api=client(tmp_path)
    pid=project(api)
    text='\n\n'.join(f'Experiment {i}. '+('Humidity reduced coating adhesion in this controlled experiment. '*18)
                     for i in range(12))
    saved=source(api,pid,text)
    other=project(api)
    source(api,other,'Humidity coating adhesion '*1000)
    root=f'/projects/{pid}/runs'
    def report():
        rid=api.post(root,json={'question':'How does humidity affect coating adhesion?','mode':'evidence_only'}).raise_for_status().json()['id']
        bundle=api.get(f'{root}/{rid}/replay.json').raise_for_status().json()
        replay_markdown(bundle)
        return bundle['report']
    api.app.state.engine.passage_backfill=False
    original=report()
    api.app.state.engine.passage_backfill=True
    expanded=report()
    assert len(original['citations'])==3
    assert 3 < len(expanded['citations']) <= 8
    assert expanded['retrieval']['sparse_backfill']['initial_candidates']==3
    assert expanded['retrieval']['sparse_backfill']['expanded_candidates']<=40
    assert {c['source_id'] for c in expanded['citations']}=={saved['id']}
    for c in expanded['citations']:
        assert c['quote']==text[c['start_offset']:c['end_offset']]


def test_full_candidate_pool_does_not_trigger_extra_search(tmp_path,monkeypatch):
    monkeypatch.setenv('ARES_LEXICAL_ONLY','1')
    api=client(tmp_path)
    pid=project(api)
    for i in range(10):
        source(api,pid,f'Experiment {i} measured humidity effects on coating adhesion in an independent laboratory.')
    storage=api.app.state.storage
    search=storage.search
    calls=[]
    def recorded(*args,**kwargs):
        calls.append(kwargs)
        return search(*args,**kwargs)
    monkeypatch.setattr(storage,'search',recorded)
    root=f'/projects/{pid}/runs'
    rid=api.post(root,json={'question':'Humidity and coating adhesion','mode':'evidence_only'}).raise_for_status().json()['id']
    report=api.get(f'{root}/{rid}/report').raise_for_status().json()
    assert len(calls)==1
    assert 'sparse_backfill' not in report['retrieval']
    assert len({c['source_id'] for c in report['citations']})==8


def test_invalid_backfill_configuration_is_rejected(tmp_path,monkeypatch):
    monkeypatch.setenv('ARES_PASSAGE_BACKFILL','maybe')
    with pytest.raises(ValueError,match='ARES_PASSAGE_BACKFILL'):
        client(tmp_path)
