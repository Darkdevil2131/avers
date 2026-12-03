from copy import deepcopy
from io import BytesIO
from subprocess import check_output

from fastapi.testclient import TestClient
from reportlab.pdfgen import canvas

from ares.draft_revision import revision_candidates
from test_draft_packet import pytestmark  # Requires the installed PDF toolchain.
from test_research import KEYS, client, project

DRAFT = 'The draft claims that higher humidity always improves coating adhesion.'
QUOTE = 'The software fixture records that higher humidity reduced coating adhesion during the trial.'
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
    excerpt['source_digest'] = snapshot['source_digest']
    entry = api.post(source+'/draft-batch', json={'excerpts':[excerpt]}).raise_for_status().json()['runs'][0]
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
    packet = api.get(source+'/draft-packet').raise_for_status().json()
    item = next(x for x in packet['items'] if x['claim_id'] == queued['claim_id'])
    candidate = item['revision_candidates'][0]
    body['changes'][0]['candidate_id'] = candidate['id']
    outsider = TestClient(api.app, headers={'Authorization':'Bearer '+KEYS['bob']})
    assert outsider.post(path, json=body).status_code == 404
    assert api.post(path, json={**body, 'source_digest':'e'*64}).status_code == 409
    revised = api.post(path, json=body).raise_for_status()
    result = ' '.join(check_output(['pdftotext','-','-'], input=revised.content).decode().split())
    revised_body, changes = result.split('Change record', 1)
    assert QUOTE in revised_body and DRAFT not in revised_body and UNCHANGED in revised_body
    assert DRAFT in changes and candidate['digest'] in changes and candidate['url'] in changes
    assert api.get(source+'/original.pdf').raise_for_status().content == raw
    api.post(root+'/sources/'+saved['id']+'/review', json={'status':'retracted','reason':'Software test withdrawal.'}).raise_for_status()
    assert api.post(path, json=body).status_code == 409
