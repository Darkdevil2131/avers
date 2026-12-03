"""Run the WASP-107b draft case in Chromium with a fresh, unseeded project."""
import argparse
from io import BytesIO
import json
import os
from pathlib import Path
from uuid import uuid4

import httpx
from playwright.sync_api import expect, sync_playwright
from reportlab.pdfgen.canvas import Canvas

from scripts.wasp39b_draft_case import text_of, wait_for_report

# Fixed before the run. The project and the search request never receive an article ID.
DETECTION = 'JWST NIRSpec detected methane in the transmission spectrum of WASP-107b.'
EDITED = 'JWST NIRSpec transmission spectrum of WASP-107b shows methane.'
VARIATION = 'Methane absorption changes between successive JWST NIRSpec transits of WASP-107b.'
MISSED = 'The planet WASP-107b is a warm Neptune.'
SKIPPED = 'The observing plan shows which visits are listed for this exercise.'
EXPECTED_PAPER = '10.1038/s41586-024-07395-z'
EXPECTED_TITLE = 'A warm Neptune’s methane reveals core mass and vigorous atmospheric mixing'
CONTEXT = {
    'subject': 'WASP-107b', 'variable': 'methane absorption', 'units': 'detection presence',
    'population_or_material': 'WASP-107b atmosphere', 'conditions': 'primary transit',
    'study_design': 'transmission spectroscopy', 'outcome': 'methane detected',
    'measurement': 'NIRSpec', 'timeframe': 'published JWST observation',
}
ANNOTATION = {DETECTION: 1, VARIATION: 2, MISSED: 2}


def create_draft():
    buffer = BytesIO()
    pdf = Canvas(buffer, invariant=True)
    for lines in ((DETECTION, SKIPPED), (VARIATION, MISSED), ()):
        for i, line in enumerate(lines):
            pdf.drawString(30, 740 - 36 * i, line)
        pdf.showPage()
    pdf.save()
    return buffer.getvalue()


def matches_expected(candidate):
    passage = candidate['quote'].lower().replace('₄', '4')
    return (candidate['title'].replace("'", '’') == EXPECTED_TITLE
            and ('we detect methane with 4.2' in passage
                 or ('transmission spectrum of wasp-107b' in passage and 'ch4 along with' in passage)))


def get(api, path):
    return api.get(path).raise_for_status().json()


def run(args, token):
    headers = {'Authorization': 'Bearer ' + token}
    original = create_draft()
    output = args.output
    output.mkdir(parents=True, exist_ok=True)
    name = 'WASP-107b draft ' + uuid4().hex[:8]
    with httpx.Client(base_url=args.api, headers=headers, timeout=15) as api, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=args.chromium)
        page = browser.new_page(accept_downloads=True, reduced_motion='reduce')
        page.goto(args.api)
        page.get_by_label('Access token').fill(token)
        page.get_by_role('button', name='Open workspace').click()
        page.locator('.project-select').click()
        page.get_by_label('New project').fill(name)
        page.get_by_role('button', name='Create project').click()
        project_id = next(p['id'] for p in get(api, '/projects') if p['name'] == name)
        root = '/projects/' + project_id
        assert get(api, root + '/sources') == []
        page.get_by_role('button', name='Add source').click()
        page.get_by_role('button', name='Upload a PDF').click()
        page.get_by_label('PDF file').set_input_files({
            'name': 'wasp107b.pdf', 'mimeType': 'application/pdf', 'buffer': original,
        })
        page.get_by_label('Title', exact=True).fill('WASP-107b observing note')
        page.get_by_label('License or permission').fill('CC0 walkthrough note')
        page.get_by_role('button', name='Upload PDF', exact=True).click()
        review = page.get_by_role('region', name='Draft claim review')
        expect(review.get_by_label('PDF page')).to_be_visible()
        source = get(api, root + '/sources')[0]
        path = root + '/sources/' + source['id']
        preview = get(api, path + '/draft-excerpts')
        suggestions = {item['quote']: item['page'] for item in preview['candidates'] if item['suggested_claim']}
        assert preview['blank_pages'] == [3]
        expect(review.get_by_text('No readable text on pages 3.', exact=False)).to_be_visible()
        for quote in (SKIPPED, DETECTION, VARIATION):
            item = review.locator('li.citation').filter(has_text=quote)
            if quote == SKIPPED:
                item.get_by_role('button', name='Skip suggestion').click()
                continue
            item.get_by_text('Edit claim or add context').click()
            if quote == DETECTION:
                item.get_by_label('Claim wording').fill(EDITED)
                for key, value in CONTEXT.items():
                    item.get_by_label(key.replace('_', ' '), exact=True).fill(value)
            else:
                item.get_by_label('subject', exact=True).fill(CONTEXT['subject'])
            item.get_by_role('checkbox', name='Add excerpt to batch').check()
        review.get_by_role('checkbox', name='Search public literature', exact=False).check()
        review.get_by_role('button', name='Queue selected claims').click()
        expect(review.get_by_text('Combined draft review', exact=True)).to_be_visible()
        queued = get(api, path + '/draft-packet')
        reports = {item['statement']: wait_for_report(api, root, item['run_id']) for item in queued['items']}
        review.get_by_role('button', name='View or refresh combined review').click()
        packet = get(api, path + '/draft-packet')
        target = next(item for item in packet['items'] if item['statement'] == EDITED)
        candidates = target['revision_candidates']
        hits = [candidate for candidate in candidates if matches_expected(candidate)]
        unrelated = reports[EDITED]['retrieval'].get('draft_exclusions', {})
        result = {
            'expected_study': EXPECTED_PAPER,
            'annotation': ANNOTATION, 'suggestions': suggestions,
            'annotated_claims_suggested': sum(suggestions.get(q) == p for q, p in ANNOTATION.items()),
            'annotated_claims_total': len(ANNOTATION), 'queued': len(queued['items']),
            'first_expected_citation': bool(reports[EDITED]['citations'] and
                                            matches_expected(reports[EDITED]['citations'][0])),
            'any_expected_citation': any(map(matches_expected, reports[EDITED]['citations'])),
            'first_expected_candidate': bool(candidates and matches_expected(candidates[0])),
            'any_expected_candidate': bool(hits), 'retrieval_exclusions': unrelated,
            'abstentions_before_review': sum(r['assessment'] == 'inconclusive' for r in reports.values()),
            'false_contradictions': sum(r['assessment'] == 'contradicted' for r in reports.values()),
            'packet': packet,
            'reports': {key: {field: report[field] for field in
                         ('citations', 'findings', 'collection', 'assessment')}
                        for key, report in reports.items()},
            'variation_next_step': ('Reduce repeated JWST NIRSpec transit visits homogeneously and compare '
                                    'methane band depths with instrumental and stellar uncertainty.'),
        }
        result_path = output / 'result.json'
        result_path.write_text(json.dumps(result, indent=2) + '\n')
        if not hits:
            raise AssertionError(f'Expected licensed passage absent. See {result_path}')
        approved = hits[0]
        evidence = next(c for c in reports[EDITED]['citations']
                        if c['digest'] == approved['digest'] and c['start_offset'] <= approved['start_offset']
                        and approved['end_offset'] <= c['end_offset'])
        assert evidence['study_id'] == EXPECTED_PAPER
        assert evidence['quote'][approved['start_offset'] - evidence['start_offset']:
                                 approved['end_offset'] - evidence['start_offset']] == approved['quote']
        api.post(f"{root}/claims/{target['claim_id']}/evidence", json={
            'source_id': evidence['source_id'], 'start_offset': approved['start_offset'],
            'end_offset': approved['end_offset'], 'fingerprint': CONTEXT, 'stance': 'supports',
            'rationale': 'The published NIRSpec transmission spectrum directly reports methane on WASP-107b.',
        }).raise_for_status()
        reviewed = api.post(root + '/runs', json={
            'claim_id': target['claim_id'], 'question': EDITED, 'mode': 'evidence_only', 'external': False,
        }).raise_for_status().json()['id']
        reviewed_report = wait_for_report(api, root, reviewed)
        assert reviewed_report['assessment'] == 'supported'
        result['assessment_after_review'] = {EDITED: 'supported', VARIATION: reports[VARIATION]['assessment']}
        original_source = api.get(f"{root}/runs/{reviewed}/sources/{evidence['source_id']}/original").raise_for_status()
        (output / 'primary-source.archive').write_bytes(original_source.content)
        review.get_by_role('button', name='View or refresh combined review').click()
        expect(review.get_by_text('Assessment: supported', exact=True)).to_be_visible()
        claim_row = review.get_by_role('region', name='Combined draft review').locator('ol > li').filter(has_text=EDITED)
        claim_row.get_by_role('radio', name=approved['quote'], exact=False).check()
        unresolved_row = review.get_by_role('region', name='Combined draft review').locator('ol > li').filter(
            has_text=VARIATION)
        unresolved_row.get_by_label('Researcher follow-up for PDF').fill(result['variation_next_step'])
        with page.expect_download() as revision:
            review.get_by_role('button', name='Download proposed revised PDF (1)').click()
        revised_pdf = revision.value.path().read_bytes()
        text = text_of(revised_pdf)
        assert DETECTION in text.split('Change record')[1] and VARIATION in text
        assert result['variation_next_step'] in text
        assert api.get(path + '/original.pdf').raise_for_status().content == original
        (output / 'original.pdf').write_bytes(original)
        (output / 'revised.pdf').write_bytes(revised_pdf)
        result_path.write_text(json.dumps(result, indent=2) + '\n')
        print(json.dumps({key: value for key, value in result.items() if key not in {'packet', 'reports'}}, indent=2))
        browser.close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--api', default='http://127.0.0.1:3001')
    parser.add_argument('--chromium', default='/usr/bin/chromium')
    parser.add_argument('--output', type=Path, required=True)
    arguments = parser.parse_args()
    run(arguments, json.loads(os.environ['ARES_CREDENTIALS'])['fixture'])
