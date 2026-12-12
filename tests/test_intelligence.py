import json
import pytest
from ares.documents import DocumentIdentityError, parse_jats
from ares.agents import extract, critique, plan
from ares.retrieval import hybrid_search, DENSE
from test_research import client, project, source, run

XML=b'''<article xmlns:xlink="http://www.w3.org/1999/xlink"><front><article-meta><article-title>Humidity experiment</article-title><permissions><license><ext-link xlink:href="https://creativecommons.org/licenses/by/4.0/"/></license></permissions></article-meta></front><body><sec><p id="p1">Humidity reduced coating stability by 20% in the controlled experiment.</p></sec></body><back><ref-list><ref><pub-id pub-id-type="pmcid">PMC123</pub-id></ref></ref-list></back></article>'''

def test_rights_gated_fulltext_and_locations():
    doc=parse_jats(XML,'PMC123')
    assert doc['origin']=='europepmc_fulltext'
    assert doc['document']['identity_status'] == 'not_reported'
    for loc in doc['document']['locations']:assert doc['text'][loc['start']:loc['end']].startswith('Humidity')
    assert doc['document']['references']==['PMC123']
    with pytest.raises(ValueError):parse_jats(XML.replace(b'https://creativecommons.org/licenses/by/4.0/',b'https://example.org/license'),'PMC123')
    with pytest.raises(Exception):parse_jats(b'<!DOCTYPE x [<!ENTITY leak SYSTEM "file:///etc/passwd">]><article>&leak;</article>','PMC1')


@pytest.mark.parametrize('identifier', ['123', 'PMC123', 'pmc123'])
def test_jats_checks_primary_article_identifier(identifier):
    item = f'<article-id pub-id-type="pmc">{identifier}</article-id>'.encode()
    raw = XML.replace(b'<article-meta>', b'<article-meta>' + item)
    doc = parse_jats(raw, 'PMC123')
    assert doc['document']['identity_status'] == 'matched'
    assert doc['document']['requested_pmcid'] == 'PMC123'
    with pytest.raises(DocumentIdentityError):
        parse_jats(raw, 'PMC124')


def test_reference_pmc_identifier_does_not_prove_article_identity():
    reference = b'<ref><article-id pub-id-type="pmc">999</article-id></ref>'
    raw = XML.replace(b'</ref-list>', reference + b'</ref-list>')
    assert parse_jats(raw, 'PMC123')['document']['identity_status'] == 'not_reported'


def test_nested_license_does_not_authorize_main_article():
    from ares.documents import UnsupportedLicense

    main_without_license = XML.replace(
        b'<permissions><license><ext-link xlink:href="https://creativecommons.org/licenses/by/4.0/"/></license></permissions>', b'')
    figure_license = (b'<fig><permissions><license><ext-link '
                      b'xlink:href="https://creativecommons.org/licenses/by/4.0/"/>'
                      b'</license></permissions></fig>')
    raw = main_without_license.replace(b'</sec>', figure_license + b'</sec>')
    with pytest.raises(UnsupportedLicense):
        parse_jats(raw, 'PMC123')


def test_subarticle_metadata_does_not_override_main_article():
    nested = (b'<sub-article><front-stub><article-id pub-id-type="doi">10.1234/other</article-id>'
              b'<article-title>Different article</article-title>'
              b'<abstract><p>Unrelated abstract must not enter this article.</p></abstract>'
              b'</front-stub></sub-article>')
    raw = XML.replace(b'</article>', nested + b'</article>')
    doc = parse_jats(raw, 'PMC123')
    assert doc['title'] == 'Humidity experiment'
    assert doc['study_id'] == 'PMC123'
    assert 'Unrelated abstract' not in doc['text']


def test_jats_standard_doctype_preserves_original_and_blocks_entities():
    import base64
    from hashlib import sha256

    declaration = (b'<!DOCTYPE article PUBLIC "-//NLM//DTD JATS (Z39.96) Journal Archiving '
                   b'and Interchange DTD with MathML3 v1.4 20241031//EN" '
                   b'"JATS-archivearticle1-4-mathml3.dtd">\n')
    raw = b'<?xml version="1.0" encoding="UTF-8"?>\n' + declaration + XML
    doc = parse_jats(raw, 'PMC123')
    assert base64.b64decode(doc['document']['original_xml_base64']) == raw
    assert doc['document']['original_sha256'] == sha256(raw).hexdigest()
    assert 'Humidity reduced' in doc['text']
    internal = declaration.replace(b'>\n', b' [<!ENTITY leak SYSTEM "file:///etc/passwd">]>\n')
    with pytest.raises(Exception):
        parse_jats(internal + XML.replace(b'Humidity experiment', b'&leak;'), 'PMC123')
    with pytest.raises(Exception):
        parse_jats(declaration.replace(b'JATS-archivearticle1-4-mathml3.dtd',
                                       b'https://example.org/evil.dtd') + XML, 'PMC123')

def test_extraction_exact_span_and_candidate_only():
    quote='  Humidity reduced the coating stability by 20%. Other words.'
    citations=[{'source_id':'s','label':'S1','quote':quote,'start_offset':0,'origin':'user_supplied','url':'fixture'}]
    result=extract(citations,'humidity coating stability')
    assert len(result)==1
    item=result[0]
    assert quote[item['start_offset']:item['end_offset']]==item['statement']
    assert item['status']=='candidate' and item['context_verified'] is False
    assert critique(result,citations)['decision']=='abstain_from_scientific_verdict'


def test_citation_markers_are_not_reported_as_measurements(monkeypatch):
    monkeypatch.setattr(DENSE, 'rerank', lambda question, values: [1.0] * len(values))
    text = ('Humidity reduced coating adhesion by 20% after 7 days [43]. '
            'Humidity increased coating wear by 5 mm [ 11, 13-15 ].')
    citations = [{'source_id': 's', 'label': 'S1', 'quote': text,
                  'start_offset': 0, 'origin': 'user_supplied', 'url': 'fixture'}]
    findings = extract(citations, 'humidity coating adhesion wear')
    assert findings[0]['measurements'] == ['20%', '7 days']
    assert findings[1]['measurements'] == ['5 mm']

def test_spider_follows_references_with_bounded_cycle_and_real_events(tmp_path):
    class Provider:
        def __init__(self):self.fetched=[]
        def search(self,q):return [dict(parse_jats(XML,'PMC1'),pmcid='PMC1',is_open_access=True)]
        def fulltext(self,p):self.fetched.append(p);return parse_jats(XML,p)
    provider=Provider();c=client(tmp_path,provider=provider);pid=project(c);rid=run(c,pid,external=True)
    assert provider.fetched==['PMC1','PMC123']
    events=c.get(f'/projects/{pid}/runs/{rid}/events').json()
    assert [e['payload']['depth'] for e in events if e['stage']=='spider_fetch']==[0,1]
    report=c.get(f'/projects/{pid}/runs/{rid}/report').json()
    assert report['findings'] and report['hypotheses']
    assert report['hypotheses'][0]['experiment_executed'] is False

def test_memory_requires_review_and_retraction_blocks_approval(tmp_path):
    c=client(tmp_path);pid=project(c);s=source(c,pid);rid=run(c,pid)
    memory=c.get(f'/projects/{pid}/memory').json()[0]
    assert memory['status']=='pending'
    snapshot = memory['content']['snapshot']
    assert snapshot['dependencies'] == [{"source_id": s["id"], "snapshot_sha256": s["digest"], "review_version": 0}]
    url = f"/projects/{pid}/memory/{memory['id']}/review"
    receipt = c.post(url, json={'status':'active','reason':'Reviewed source and report'})
    assert receipt.status_code == 200 and receipt.json()['snapshot_sha256'] == snapshot['sha256']
    assert receipt.json()['model_weights_updated'] is False
    history = c.get(f"/projects/{pid}/audit").json()
    event = next(json.loads(item['detail']) for item in history if item['action'] == 'memory_reviewed')
    assert event['snapshot'] == snapshot and event['previous_status'] == 'pending' and event['status'] == 'approved'
    c.post(f"/projects/{pid}/sources/{s['id']}/review",json={'status':'retracted','reason':'Publisher retraction notice'})
    assert c.get(f'/projects/{pid}/memory').json()[0]['stale'] is True
    assert c.post(f"/projects/{pid}/memory/{memory['id']}/review",json={'status':'active','reason':'Try to approve stale memory'}).status_code==409

def test_model_unavailable_is_visible_and_scope_is_preserved(tmp_path,monkeypatch):
    c=client(tmp_path);pid=project(c);source(c,pid);other=project(c);source(c,other,'A secret unrelated study on coating.')
    monkeypatch.setattr(DENSE,'embed',lambda _: (_ for _ in ()).throw(ValueError('offline')))
    result=c.get(f'/projects/{pid}/retrieve',params={'q':'coating'}).json()
    assert result['retrieval']['mode']=='lexical'
    assert all(p['project_id']==pid for p in result['passages'])

def test_local_reasoner_rejects_invented_citations_without_tools(tmp_path,monkeypatch):
    from ares import local_reasoner
    from types import SimpleNamespace
    model=tmp_path/'fixture.gguf';model.write_text('fixture path; never loaded')
    monkeypatch.setenv('ARES_REASONER_MODEL',str(model))
    data={'answer':'Unsupported answer','hypothesis':'A candidate','mechanism':'A mechanism','falsification':'A falsification test','citation':'INVENTED','quote':'Text not present in any source','limitations':[]}
    captured={}
    def fake_run(*args,**kwargs):
        captured.update(kwargs)
        return SimpleNamespace(returncode=0,stdout=json.dumps({'proposal':data,'model_sha256':'fixture'}))
    monkeypatch.setattr(local_reasoner.subprocess,'run',fake_run)
    monkeypatch.setenv('ARES_CREDENTIALS','secret should not enter child process')
    result=local_reasoner.suggest('Question',[{'label':'S1','source_id':'s','origin':'user_supplied','quote':'Original factual source text for the test.'}])
    assert result['status']=='rejected'
    assert 'ARES_CREDENTIALS' not in captured['env']
    assert captured['timeout']==90

def test_feedback_is_citation_scoped_and_never_updates_truth(tmp_path):
    c=client(tmp_path);pid=project(c);s=source(c,pid);rid=run(c,pid)
    route=f'/projects/{pid}/runs/{rid}/feedback'
    assert c.post(route,json={'source_id':'unknown','relevant':True}).status_code==422
    result=c.post(route,json={'source_id':s['id'],'relevant':True})
    assert result.status_code==200 and result.json()['truth_updated'] is False
    with c.app.state.storage.connect() as db:
        assert db.execute('SELECT count(*) FROM feedback').fetchone()[0]==1
    c.post(route,json={'source_id':s['id'],'relevant':False})
    with c.app.state.storage.connect() as db:
        assert db.execute('SELECT relevant FROM feedback').fetchone()[0]==0

def test_proposal_critic_rejects_observed_model_failure():
    from ares.agents import proposal_critic
    result=proposal_critic({'statement':'Coating adhesion increases with higher humidity.','basis_quote':'Coating adhesion decreased after exposure to high humidity.','mechanism':'This is not supported by the evidence.'})
    assert result['accepted_as_candidate'] is False and len(result['reasons'])==2
    assert result['scientific_validation'] is False

def test_original_xml_is_retained_with_matching_hash():
    import base64,hashlib
    doc=parse_jats(XML,'PMC123')['document']
    raw=base64.b64decode(doc['original_xml_base64'])
    assert raw==XML and hashlib.sha256(raw).hexdigest()==doc['original_sha256']

def test_bioc_requires_matching_identity_and_license():
    from ares.documents import parse_bioc
    import base64,hashlib
    data=[{'documents':[{'id':'PMC1','infons':{'license':'CC BY'},'passages':[{'offset':0,'infons':{'type':'paragraph','section_type':'RESULTS'},'text':'Coating adhesion decreased under high humidity.'}]}]}]
    raw=json.dumps(data).encode();doc=parse_bioc(raw,'PMC1')
    assert doc['text']=='Coating adhesion decreased under high humidity.'
    assert base64.b64decode(doc['document']['original_content_base64'])==raw
    with pytest.raises(ValueError):parse_bioc(raw,'PMC2')
    data[0]['documents'][0]['infons']['license']='All rights reserved'
    with pytest.raises(ValueError):parse_bioc(json.dumps(data).encode(),'PMC1')


def test_open_access_jats_table_preserves_rows_headers_and_spans():
    table = b'''<table-wrap id="t1"><label>Table 1</label><caption>Exposure results</caption>
    <table><thead><tr><th rowspan="2">Coating</th><th colspan="2">Humidity</th></tr>
    <tr><th>50%</th><th>80%</th></tr></thead>
    <tbody><tr><td>A</td><td>10</td><td><bold>20</bold></td></tr></tbody></table></table-wrap>'''
    doc = parse_jats(XML.replace(b'</sec>', table + b'</sec>'), 'PMC123')
    parsed, = doc['document']['tables']
    assert parsed['id'] == 't1' and parsed['caption'] == 'Exposure results'
    assert [len(row) for row in parsed['rows']] == [2, 2, 3]
    assert parsed['rows'][0][0]['rowspan'] == '2'
    assert parsed['rows'][0][1]['colspan'] == '2'
    assert parsed['rows'][0][0]['header']
    assert parsed['rows'][2][2]['text'] == '20'
    assert not doc['document']['tables_bounded']


def test_publisher_data_availability_pointer_is_scoped_and_traceable_in_report(tmp_path, monkeypatch):
    monkeypatch.setenv("ARES_LEXICAL_ONLY", "1")
    monkeypatch.setenv("ARES_ORCHESTRATION", "langgraph")
    fixture = XML.replace(b'<article-meta>', b'<article-meta><article-id pub-id-type="pmc">123</article-id>')
    fixture = fixture.replace(b'<back>', b'''<back>
      <notes notes-type="data-availability"><title>Data availability</title><p>
        Software fixture, JWST programme ERS 1366 (observation #4).
        <ext-link xlink:href="https://mast.stsci.edu">MAST</ext-link>
        <ext-link xlink:href="https://mast.stsci.edu.evil.example">Lookalike</ext-link>
        <ext-link xlink:href="https://mast.stsci.edu@evil.example/">Wrong host</ext-link>
      </p></notes>''')
    doc = parse_jats(fixture, "PMC123")
    [entry] = doc["document"]["data_locations"]
    assert entry["url"] == "https://mast.stsci.edu"
    assert (entry["programme"], entry["observation"], entry["paragraph"]) == ("1366", "4", 1)
    assert entry["reuse_status"] == "unverified"
    api = client(tmp_path)
    pid = project(api)
    with api.app.state.engine.database.connect() as db:
        api.app.state.engine.database.add_source(db, pid, doc, "alice")
    rid = run(api, pid)
    report = api.get(f"/projects/{pid}/runs/{rid}/report").raise_for_status().json()
    assert report["assessment"] == "inconclusive"
    [pointer] = report["citations"][0]["data_locations"]
    assert pointer == {**entry, "archived_article_sha256": doc["document"]["original_sha256"]}


def test_expanded_jwst_programme_never_borrows_other_telescope_or_observation():
    # Parser fixtures; original-paper verification is a separate development run.
    fixture = XML.replace(b'<article-meta>', b'<article-meta><article-id pub-id-type="pmc">123</article-id>')
    template = b'''<back><notes notes-type="data-availability"><p>
      %s <ext-link xlink:href="https://mast.stsci.edu">MAST</ext-link>.
      Spitzer data were collected through programmes 90 and 41 (observation #9).
      <ext-link xlink:href="https://irsa.ipac.caltech.edu">Spitzer</ext-link>.
    </p></notes>'''
    for sentence, programme in [
        (b"JWST data were collected through the General Observer programme 1234.", "1234"),
        (b"JWST observations were obtained under General Observer program 1234.", "1234"),
        (b"Hubble data were collected through the General Observer programme 1234.", None),
        (b"JWST observations were obtained under General Observer program 1234.2.", None),
        (b"JWST observations were obtained under General Observer program 1234. JWST programme 5678.", None),
    ]:
        [pointer] = parse_jats(fixture.replace(b"<back>", template % sentence), "PMC123")["document"]["data_locations"]
        assert pointer["programme"] == programme
        assert pointer["observation"] is None
        assert pointer["reuse_status"] == "unverified"
