"""Reproduce the selected-excerpt WASP-39b review on a disposable ARES stack."""
import argparse
import hashlib
from io import BytesIO
import json
import os
from pathlib import Path
import subprocess
import time
from uuid import uuid4

import httpx
from reportlab.pdfgen import canvas

from ares.database import Database
from ares.documents import parse_pmc_record
from ares.postgres import PRINCIPAL
from ares.providers import EuropePMC

PMCID = 'PMC9946830'
DOI = '10.1038/s41586-022-05269-w'
DRAFT_TITLE = 'WASP-39b observing note for ARES review'
DETECTION = 'JWST observations detected carbon dioxide in the atmosphere of WASP-39b.'
VARIABILITY = 'The carbon dioxide absorption of WASP-39b changes measurably between successive transits.'
CONTEXT = 'This case concerns transmission spectroscopy of a transiting gas giant.'
SUPPORT = 'show the detection of carbon dioxide in the atmosphere of the gas giant exoplanet WASP-39b.'
NEXT_OBSERVATION = (
    'Compare repeat JWST NIRSpec transit spectra around 4.3 micrometres reduced with the same pipeline. '
    'Report uncertainty on each band depth and check instrument systematics before attributing a difference.'
)
FINGERPRINT = {
    'subject': 'WASP-39b', 'variable': 'carbon dioxide absorption', 'units': 'detection presence',
    'population_or_material': 'WASP-39b atmosphere', 'conditions': 'primary transit',
    'study_design': 'transmission spectroscopy', 'outcome': 'carbon dioxide detected',
    'measurement': 'JWST NIRSpec transit spectrum', 'timeframe': 'JWST Early Release Science observation',
}


def draft_pdf():
    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, invariant=True)
    pdf.setTitle(DRAFT_TITLE)
    for page in ((DETECTION,), (VARIABILITY, CONTEXT)):
        for index, line in enumerate(page):
            pdf.drawString(30, 740 - 24 * index, line)
        pdf.showPage()
    pdf.save()
    return buffer.getvalue()


def request(api, method, path, **kwargs):
    return api.request(method, path, **kwargs).raise_for_status()


def wait_for_report(api, project, run, *, timeout=150):
    path = f'{project}/runs/{run}'
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        status = request(api, 'GET', path).json()['status']
        if status == 'completed':
            return request(api, 'GET', path + '/report').json()
        if status in {'failed', 'cancelled'}:
            raise RuntimeError(f'Run {run} ended as {status}')
        time.sleep(1)
    raise TimeoutError(f'Run {run} did not complete')


def text_of(pdf):
    return ' '.join(subprocess.check_output(['pdftotext', '-', '-'], input=pdf).decode().split())


def run_case(api, outsider, database, user, source, output):
    project_name = f'WASP-39b draft review {uuid4().hex[:8]}'
    project_id = request(api, 'POST', '/projects', json={'name': project_name}).json()['id']
    project = f'/projects/{project_id}'
    original = draft_pdf()
    upload = request(api, 'POST', project + '/sources/pdf', content=original,
                     headers={'Content-Type': 'application/pdf'},
                     params={'title': DRAFT_TITLE, 'license_status': 'CC0 case note authored for this run'})
    draft_id = upload.json()['id']
    draft = f'{project}/sources/{draft_id}'
    assert upload.json()['page_count'] == 2

    # Trusted operator import through the same storage method as the worker.
    # Seed only the published evidence corpus. The worker performs actual retrieval.
    principal = PRINCIPAL.set(user)
    try:
        with database.connect() as db:
            database.authorize(db, project_id, user, write=True)
            saved = database.add_source(db, project_id, source, user)
    finally:
        PRINCIPAL.reset(principal)

    preview = request(api, 'GET', draft + '/draft-excerpts').json()
    candidates = {entry['quote']: entry for entry in preview['candidates']}
    assert set(candidates) == {DETECTION, VARIABILITY, CONTEXT}
    selections = []
    for quote in (DETECTION, VARIABILITY):
        entry = candidates[quote]
        selection = {key: entry[key] for key in ('page', 'start_offset', 'end_offset')}
        selection['source_digest'] = preview['source_digest']
        if quote == DETECTION:
            selection['fingerprint'] = FINGERPRINT
        selections.append(selection)
    batch = {'excerpts': selections, 'external': False}
    runs = request(api, 'POST', draft + '/draft-batch', json=batch).json()['runs']
    repeated = request(api, 'POST', draft + '/draft-batch', json=batch).json()
    assert repeated['jobs_created'] == 0
    assert {entry['run_id'] for entry in repeated['runs']} == {entry['run_id'] for entry in runs}
    detection, variability = runs
    initial = wait_for_report(api, project, detection['run_id'])
    unresolved = wait_for_report(api, project, variability['run_id'])
    assert initial['assessment'] == unresolved['assessment'] == 'inconclusive'
    initial_packet = request(api, 'GET', draft + '/draft-packet').json()
    initial_item = next(item for item in initial_packet['items'] if item['claim_id'] == detection['claim_id'])
    wording = next((c for c in initial_item['revision_candidates'] if SUPPORT in c['quote']), None)
    if wording is None:
        raise RuntimeError('Detection passage missed by candidate selection: ' +
                           json.dumps([item['quote'] for item in initial_item['revision_candidates']]))
    assert source['text'][wording['start_offset']:wording['end_offset']] == wording['quote']
    review = request(api, 'POST', f"{project}/claims/{detection['claim_id']}/evidence", json={
        'source_id': saved['id'], 'start_offset': wording['start_offset'],
        'end_offset': wording['end_offset'], 'stance': 'supports', 'fingerprint': FINGERPRINT,
        'rationale': 'The primary transit spectroscopy paper directly reports detection of CO2 on WASP-39b.',
    }).json()
    assert review['assessment'] == 'supported'
    reviewed_run = request(api, 'POST', project + '/runs', json={
        'question': DETECTION, 'claim_id': detection['claim_id'], 'mode': 'evidence_only', 'external': False,
    }).json()['id']
    supported = wait_for_report(api, project, reviewed_run)
    assert supported['assessment'] == 'supported'

    for report in (initial, unresolved, supported):
        path = f"{project}/runs/{report['run_id']}"
        assert report['citations']
        for citation in report['citations']:
            assert citation['source_id'] == saved['id']
            assert citation['digest'] == saved['digest']
            assert source['text'][citation['start_offset']:citation['end_offset']] == citation['quote']
        assert request(api, 'GET', path + '/replay.json').json()
        assert outsider.get(path + '/replay.json').status_code == 404
    events = request(api, 'GET', f'{project}/runs/{reviewed_run}/events').json()
    assert {'evidence_ready', 'critic', 'report'} <= {event['stage'] for event in events}

    packet = request(api, 'GET', draft + '/draft-packet').json()
    items = {item['statement']: item for item in packet['items']}
    assert items[DETECTION]['report']['assessment'] == 'supported'
    assert items[VARIABILITY]['report']['assessment'] == 'inconclusive'
    approved = next(c for c in items[DETECTION]['revision_candidates'] if SUPPORT in c['quote'])
    changes = {'source_digest': packet['source_digest'],
               'changes': [{'claim_id': detection['claim_id'], 'candidate_id': approved['id']}]}
    assert outsider.post(draft + '/draft-revision.pdf', json=changes).status_code == 404
    revised = request(api, 'POST', draft + '/draft-revision.pdf', json=changes).content
    body, record = text_of(revised).split('Change record', 1)
    assert 'Revision SHA-256:' in body and approved['quote'] in body
    assert VARIABILITY in body and CONTEXT in body and DETECTION not in body
    assert DETECTION in record and approved['url'] in record and approved['digest'] in record
    assert VARIABILITY in record and 'inconclusive' in record
    assert request(api, 'GET', draft + '/original.pdf').content == original

    evidence = request(api, 'GET', f"{project}/runs/{reviewed_run}/sources/{saved['id']}/original").content
    assert hashlib.sha256(evidence).hexdigest() == source['document']['original_sha256']
    output.mkdir(parents=True, exist_ok=True)
    (output / 'original.pdf').write_bytes(original)
    (output / 'revised.pdf').write_bytes(revised)
    (output / 'primary-source.xml').write_bytes(evidence)
    (output / 'review.pdf').write_bytes(request(api, 'GET', draft + '/draft-packet.pdf').content)
    (output / 'review.json').write_text(json.dumps({
        'case': PMCID, 'doi': DOI, 'project_id': project_id, 'project_name': project_name,
        'draft_source_id': draft_id,
        'original_sha256': hashlib.sha256(original).hexdigest(),
        'evidence_archive_sha256': source['document']['original_sha256'],
        'evidence_imported_at': saved['created_at'], 'evidence_license': source['license_status'],
        'approved_passage': approved, 'packet': packet,
        'first_candidate_is_annotated_passage': initial_item['revision_candidates'][0]['id'] == wording['id'],
        'any_candidate_is_annotated_passage': True,
        'worker_stages': [event['stage'] for event in events],
        'unresolved_case_review': {
            'reason': 'The reviewed publication describes an individual transit and the selected corpus does not '
                      'establish variation between successive transits.',
            'next_observation': NEXT_OBSERVATION,
        },
    }, indent=2) + '\n')
    print(f'PASS: supported detection, inconclusive variability, replay and PDF archives in {output}')



def check_browser(api_url, token, output, executable):
    from playwright.sync_api import expect, sync_playwright

    original = (output / 'original.pdf').read_bytes()
    record = json.loads((output / 'review.json').read_text())
    approved = record['approved_passage']
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=executable, args=['--enable-unsafe-swiftshader'])
        page = browser.new_page(accept_downloads=True, reduced_motion='reduce')
        page.goto(api_url, wait_until='domcontentloaded')
        page.get_by_label('Access token').fill(token)
        page.get_by_role('button', name='Open workspace').click()
        page.locator('.project-select').click()
        page.get_by_role('dialog').get_by_role('button', name=record['project_name']).click()
        page.get_by_role('button', name='Source library').click()
        draft = page.get_by_role('article').filter(has=page.get_by_role('heading', name=DRAFT_TITLE))
        with page.expect_download() as archive:
            draft.get_by_role('button', name='Download original PDF').click()
        assert archive.value.path().read_bytes() == original
        draft.get_by_role('button', name='Review draft claims').click()
        page.get_by_role('button', name='View or refresh combined review').click()
        packet = page.get_by_role('region', name='Combined draft review')
        expect(packet.get_by_text('Assessment: supported', exact=True)).to_be_visible()
        expect(packet.get_by_text('Assessment: inconclusive', exact=True)).to_be_visible()
        expect(packet.get_by_role('list', name='Citations').get_by_text(approved['quote'], exact=False).first).to_be_visible()
        expect(packet.get_by_role('button', name='Download proposed revised PDF')).to_have_count(0)
        reviewed_claim = packet.locator('ol > li').filter(has=page.get_by_text(DETECTION, exact=True))
        reviewed_claim.get_by_role('radio', name=approved['quote'], exact=False).check()
        with page.expect_download() as revision:
            packet.get_by_role('button', name='Download proposed revised PDF (1)').click()
        assert text_of(revision.value.path().read_bytes()) == text_of((output / 'revised.pdf').read_bytes())
        browser.close()
    print('PASS: Chromium reviewed exact evidence and downloaded both PDFs')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--api', default='http://127.0.0.1:3000')
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--oai-record', type=Path, help='Replay the original NCBI OAI record from a prior run')
    parser.add_argument('--chromium', help='Also verify the built browser UI using this Chromium executable')
    args = parser.parse_args()
    source = (parse_pmc_record(args.oai_record.read_bytes(), PMCID) if args.oai_record
              else EuropePMC().pmc_record(PMCID))
    if source['study_id'] != DOI or source['license_status'] != 'https://creativecommons.org/licenses/by/4.0/':
        raise RuntimeError('Expected primary source identity and CC BY 4.0 license')
    credentials = json.loads(os.environ['ARES_CREDENTIALS'])
    http_options = {'base_url': args.api, 'timeout': 15}
    with (httpx.Client(**http_options, headers={'Authorization': 'Bearer ' + credentials['fixture']}) as api,
          httpx.Client(**http_options, headers={'Authorization': 'Bearer ' + credentials['outsider']}) as outsider):
        run_case(api, outsider, Database(os.environ['ARES_DATABASE']), 'fixture', source, args.output)
    if args.chromium:
        check_browser(args.api, credentials['fixture'], args.output, args.chromium)


if __name__ == '__main__':
    main()
