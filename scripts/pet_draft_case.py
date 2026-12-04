"""Browser development case for compact measured claims in an unseeded PET draft."""
import argparse
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
from uuid import uuid4

import httpx
from playwright.sync_api import expect, sync_playwright
from reportlab.pdfgen.canvas import Canvas

from ares.replay import verify_findings
from scripts.wasp39b_draft_case import text_of, wait_for_report

TREND = 'The concrete experiment reports lower compressive strength as shredded PET replaces more coarse aggregate.'
VALUE = '25% PET: 7.1 MPa.'
GAP = 'The strength data show that the PET mixes remain weaker after 90 days of curing.'
CONTROL = 'This note reports which rows the draft author selected.'
QUESTIONS = {
    TREND: 'Shredded PET coarse aggregate replacement effect on compressive strength of unreinforced concrete.',
    VALUE: 'What compressive strength after 28 days is reported at 25% PET replacement of coarse aggregate in unreinforced concrete?',
    GAP: 'Does replacing coarse aggregate with shredded PET reduce concrete compressive strength after 90 days of curing?',
}
TREND_NEXT = 'Compare 28-day compression results at each coarse PET dose under the same curing and test method.'
NEXT = 'Compare 90-day compression tests of the same 25% shredded PET coarse-aggregate mix and PET-free control after identical curing.'
DOI = '10.3390/ma17215208'
EXPECTED = {
    TREND: 'compressive strength results show a clear decrease in strength as the percentage of PET replacement increases',
    VALUE: '7.1 (±1) MPa after 28 days',
}
CONTEXT = {
    'subject': 'PET', 'variable': 'compressive strength', 'units': 'MPa',
    'population_or_material': 'unreinforced concrete', 'conditions': 'shredded PET replacing coarse aggregate',
    'study_design': 'controlled mix comparison', 'outcome': 'compressive strength across PET dosages',
    'measurement': 'compression testing', 'timeframe': '7 and 28 days',
}


VALUE_CONTEXT = {**CONTEXT, 'conditions': '25% coarse aggregate replacement with shredded PET',
                 'outcome': '28-day compressive strength', 'timeframe': '28 days curing'}
GAP_CONTEXT = {**CONTEXT, 'outcome': '90-day compressive strength versus PET-free control',
               'timeframe': '90 days curing'}
CLAIM_CONTEXT = {TREND: CONTEXT, VALUE: VALUE_CONTEXT, GAP: GAP_CONTEXT}


def original_pdf():
    buffer = BytesIO()
    pdf = Canvas(buffer, invariant=True)
    pdf.setFont('Helvetica', 9)
    for rows in ((TREND, CONTROL), ('28-day compressive strength', VALUE, GAP), ()):
        for n, line in enumerate(rows):
            pdf.drawString(30, 720 - n * 28, line)
        pdf.showPage()
    pdf.save()
    return buffer.getvalue()


def get(api, path):
    return api.get(path).raise_for_status().json()


def save(path, result):
    path.write_text(json.dumps(result, indent=2, ensure_ascii=False) + '\n')


def cited_archive(api, root, report, citation):
    entry = next(item for item in report['source_manifest'] if item['source_id'] == citation['source_id'])
    original = api.get(f"{root}/runs/{report['run_id']}/sources/{entry['source_id']}/original").raise_for_status().content
    assert sha256(original).hexdigest() == entry['original']['sha256']
    return original


def run(args, credentials):
    headers = {'Authorization': 'Bearer ' + credentials['fixture']}
    original = original_pdf()
    args.output.mkdir(parents=True, exist_ok=True)
    result_path = args.output / 'result.json'
    questions = QUESTIONS
    with httpx.Client(base_url=args.api, headers=headers, timeout=20) as api, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=args.chromium)
        page = browser.new_page(accept_downloads=True, reduced_motion='reduce')
        page.goto(args.api)
        page.get_by_label('Access token').fill(credentials['fixture'])
        page.get_by_role('button', name='Open workspace').click()
        name = 'PET draft ' + uuid4().hex[:8]
        page.locator('.project-select').click()
        page.get_by_label('New project').fill(name)
        page.get_by_role('button', name='Create project').click()
        root = '/projects/' + next(p['id'] for p in get(api, '/projects') if p['name'] == name)
        assert get(api, root + '/sources') == []
        page.get_by_role('button', name='Add source').click()
        page.get_by_role('button', name='Upload a PDF').click()
        page.get_by_label('PDF file').set_input_files({
            'name': 'PET-note.pdf', 'mimeType': 'application/pdf', 'buffer': original,
        })
        page.get_by_label('Title', exact=True).fill('PET concrete review note')
        page.get_by_label('License or permission').fill('CC0 development note')
        page.get_by_role('button', name='Upload PDF', exact=True).click()
        review = page.get_by_role('region', name='Draft claim review')
        expect(review.get_by_label('PDF page')).to_be_visible()
        expect(review.get_by_text('No readable text on pages 3.', exact=False)).to_be_visible()
        source = get(api, root + '/sources')[0]
        path = root + '/sources/' + source['id']
        review.get_by_role('checkbox', name='Include quantitative comparisons', exact=False).check()
        expect(review.get_by_label('PDF page')).to_be_visible()
        raw = get(api, path + '/draft-excerpts?page=2')
        assert VALUE in raw['page_snapshot']['text']
        preview = get(api, path + '/draft-excerpts?quantitative=true')
        suggested = {c['quote'] for c in preview['candidates'] if c['suggested_claim']}
        matched = suggested & QUESTIONS.keys()
        result = {
            'project': root, 'draft': path, 'annotated': len(QUESTIONS),
            'suggested': len(matched), 'missed': sorted(QUESTIONS.keys() - matched),
            'extras': sorted(suggested - QUESTIONS.keys()),
            'blank_pages': preview['blank_pages'], 'reports': {},
            'mode': 'provided_corpus' if args.diagnostic_record else 'discovery',
        }
        save(result_path, result)
        review.locator('li.citation').filter(has_text=CONTROL).get_by_role('button', name='Skip suggestion').click()
        # Submit the numeric review first so a preceding claim cannot supply
        # its target full text from the project library.
        for claim in (VALUE, TREND, GAP):
            if claim == GAP and claim not in matched:
                review.get_by_label('PDF page').select_option('2')
                review.get_by_text('Recover a claim from page text').click()
                field = review.get_by_label('Original extracted page text')
                field.evaluate("(node, quote) => { const i = node.value.indexOf(quote); "
                               "if (i < 0) throw Error('Missing exact draft text'); "
                               "node.setSelectionRange(i, i + quote.length); }", claim)
                review.get_by_role('button', name='Add highlighted passage').click()
            elif claim not in matched:
                continue
            row = review.locator('li.citation').filter(has_text=claim)
            row.get_by_text('Edit claim or add context').click()
            row.get_by_label('Claim wording').fill(questions[claim])
            for key, value in CLAIM_CONTEXT[claim].items():
                row.get_by_label(key.replace('_', ' '), exact=True).fill(value)
            row.get_by_role('checkbox', name='Add excerpt to batch').check()
        assert [s['id'] for s in get(api, root + '/sources')] == [source['id']]
        if args.diagnostic_record:
            from ares.database import Database
            from ares.documents import parse_pmc_record
            study = parse_pmc_record(args.diagnostic_record.read_bytes(), 'PMC11547433')
            assert study['study_id'] == DOI
            database = Database(args.diagnostic_database)
            with database.connect() as db:
                database.authorize(db, root.split('/')[-1], 'fixture', write=True)
                database.add_source(db, root.split('/')[-1], study, 'fixture')
        else:
            review.get_by_role('checkbox', name='Search public literature', exact=False).check()
        review.get_by_role('button', name='Queue selected claims').click()
        expect(review.get_by_text('Combined draft review', exact=True)).to_be_visible()
        packet = get(api, path + '/draft-packet')
        result['selected'] = len(packet['items'])
        save(result_path, result)
        supported = None
        for item in packet['items']:
            claim = item['draft_quote']
            report = wait_for_report(api, root, item['run_id'], timeout=200 * len(packet['items']))
            replay = get(api, f"{root}/runs/{item['run_id']}/replay.json")
            assert verify_findings(replay)['match']
            save(args.output / f"replay-{item['run_id']}.json", replay)
            citations = {c['label']: c for c in report['citations']}
            hits = [citations[f['citation']]['study_id'] == DOI and EXPECTED.get(claim, '\0') in f['statement']
                    for f in report['findings']]
            matched_citations = [c for c in citations.values()
                                 if c['study_id'] == DOI and EXPECTED.get(claim, '\0') in c['quote']]
            result['reports'][claim] = {
                'run_id': item['run_id'],
                'status': report['assessment'], 'first': bool(hits and hits[0]), 'any': any(hits),
                'exact_passage_retrieved': bool(matched_citations),
                'distractor_findings': ({
                    'wrong_paper': sum(citations[f['citation']]['study_id'] != DOI for f in report['findings']),
                    'wrong_passage_in_target': sum(citations[f['citation']]['study_id'] == DOI
                                                 and EXPECTED[claim] not in f['statement'] for f in report['findings']),
                } if claim in EXPECTED else None),
                'citations': list(citations.values()), 'findings': report['findings'],
                'collection': report['collection'], 'critique': report['critique'],
            }
            if any(hits) and (claim == VALUE or supported is None):
                finding = next(f for f, hit in zip(report['findings'], hits, strict=True) if hit)
                supported = (claim, item, citations[finding['citation']], finding['start_offset'], finding['end_offset'])
            save(result_path, result)
        result['completed'] = len(result['reports'])
        result['exact_evidence_covered'] = sum(r['exact_passage_retrieved'] for r in result['reports'].values())
        result['independently_corroborated'] = 0
        result['original_identical'] = api.get(path + '/original.pdf').raise_for_status().content == original
        assert result['original_identical']
        save(result_path, result)
        if not supported:
            print('No exact supporting finding. Approval and revised export were not attempted.')
            return
        claim, item, passage, start, end = supported
        discovered = get(api, f"{root}/runs/{item['run_id']}/report")
        archive = cited_archive(api, root, discovered, passage)
        if args.diagnostic_record:
            assert archive == args.diagnostic_record.read_bytes()
        updated = api.post(f"{root}/claims/{item['claim_id']}/evidence", json={
            'source_id': passage['source_id'], 'start_offset': start, 'end_offset': end,
            'stance': 'supports', 'fingerprint': CLAIM_CONTEXT[claim],
            'rationale': 'The primary experiment reports the concrete compression result under the specified test conditions.',
        }).raise_for_status()
        assert updated.json()['assessment'] == 'supported'
        run_id = api.post(root + '/runs', json={
            'claim_id': item['claim_id'], 'question': questions[claim], 'mode': 'evidence_only', 'external': False,
        }).raise_for_status().json()['id']
        reviewed = wait_for_report(api, root, run_id)
        assert reviewed['assessment'] == 'supported'
        result['reviewed_assessment'] = reviewed['assessment']
        review.get_by_role('button', name='View or refresh combined review').click()
        expect(review.get_by_text('Assessment: supported', exact=True)).to_be_visible()
        latest = next(i for i in get(api, path + '/draft-packet')['items'] if i['claim_id'] == item['claim_id'])
        candidate = next((c for c in latest['revision_candidates'] if EXPECTED[claim] in c['quote']), None)
        if candidate is None:
            result['export_blocker'] = 'Exact reviewed span was not proposed for approval.'
            save(result_path, result)
            return
        combined = review.get_by_role('region', name='Combined draft review')
        if args.verify_evidence_cards:
            cards = combined.get_by_role('article')
            expect(cards).to_have_count(3)
            selected_card = cards.filter(has_text=questions[claim])
            expect(selected_card.get_by_text('Original draft claim:', exact=True)).to_be_visible()
            expect(selected_card.get_by_role('list', name='Citations').get_by_text(candidate['quote'], exact=False).first).to_be_visible()
            expect(selected_card.get_by_role('region', name='Evidence gaps and next checks')).to_be_visible()
            selected_card.get_by_text('Reviewed evidence relationships', exact=True).click()
            expect(selected_card.get_by_role('region', name='Supporting evidence')).to_contain_text('1 reviewed links')
        combined.locator('ol > li').filter(has_text=questions[claim]).get_by_role(
            'radio', name=candidate['quote'], exact=False).check()
        combined.locator('ol > li').filter(has_text=questions[GAP]).get_by_label(
            'Researcher follow-up for PDF').fill(NEXT)
        if claim == VALUE:
            combined.locator('ol > li').filter(has_text=questions[TREND]).get_by_label(
                'Researcher follow-up for PDF').fill(TREND_NEXT)
        with page.expect_download() as revision:
            combined.get_by_role('button', name='Download proposed revised PDF (1)').click()
        pdf = revision.value.path().read_bytes()
        text = text_of(pdf)
        assert claim in text.split('Change record', 1)[1] and GAP in text and NEXT in text
        if claim == VALUE:
            assert TREND_NEXT in text
        if args.verify_evidence_cards:
            assert 'Evidence note: The report does not establish a scientific verdict.' in text
            result['evidence_cards_verified'] = True
        approved_source = next(c for c in reviewed['citations']
                               if c['digest'] == candidate['digest'] and c['url'] == candidate['url']
                               and c['start_offset'] <= candidate['start_offset'] < candidate['end_offset'] <= c['end_offset'])
        approved_archive = cited_archive(api, root, reviewed, approved_source)
        if 'outsider' in credentials:
            assert api.get(path + '/original.pdf', headers={'Authorization': 'Bearer ' + credentials['outsider']}).status_code == 404
        assert api.get(path + '/original.pdf').raise_for_status().content == original
        (args.output / 'revised.pdf').write_bytes(pdf)
        (args.output / 'original.pdf').write_bytes(original)
        (args.output / 'primary-source.archive').write_bytes(archive)
        (args.output / 'approved-source.archive').write_bytes(approved_archive)
        result['archives_verified'] = 2
        result['revised_export'] = True
        result['approved_claim'] = claim
        save(result_path, result)
        browser.close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--api', default='http://127.0.0.1:3014')
    parser.add_argument('--chromium', default='/usr/bin/chromium')
    parser.add_argument('--verify-evidence-cards', action='store_true', help='Check the current build’s claim cards and PDF evidence notes')
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--diagnostic-record', type=Path, help='Preload this checked OAI record in a disposable local project')
    parser.add_argument('--diagnostic-database', type=Path, help='SQLite database used by the disposable API and worker')
    args = parser.parse_args()
    if bool(args.diagnostic_record) != bool(args.diagnostic_database):
        parser.error('Provide the local database and the OAI record together.')
    run(args, json.loads(os.environ['ARES_CREDENTIALS']))
