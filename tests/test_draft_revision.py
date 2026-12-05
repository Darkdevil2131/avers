from base64 import b64encode
from copy import deepcopy
from hashlib import sha256
from io import BytesIO
from subprocess import check_output

from fastapi.testclient import TestClient
from reportlab.pdfgen import canvas

from ares.draft_revision import revision_candidates
from ares.evidence import Fingerprint
from test_draft_packet import pytestmark  # Requires the installed PDF toolchain.
from test_research import KEYS, client, project

DRAFT = 'The draft claims that higher humidity always improves coating adhesion.'
QUOTE = 'The software fixture records that higher humidity reduced coating adhesion during the trial.'
EDITED = 'Does higher humidity always improve coating adhesion?'
UNCHANGED = 'This original software test paragraph remains unchanged in the proposed draft.'
LICENSE = 'https://creativecommons.org/licenses/by/4.0/'


def make_report():
    return {'run_id': 'run', 'findings': [{'citation':'S1', 'source_id':'source',
            'statement':QUOTE, 'start_offset':0, 'end_offset':len(QUOTE)}],
            'citations': [{'label':'S1', 'source_id':'source', 'digest':'e'*64, 'title':'Fixture',
                'url':'https://europepmc.org/articles/PMC123456', 'license_status':LICENSE,
                'origin':'europepmc_fulltext', 'quote':QUOTE, 'start_offset':0, 'end_offset':len(QUOTE)}]}


def test_candidates_require_current_exact_open_evidence_not_the_draft():
    report = make_report()
    assert revision_candidates(report, 'a'*64)[0]['quote'] == QUOTE
    assert revision_candidates(report, 'e'*64) == []
    assert revision_candidates(report, 'a'*64, 'pmc123456') == []
    for key, value in [('origin', 'user_supplied'), ('license_status', 'unknown'),
                       ('url', 'https://untrusted.example/'), ('quote', 'Unverified')]:
        altered = deepcopy(report)
        altered['citations'][0][key] = value
        assert revision_candidates(altered, 'a'*64) == []
    for changed in ({'outdated_sources':['source']}, {'review_links_changed':True}):
        assert revision_candidates({**report, **changed}, 'a'*64) == []


def upload_and_queue(api, root):
    buffer = BytesIO()
    pdf = canvas.Canvas(buffer)
    pdf.drawString(35, 740, DRAFT)
    pdf.showPage()
    pdf.drawString(35, 740, UNCHANGED)
    pdf.showPage()
    pdf.save()
    raw = buffer.getvalue()
    saved = api.post(root+'/sources/pdf', params={'license_status':'Private software test fixture'},
                     content=raw, headers={'Content-Type':'application/pdf'}).raise_for_status().json()
    source = root + '/sources/' + saved['id']
    snapshot = api.get(source+'/draft-excerpts?page=1').raise_for_status().json()
    excerpt = {k:snapshot['candidates'][0][k] for k in ('page','start_offset','end_offset')}
    assert isinstance(snapshot['candidates'][0]['suggested_claim'], bool)
    excerpt['source_digest'] = snapshot['source_digest']
    excerpt['statement'] = EDITED
    second = api.get(source+'/draft-excerpts?page=2').raise_for_status().json()['candidates'][0]
    unresolved = {k: second[k] for k in ('page','start_offset','end_offset')}
    unresolved['source_digest'] = snapshot['source_digest']
    entry = api.post(source+'/draft-batch', json={'excerpts':[excerpt, unresolved]}).raise_for_status().json()['runs'][0]
    return raw, source, snapshot, entry


def test_authorized_revision_reflows_draft_and_preserves_the_original(tmp_path, monkeypatch):
    monkeypatch.setenv('ARES_LEXICAL_ONLY','1')
    monkeypatch.setenv('ARES_ORCHESTRATION','langgraph')
    api = client(tmp_path, auto=False)
    pid = project(api)
    root = '/projects/'+pid
    raw, source, snapshot, queued = upload_and_queue(api, root)
    body = {'source_digest':snapshot['source_digest'],
            'changes':[{'claim_id':queued['claim_id'], 'candidate_id':'a'*64}]}
    path = source+'/draft-revision.pdf'
    assert api.post(path, json=body).status_code == 409  # Queued is not evidence.
    with api.app.state.storage.connect() as db:
        # Isolated software fixture equivalent to a licensed provider cache entry.
        saved = api.app.state.storage.add_source(db, pid, {
            'title':'Licensed software fixture', 'url':'https://europepmc.org/article/PMC/fixture',
            'text': QUOTE, 'license_status':LICENSE, 'study_id':'independent-test-source',
            'origin':'europepmc_fulltext',
        }, 'alice')
    assert api.app.state.engine.run_once()
    assert api.app.state.engine.run_once()
    packet = api.get(source+'/draft-packet').raise_for_status().json()
    other = next(x for x in packet['items'] if x['claim_id'] != queued['claim_id'])
    body['follow_ups'] = {
        other['claim_id']: 'Measure adhesion after repeating the software fixture conditions.',
        queued['claim_id']: 'Compare two independent studies with the same measurement method.',
    }
    item = next(x for x in packet['items'] if x['claim_id'] == queued['claim_id'])
    assert item['statement'] == EDITED and item['draft_quote'] == DRAFT
    candidate = item['revision_candidates'][0]
    body['changes'][0]['candidate_id'] = candidate['id']
    outsider = TestClient(api.app, headers={'Authorization':'Bearer '+KEYS['bob']})
    assert outsider.post(path, json=body).status_code == 404
    assert api.post(path, json={**body, 'source_digest':'e'*64}).status_code == 409
    bad_follow_up = {**body, 'follow_ups': {queued['claim_id']: 'short'}}
    assert api.post(path, json=bad_follow_up).status_code == 422
    revised = api.post(path, json=body).raise_for_status()
    result = ' '.join(check_output(['pdftotext','-','-'], input=revised.content).decode().split())
    revised_body, changes = result.split('Change record', 1)
    assert QUOTE in revised_body and DRAFT not in revised_body and UNCHANGED in revised_body
    assert 'Revision SHA-256:' in revised_body
    assert '[Revision 1; assessment: inconclusive]' in revised_body
    approved, _ = changes.split('Selected claims without approved changes', 1)
    assert 'Assessment in saved run: inconclusive' in approved
    assert 'Researcher follow-up: Compare two independent studies' in approved
    assert 'Wording approval does not change the saved evidence assessment.' in approved
    assert 'Selected claims without approved changes' in changes and UNCHANGED in changes
    assert 'Researcher follow-up: Measure adhesion' in changes
    assert DRAFT in changes and candidate['digest'] in changes and candidate['url'] in changes
    assert api.get(source+'/original.pdf').raise_for_status().content == raw
    api.post(root+'/sources/'+saved['id']+'/review', json={'status':'retracted','reason':'Software test withdrawal.'}).raise_for_status()
    assert api.post(path, json=body).status_code == 409


def test_curing_table_locator_survives_review_and_approved_export(tmp_path, monkeypatch):
    from ares.replay import replay_markdown, verify_findings
    from test_curing_tables import fixture, wanted

    monkeypatch.setenv('ARES_LEXICAL_ONLY', '1')
    monkeypatch.setenv('ARES_ORCHESTRATION', 'langgraph')
    api = client(tmp_path, auto=False)
    pid = project(api)
    root = '/projects/' + pid
    claim = wanted('81.0')
    draft = BytesIO()
    pdf = canvas.Canvas(draft)
    pdf.setFont('Helvetica', 8)
    pdf.drawString(20, 740, claim.string)
    pdf.save()
    uploaded = draft.getvalue()
    source = api.post(root+'/sources/pdf', content=uploaded, headers={'Content-Type':'application/pdf'},
                      params={'license_status':'Software test fixture'}).raise_for_status().json()
    path = root + '/sources/' + source['id']
    snapshot = api.get(path+'/draft-excerpts').raise_for_status().json()
    [span] = snapshot['candidates']
    assert span['quote'] == claim.string
    selection = {key: span[key] for key in ('page','start_offset','end_offset')}
    selection.update(source_digest=snapshot['source_digest'], fingerprint={
        'units':'MPa', 'outcome':'compressive strength', 'timeframe':'28 days', 'conditions':claim['material'],
    })
    [run] = api.post(path+'/draft-batch', json={'excerpts':[selection]}).raise_for_status().json()['runs']
    _, sources = fixture()
    source_text, document = sources['source']
    # Model an already parsed provider cache entry using harmless software-fixture bytes.
    xml = b'<article>Archived table software fixture</article>'
    document.update(license=LICENSE, original_format='oai_pmh_jats', envelope_identity='matched',
                    original_sha256=sha256(xml).hexdigest(), original_xml_base64=b64encode(xml).decode())
    with api.app.state.storage.connect() as db:
        saved = api.app.state.storage.add_source(db, pid, {
            'title':'Pervious concrete compressive strength software fixture',
            'url':'https://pmc.ncbi.nlm.nih.gov/articles/PMC1/', 'text':source_text,
            'license_status':LICENSE, 'origin':'ncbi_oai_fulltext', 'document':document,
        }, 'alice')
    assert api.app.state.engine.run_once()
    [item] = api.get(path+'/draft-packet').raise_for_status().json()['items']
    [citation] = item['report']['citations']
    run_path = root+f'/runs/{run["run_id"]}'
    replay = api.get(run_path+'/replay.json').raise_for_status().json()
    assert verify_findings(replay)['match']
    assert citation['curing_table'] == replay['report']['citations'][0]['curing_table']
    assert citation['curing_table']['archive_sha256'] == document['original_sha256']
    archive_path = run_path+f'/sources/{saved["id"]}/original'
    assert api.get(archive_path).raise_for_status().content == xml

    def extracted(response):
        return ' '.join(check_output(['pdftotext','-','-'], input=response.raise_for_status().content).decode().split())

    combined = extracted(api.get(path+'/draft-packet.pdf'))
    [candidate] = item['revision_candidates']
    revision = extracted(api.post(path+'/draft-revision.pdf', json={
        'source_digest':snapshot['source_digest'],
        'changes':[{'claim_id':item['claim_id'], 'candidate_id':candidate['id']}],
    }))
    markdown = api.get(run_path+'/report.md').raise_for_status().text
    for exported in (combined, revision, markdown, replay_markdown(replay)):
        assert 'Table 3 (results): PC_FPP_0.5%, logical row 4.' in exported
        assert '28 days: 80.0 MPa, column 2.' in exported and '90 days: 81.0 MPa, column 3.' in exported
        assert document['original_sha256'] in exported
    assert 'Wording approval does not change the saved evidence assessment.' in revision
    assert api.get(path+'/original.pdf').raise_for_status().content == uploaded


def test_draft_context_cannot_turn_another_copy_of_the_same_study_into_support(tmp_path, monkeypatch):
    monkeypatch.setenv('ARES_LEXICAL_ONLY', '1')
    api = client(tmp_path, auto=False)
    root = '/projects/' + project(api)
    identity = '10.1234/draft-case'
    buffer = BytesIO()
    pdf = canvas.Canvas(buffer)
    pdf.drawString(35, 740, DRAFT)
    pdf.save()
    result = api.post(root+'/sources/pdf', params={'license_status':'Test', 'study_id':identity},
                      content=buffer.getvalue(), headers={'Content-Type':'application/pdf'}).raise_for_status().json()
    source = root+'/sources/'+result['id']
    preview = api.get(source+'/draft-excerpts').raise_for_status().json()
    excerpt = {k:preview['candidates'][0][k] for k in ('page', 'start_offset', 'end_offset')}
    fingerprint = dict.fromkeys(Fingerprint.model_fields, 'reviewed test value')
    body = {'excerpts': [{**excerpt, 'source_digest':preview['source_digest'], 'fingerprint':fingerprint}]}
    batch = api.post(source+'/draft-batch', json=body).raise_for_status().json()
    assert api.post(source+'/draft-batch', json=body).raise_for_status().json()['jobs_created'] == 0

    alternate = api.post(root+'/sources', json={
        'url':'https://doi.org/'+identity, 'text':QUOTE, 'license_status':'Test',
    }).raise_for_status().json()
    entry = batch['runs'][0]
    result = api.post(f"{root}/claims/{entry['claim_id']}/evidence", json={
        'source_id':alternate['id'], 'start_offset':0, 'end_offset':len(QUOTE),
        'stance':'supports', 'fingerprint':fingerprint, 'rationale':'Candidate alternate version of this draft.',
    }).raise_for_status().json()
    assert result['assessment'] != 'supported'
    assert api.app.state.engine.run_once()
    report = api.get(f"{root}/runs/{entry['run_id']}/report").raise_for_status().json()
    assert report['assessment'] == 'inconclusive'
    evidence = report['reviewed_claim']['evidence']
    assert 'draft-not-independent' in next(item for item in evidence if item['source_id'] == alternate['id'])['exclusions']



def test_screen_draft_citation_exposes_missing_context_without_inferring_disagreement():
    from ares.draft_review import screen_draft_citation

    citation = {'title': 'Observation of WASP–107b', 'quote': 'NIRSpec recorded a transit spectrum.'}
    fingerprint = {'subject': 'WASP-107b', 'measurement': 'NIRSpec',
                   'study_design': 'transmission spectroscopy', 'conditions': 'primary transit'}
    assert screen_draft_citation(citation, fingerprint) == {
        'subject': 'present', 'measurement': 'present',
        'study_design': 'unconfirmed', 'conditions': 'unconfirmed',
    }
    assert screen_draft_citation({**citation, 'title': 'Observation of WASP–107b2'}, fingerprint)[
        'subject'] == 'unconfirmed'


def test_recovered_text_keeps_exact_span_through_queue_and_review(tmp_path):
    api = client(tmp_path, auto=False)
    root = '/projects/' + project(api)
    raw, source, snapshot, _ = upload_and_queue(api, root)
    page = snapshot['page_snapshot']
    quote = page['text'][4:24]
    selection = {'page': 1, 'start_offset': page['start'] + 4, 'end_offset': page['start'] + 24,
                 'source_digest': snapshot['source_digest'], 'statement': EDITED}
    body = {'excerpts': [selection]}
    assert api.post(source + '/draft-batch', json=body).status_code == 422
    selection['recovered'] = True
    outsider = TestClient(api.app, headers={'Authorization': 'Bearer ' + KEYS['bob']})
    assert outsider.post(source + '/draft-batch', json=body).status_code == 404
    assert api.post(source + '/draft-batch', json={'excerpts': [{**selection, 'page': 2}]}).status_code == 422
    assert api.post(source + '/draft-batch', json={
        'excerpts': [{**selection, 'source_digest': 'a' * 64}],
    }).status_code == 409
    entry = api.post(source + '/draft-batch', json=body).raise_for_status().json()['runs'][0]
    packet = api.get(source + '/draft-packet').raise_for_status().json()
    item = next(item for item in packet['items'] if item['claim_id'] == entry['claim_id'])
    assert item['draft_quote'] == quote and item['statement'] == EDITED
    assert packet['coverage']['pages'][0]['selected_outside_offered'] == 1
    assert api.get(source + '/original.pdf').raise_for_status().content == raw


def test_space_worker_saves_contextual_observation_and_critic_in_both_orchestrators(tmp_path, monkeypatch):
    monkeypatch.setenv('ARES_LEXICAL_ONLY', '1')
    observation = 'MIRI detected SO2 in a transmission spectrum of WASP-39b during a primary transit.'
    context = {'subject': 'WASP-39b', 'variable': 'sulfur dioxide', 'measurement': 'MIRI',
               'study_design': 'transmission spectroscopy', 'conditions': 'primary transit'}
    for orchestration in ('legacy', 'langgraph'):
        monkeypatch.setenv('ARES_ORCHESTRATION', orchestration)
        api = client(tmp_path / orchestration, auto=False)
        pid = project(api)
        root = '/projects/' + pid
        _, source, snapshot, _ = upload_and_queue(api, root)
        candidate = snapshot['candidates'][0]
        run = api.post(source + '/draft-batch', json={'excerpts': [{
            'page': 1, 'start_offset': candidate['start_offset'], 'end_offset': candidate['end_offset'],
            'source_digest': snapshot['source_digest'], 'statement': observation, 'fingerprint': context,
        }]}).raise_for_status().json()['runs'][0]
        with api.app.state.storage.connect() as db:
            api.app.state.storage.add_source(db, pid, {
                'title': 'WASP-39b synthetic observation', 'text': observation,
                'url': 'https://europepmc.org/articles/PMC123456', 'license_status': LICENSE,
                'origin': 'europepmc_fulltext', 'study_id': '10.1234/synthetic-observation',
            }, 'alice')
        while api.app.state.engine.run_once():
            pass
        report = api.get(f"{root}/runs/{run['run_id']}/report").raise_for_status().json()
        assert report['findings'][0]['method'] == 'space-observation-context-v1'
        assert report['findings'][0]['statement'] == observation
        assert report['critique']['space_observation_review'][0]['decision'] == 'insufficient_evidence'
        assert report['assessment'] == 'inconclusive'


def test_exact_wasp_alias_matches_spaced_planet_but_not_other_targets_or_fields():
    from ares.draft_review import screen_draft_citation

    fingerprint = {"subject": "WASP-39b", "measurement": "NIRSpec"}
    cases = [
        ("WASP-39 b", "NIRSpec spectrum", "present"),
        ("Other title", "We observed WASP 39 B with NIRSpec.", "present"),
        ("WASP-39c", "NIRSpec spectrum", "unconfirmed"),
        ("WASP-139 b", "NIRSpec spectrum", "unconfirmed"),
        ("WASP-39", "NIRSpec spectrum", "unconfirmed"),
        ("WASP-39", "b is the initial of a test token. NIRSpec.", "unconfirmed"),
        ("WASP-39 brown dwarf", "NIRSpec spectrum", "unconfirmed"),
    ]
    for title, quote, expected in cases:
        assert screen_draft_citation({"title": title, "quote": quote}, fingerprint) == {
            "subject": expected, "measurement": "present"}
    assert screen_draft_citation({"title": "WASP-39b", "quote": "NIRSpec"},
                               {"subject": "WASP-39 b"})["subject"] == "present"
    assert screen_draft_citation({"title": "GJ 1214 b", "quote": "reviewed"},
                               {"subject": "GJ 1214 b"})["subject"] == "present"


def test_wasp_draft_search_requires_consent_and_does_not_send_private_context(tmp_path, monkeypatch):
    monkeypatch.setenv("ARES_LEXICAL_ONLY", "1")
    monkeypatch.setenv("ARES_ORCHESTRATION", "langgraph")
    crossref_questions = []

    def lookup_abstracts(question):
        crossref_questions.append(question)
        return []

    monkeypatch.setattr("ares.research.search_abstracts", lookup_abstracts)

    class Recorder:
        def __init__(self):
            self.queries = []

        def search(self, query):
            self.queries.append(query)
            return []

        def fulltext(self, _pmcid):
            raise AssertionError("No document was returned by the software fixture")

    provider = Recorder()
    api = client(tmp_path, auto=False, provider=provider)
    pid = project(api)
    root = "/projects/" + pid
    _, path, snapshot, _ = upload_and_queue(api, root)
    # Drain the two local jobs from the upload helper before the new probes.
    assert api.app.state.engine.run_once() and api.app.state.engine.run_once()
    question = "Did JWST detect carbon dioxide in the atmosphere of WASP-39b?"
    with api.app.state.engine.database.connect() as db:
        api.app.state.engine.database.add_source(db, pid, {
            "url": "https://example.org/software-only",
            "title": "Software fixture: WASP-39b",
            "text": "JWST detected carbon dioxide in the atmosphere of WASP-39b during a primary transit.",
            "license_status": "Software fixture",
        }, "alice")
    excerpt = snapshot["candidates"][0]
    pick = {key: excerpt[key] for key in ("page", "start_offset", "end_offset")}
    pick.update(source_digest=snapshot["source_digest"], statement=question,
                fingerprint={"subject": "WASP-39b", "conditions": "PRIVATE_CONTEXT_DO_NOT_SHARE"})
    for external in (False, True):
        run = api.post(path + "/draft-batch", json={"excerpts": [pick], "external": external}).raise_for_status().json()["runs"][0]
        assert api.app.state.engine.run_once()
        saved = api.get(root + "/runs/" + run["run_id"] + "/report").raise_for_status().json()
        assert saved["assessment"] == "inconclusive"
        if not external:
            assert provider.queries == crossref_questions == []
        else:
            assert crossref_questions == [question]
            assert len(provider.queries) == 2 and provider.queries[0] == question
            assert provider.queries[1].startswith('("WASP-39b" OR "WASP-39 b") AND ("CO2" OR "carbon dioxide")')
            assert all("PRIVATE_CONTEXT" not in q and DRAFT not in q for q in provider.queries)
            assert saved["collection"]["queries"][1]["strategy"] == "counterevidence"


def test_opt_in_measurement_uses_exact_authenticated_batch_route(tmp_path, monkeypatch):
    monkeypatch.setenv('ARES_LEXICAL_ONLY', '1')
    api = client(tmp_path, auto=False)
    root = '/projects/' + project(api)
    buffer = BytesIO()
    pdf = canvas.Canvas(buffer)
    quote = 'Test group A: 2.5 MPa.'
    pdf.drawString(35, 740, quote)
    pdf.save()
    raw = buffer.getvalue()
    saved = api.post(root + '/sources/pdf', params={'license_status': 'Synthetic software fixture'},
                     content=raw, headers={'Content-Type': 'application/pdf'}).raise_for_status().json()
    path = root + '/sources/' + saved['id']
    assert api.get(path + '/draft-excerpts').raise_for_status().json()['candidates'] == []
    preview = api.get(path + '/draft-excerpts?quantitative=true').raise_for_status().json()
    [candidate] = preview['candidates']
    excerpt = {key: candidate[key] for key in ('page', 'start_offset', 'end_offset')}
    excerpt.update(source_digest=preview['source_digest'], statement='What strength was measured for software group A?')
    outsider = TestClient(api.app, headers={'Authorization': 'Bearer ' + KEYS['bob']})
    assert outsider.post(path + '/draft-batch', json={'excerpts': [excerpt]}).status_code == 404
    truncated = {**excerpt, 'end_offset': excerpt['end_offset'] - 1}
    assert api.post(path + '/draft-batch', json={'excerpts': [truncated]}).status_code == 422
    api.post(path + '/draft-batch', json={'excerpts': [excerpt]}).raise_for_status()
    [item] = api.get(path + '/draft-packet').raise_for_status().json()['items']
    assert item['draft_quote'] == quote and item['statement'] == excerpt['statement']
    assert api.get(path + '/original.pdf').raise_for_status().content == raw

def test_full_pet_veneer_subject_accepts_published_title_order_without_fuzzy_matches():
    from ares.draft_review import screen_draft_citation

    # Actual headings from PMC10006951 and PMC11547433.
    paper = "Optimization of Compression and Flexural Properties of Masonry Veneers with Recycled PET-1"
    other = ("Assessing the Impact of Shredded Polyethylene Terephthalate (PET) Post-Consumer "
             "Plastic as a Partial Replacement for Coarse Aggregates in Unreinforced Concrete")
    for subject in ("PET masonry veneer", "recycled PET masonry veneers"):
        fingerprint = {"subject": subject, "measurement": "four point"}
        assert screen_draft_citation({"title": paper, "quote": "Published measurement"}, fingerprint) == {
            "subject": "present", "measurement": "unconfirmed",
        }
        for title, quote in ((other, "Compressive strength of unreinforced concrete"),
                             ("Masonry Veneers with Recycled", "PET"), ("Masonry Veneers with Recycled HDPE", "")):
            assert screen_draft_citation({"title": title, "quote": quote}, fingerprint)["subject"] == "unconfirmed"
