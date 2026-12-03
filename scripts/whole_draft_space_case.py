"""Run the WASP-107b draft case in Chromium with a fresh, unseeded project."""
import argparse
from dataclasses import dataclass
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


@dataclass(frozen=True)
class Case:
    name: str
    detection: str
    edited: str
    variation: str
    missed: str
    paper: str
    title: str
    context: dict
    expected_text: tuple[str, ...]
    next_observation: str
    recover: bool = False

    @property
    def annotation(self):
        return {self.detection: 1, self.variation: 2, self.missed: 2}


WASP107 = Case('WASP-107b', DETECTION, EDITED, VARIATION, MISSED, EXPECTED_PAPER, EXPECTED_TITLE,
               CONTEXT, ('we detect methane with 4.2', 'ch4 along with'),
               'Reduce repeated JWST NIRSpec transit visits homogeneously and compare methane band depths '
               'with instrumental and stellar uncertainty.')
MIRI = Case(
    'WASP-39b MIRI',
    'JWST MIRI detected sulfur dioxide in the mid-infrared transmission spectrum of WASP-39b.',
    'JWST MIRI sulfur dioxide in the mid-infrared transmission spectrum of WASP-39b.',
    'The sulfur dioxide feature of WASP-39b changes at 7.7 microns between successive MIRI primary transits.',
    'The atmosphere of WASP-39b is a gas giant atmosphere.',
    '10.1038/s41586-024-07040-9',
    'Sulfur dioxide in the mid-infrared transmission spectrum of WASP-39b',
    {**CONTEXT, 'subject': 'WASP-39b', 'variable': 'sulfur dioxide', 'measurement': 'MIRI',
     'population_or_material': 'WASP-39b atmosphere', 'outcome': 'sulfur dioxide detected'},
    ('detection of so2 spectral features at 7.7 and 8.5', 'miri/lrs show the detection of so2 spectral features'),
    'Compare at least two consistently reduced MIRI/LRS primary transits at 7.7 microns and report '
    'the band-depth difference and instrumental uncertainty.',
    True,
)


def create_draft(case=WASP107):
    buffer = BytesIO()
    pdf = Canvas(buffer, invariant=True)
    for lines in ((case.detection, SKIPPED), (case.variation, case.missed), ()):
        for i, line in enumerate(lines):
            pdf.drawString(30, 740 - 36 * i, line)
        pdf.showPage()
    pdf.save()
    return buffer.getvalue()


def matches_expected(candidate, case):
    passage = candidate['quote'].lower().replace('₄', '4').replace('₂', '2')
    return (candidate['title'].replace("'", '’') == case.title
            and any(target in passage for target in case.expected_text))


def get(api, path):
    return api.get(path).raise_for_status().json()


def run(args, token, case=WASP107):
    headers = {'Authorization': 'Bearer ' + token}
    original = create_draft(case)
    output = args.output
    output.mkdir(parents=True, exist_ok=True)
    name = case.name + ' draft ' + uuid4().hex[:8]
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
        page.get_by_label('Title', exact=True).fill(case.name + ' observing note')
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
        for quote in (SKIPPED, case.detection, case.variation):
            item = review.locator('li.citation').filter(has_text=quote)
            if quote == SKIPPED:
                item.get_by_role('button', name='Skip suggestion').click()
                continue
            if case.recover and quote == case.variation:
                review.get_by_label('PDF page').select_option('2')
                review.get_by_text('Recover a claim from page text').click()
                text_field = review.get_by_label('Original extracted page text')
                text_field.evaluate("(field, quote) => { const i = field.value.indexOf(quote); "
                                    "if (i < 0) throw Error('Passage missing'); "
                                    "field.setSelectionRange(i, i + quote.length - 1); }", quote)
                review.get_by_role('button', name='Add highlighted passage').click()
                item = review.locator('li.citation').filter(has=page.get_by_text('Recovered claim · Characters', exact=False))
            item.get_by_text('Edit claim or add context').click()
            if quote == case.detection:
                item.get_by_label('Claim wording').fill(case.edited)
                for key, value in case.context.items():
                    item.get_by_label(key.replace('_', ' '), exact=True).fill(value)
            else:
                if case.recover:
                    item.get_by_label('Claim wording').fill(case.variation)
                    variation_context = {**case.context, 'conditions': 'successive primary transits'}
                    for key, value in variation_context.items():
                        item.get_by_label(key.replace('_', ' '), exact=True).fill(value)
                else:
                    item.get_by_label('subject', exact=True).fill(case.context['subject'])
            item.get_by_role('checkbox', name='Add excerpt to batch').check()
        review.get_by_role('checkbox', name='Search public literature', exact=False).check()
        review.get_by_role('button', name='Queue selected claims').click()
        expect(review.get_by_text('Combined draft review', exact=True)).to_be_visible()
        queued = get(api, path + '/draft-packet')
        reports = {item['statement']: wait_for_report(api, root, item['run_id']) for item in queued['items']}
        review.get_by_role('button', name='View or refresh combined review').click()
        packet = get(api, path + '/draft-packet')
        expect(review.get_by_role('status')).to_contain_text('2 of 2 reviews complete')
        if case.recover:
            recovered = next(item for item in packet['items'] if item['statement'] == case.variation)
            assert recovered['draft_quote'] == case.variation[:-1]
            assert recovered['location']['page'] == 2
            assert source['text'][recovered['location']['start_offset']:recovered['location']['end_offset']] == recovered['draft_quote']
            assert any(row['completed_outside_offered'] == 1 for row in packet['coverage']['pages'])
            expect(review.get_by_text('Observation context', exact=False).first).to_be_visible()
            expect(review.get_by_text('Critic ·', exact=False).first).to_be_visible()
        target = next(item for item in packet['items'] if item['statement'] == case.edited)
        candidates = target['revision_candidates']
        hits = [candidate for candidate in candidates if matches_expected(candidate, case)]
        unrelated = reports[case.edited]['retrieval'].get('draft_exclusions', {})
        result = {
            'expected_study': case.paper,
            'annotation': case.annotation, 'suggestions': suggestions,
            'annotated_claims_suggested': sum(suggestions.get(q) == p for q, p in case.annotation.items()),
            'annotated_claims_total': len(case.annotation), 'queued': len(queued['items']),
            'first_expected_citation': bool(reports[case.edited]['citations'] and
                                            matches_expected(reports[case.edited]['citations'][0], case)),
            'any_expected_citation': any(matches_expected(citation, case) for citation in reports[case.edited]['citations']),
            'first_expected_candidate': bool(candidates and matches_expected(candidates[0], case)),
            'any_expected_candidate': bool(hits), 'retrieval_exclusions': unrelated,
            'abstentions_before_review': sum(r['assessment'] == 'inconclusive' for r in reports.values()),
            'false_contradictions': sum(r['assessment'] == 'contradicted' for r in reports.values()),
            'packet': packet,
            'reports': {key: {field: report[field] for field in
                         ('citations', 'findings', 'collection', 'assessment')}
                        for key, report in reports.items()},
            'variation_next_step': case.next_observation,
        }
        result_path = output / 'result.json'
        result_path.write_text(json.dumps(result, indent=2) + '\n')
        if not hits:
            raise AssertionError(f'Expected licensed passage absent. See {result_path}')
        approved = hits[0]
        evidence = next(c for c in reports[case.edited]['citations']
                        if c['digest'] == approved['digest'] and c['start_offset'] <= approved['start_offset']
                        and approved['end_offset'] <= c['end_offset'])
        assert evidence['study_id'] == case.paper
        assert evidence['quote'][approved['start_offset'] - evidence['start_offset']:
                                 approved['end_offset'] - evidence['start_offset']] == approved['quote']
        api.post(f"{root}/claims/{target['claim_id']}/evidence", json={
            'source_id': evidence['source_id'], 'start_offset': approved['start_offset'],
            'end_offset': approved['end_offset'], 'fingerprint': case.context, 'stance': 'supports',
            'rationale': 'The published transmission spectrum directly reports this detection on the claimed object.',
        }).raise_for_status()
        reviewed = api.post(root + '/runs', json={
            'claim_id': target['claim_id'], 'question': case.edited, 'mode': 'evidence_only', 'external': False,
        }).raise_for_status().json()['id']
        reviewed_report = wait_for_report(api, root, reviewed)
        assert reviewed_report['assessment'] == 'supported'
        result['assessment_after_review'] = {case.edited: 'supported', case.variation: reports[case.variation]['assessment']}
        original_source = api.get(f"{root}/runs/{reviewed}/sources/{evidence['source_id']}/original").raise_for_status()
        (output / 'primary-source.archive').write_bytes(original_source.content)
        review.get_by_role('button', name='View or refresh combined review').click()
        expect(review.get_by_text('Assessment: supported', exact=True)).to_be_visible()
        claim_row = review.get_by_role('region', name='Combined draft review').locator('ol > li').filter(has_text=case.edited)
        claim_row.get_by_role('radio', name=approved['quote'], exact=False).check()
        unresolved_row = review.get_by_role('region', name='Combined draft review').locator('ol > li').filter(
            has_text=case.variation)
        unresolved_row.get_by_label('Researcher follow-up for PDF').fill(result['variation_next_step'])
        with page.expect_download() as revision:
            review.get_by_role('button', name='Download proposed revised PDF (1)').click()
        revised_pdf = revision.value.path().read_bytes()
        text = text_of(revised_pdf)
        assert case.detection in text.split('Change record')[1] and case.variation in text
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
    parser.add_argument('--miri', action='store_true', help='Run the WASP-39b MIRI recovery case')
    arguments = parser.parse_args()
    run(arguments, json.loads(os.environ['ARES_CREDENTIALS'])['fixture'], MIRI if arguments.miri else WASP107)
