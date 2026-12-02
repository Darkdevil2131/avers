import numpy as np
import pytest
from ares.retrieval import DENSE
from test_research import client, project, source


@pytest.mark.parametrize('dense', [False, True])
def test_latest_owner_correction_wins_once_and_prior_report_stays_replayable(tmp_path,monkeypatch,dense):
    monkeypatch.setenv('ARES_LEXICAL_ONLY','0' if dense else '1')
    # Fix the embeddings so this regression isolates review selection, independent of model quality.
    monkeypatch.setattr(DENSE,'load', lambda: True)
    monkeypatch.setattr(DENSE,'artifact_hash','fixture')
    monkeypatch.setattr(DENSE,'embed',lambda texts:np.array([[1.,0.] for _ in texts],dtype=np.float32))
    monkeypatch.setattr(DENSE,'rerank',lambda q,texts:[1.]*len(texts))
    api = client(tmp_path)
    pid = project(api)
    sid = source(api,pid)['id']
    root = f'/projects/{pid}/runs'
    def run():
        rid = api.post(root,json={'question':'How did humidity change coating stability?', 'mode':'evidence_only'}).raise_for_status().json()['id']
        return root+'/'+rid
    def vote(route, relevant):
        api.post(route+'/feedback',json={'source_id':sid,'relevant':relevant}).raise_for_status()
    first,second=run(),run()
    vote(first,False)
    vote(second,True)
    before = run()
    vote(first,False)
    after = run()
    def saved(route):
        report = api.get(route+'/report').raise_for_status().json()
        retrieval = report['retrieval']
        assert retrieval['mode'] == ('hybrid' if dense else 'lexical')
        assert retrieval['reviewed_feedback_used'] == 1
        entry, = retrieval['applied_feedback']
        assert entry['source_id'] == sid
        assert 'Relevance feedback applied during retrieval' in report['markdown']
        assert report['assessment'] == 'inconclusive'
        return entry
    assert saved(before)['relevant'] and saved(before)['run_id'] == second.split('/')[-1]
    assert not saved(after)['relevant'] and saved(after)['run_id'] == first.split('/')[-1]
