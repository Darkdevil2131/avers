"""Reflow extracted draft text with explicitly selected, cited evidence wording."""
import hashlib
import json
import re
from urllib.parse import urlsplit

from .report_export import curing_table_lines
from .study_identifiers import evidence_identity, study_identifier

_REUSABLE = re.compile(r'https://creativecommons.org/(?:licenses/by/[134]\.0|publicdomain/zero/1\.0)/?', re.I)
_OPEN_ORIGINS = {'europepmc_fulltext', 'ncbi_oai_fulltext', 'ncbi_bioc_fulltext'}


def reusable_quote(citation):
    if citation.get('origin') not in _OPEN_ORIGINS:
        return False
    url = urlsplit(citation['url'])
    if url.scheme != 'https' or url.hostname not in {'europepmc.org', 'pmc.ncbi.nlm.nih.gov'}:
        return False
    license_status = citation.get('license_status', '')
    return bool(_REUSABLE.fullmatch(license_status) or (
        citation['origin'] == 'ncbi_bioc_fulltext' and license_status in
        {'CC BY (NCBI BioC license metadata)', 'CC0 (NCBI BioC license metadata)'}
    ))


def revision_candidates(report, draft_digest, draft_study_id=""):
    if report.get('outdated_sources') or report.get('review_links_changed'):
        return []
    citations = {c['label']: c for c in report.get('citations', [])}
    result = []
    for finding in report.get('findings', []):
        c = citations.get(finding['citation'])
        if not c or c.get('digest') == draft_digest or not reusable_quote(c):
            continue
        if "different" in c.get("space_observation", {}).values():
            continue
        if draft_study_id and study_identifier(draft_study_id) in {evidence_identity(c), study_identifier(c['url'])}:
            continue
        start, end = finding['start_offset'], finding['end_offset']
        quote = finding['statement']
        if (finding['source_id'] != c['source_id'] or not c['start_offset'] <= start < end <= c['end_offset']
                or not 30 <= len(quote) <= 600
                or c['quote'][start-c['start_offset']:end-c['start_offset']] != quote):
            continue
        key = hashlib.sha256(f"{report['run_id']}:{c['source_id']}:{c['digest']}:{start}:{end}".encode()).hexdigest()
        result.append({'id': key, 'quote': quote, 'title': c['title'], 'url': c['url'],
                       'license': c['license_status'], 'retrieved_at': c.get('retrieved_at'),
                       'digest': c['digest'], 'start_offset': start,
                       'end_offset': end, 'run_id': report['run_id']})
        if len(result) == 3:
            break
    return result


def _saved_review_notes(report):
    lines = [f"Assessment in saved run: {report['assessment']}."]
    if report['outdated_sources'] or report['review_links_changed']:
        lines.append('Evidence or review records changed. Rerun this claim before relying on the assessment.')
        return lines
    for step in report['evidence_next_steps']:
        refs = ' '.join(f"[{label}]" for label in step.get('citations', []))
        lines.append('Evidence note: ' + step['observed'] + (f' {refs}' if refs else ''))
        lines.append('Next: ' + step['action'])
    citations = {entry['label']: entry for entry in report.get('citations', [])}
    for label, source in citations.items():
        if table := source.get('curing_table'):
            lines.append(f'Table evidence [{label}]: {source["title"]} · {source["url"]}')
            lines.extend(curing_table_lines(table))
    for shared in report.get('shared_observation_pointers', []):
        labels = shared['citations']
        refs = ' '.join(f'[{label}]' for label in labels)
        lines += [f"Shared publisher pointer: {refs} · JWST programme {shared['programme']}, "
                  f"observation {shared['observation']}.", shared['note']]
        for label in labels:
            source = citations.get(label)
            if source:
                lines.append(f"[{label}] {source['title']} · {source['url']}")
    return lines


def revision_markdown(text, source_digest, locations, page_count, changes, *, review_items, truncated):
    """Replace only exact, non-overlapping spans; do not edit the archive."""
    ordered = sorted(changes, key=lambda row: row['location']['start_offset'])
    pages = {row['page']: row for row in locations}
    previous_end = 0
    for item in ordered:
        location = item['location']
        start, end = location['start_offset'], location['end_offset']
        page = pages.get(location['page'])
        if (not page or not page['start'] <= start < end <= page['end'] or start < previous_end
                or text[start:end] != item.get('draft_quote', item['statement'])):
            raise ValueError('Selected changes overlap or no longer match the draft')
        previous_end = end
    version = hashlib.sha256(json.dumps({
        'draft': source_digest, 'changes': ordered, 'review': review_items, 'truncated': truncated,
        'render_policy': 'complete-saved-evidence-notes-v2',
    }, sort_keys=True).encode()).hexdigest()
    lines = [
        '# ARES proposed research draft', '',
        f'Original extracted text SHA-256: {source_digest}',
        f'Revision SHA-256: {version}',
        f'Confirmed wording changes: {len(changes)}. Saved claims shown in review: {len(review_items)}.',
        'This draft is reflowed from extracted text. Original layout, figures, and unreadable text are not reproduced.',
        'The original file is unchanged. Unselected passages are preserved, not verified.',
        'Quoted findings are candidate evidence, not a scientific verdict. Check the original methods and context.',
    ]
    if truncated:
        lines.append('Only the latest 40 saved claims were available for editing.')
    for page_number in range(1, page_count+1):
        lines += ['', f'## Original page {page_number}']
        page = pages.get(page_number)
        if not page:
            lines.append('[No readable text extracted. Refer to the original PDF.]')
            continue
        if page.get('method') == 'ocr':
            lines.append('[OCR transcription. Confirm against the original image.]')
        start = page['start']
        chunks = []
        for index, item in enumerate(ordered, 1):
            if item['location']['page'] != page_number:
                continue
            loc, candidate = item['location'], item['candidate']
            report = item.get('report')
            assessment = f"; assessment: {report['assessment']}" if report else ""
            chunks += [text[start:loc['start_offset']], f'The cited study reports: “{candidate["quote"]}” [Revision {index}{assessment}].']
            start = loc['end_offset']
        chunks.append(text[start:page['end']])
        lines.append(''.join(chunks))
    lines += ['', '# Change record']
    for index, item in enumerate(ordered, 1):
        candidate, loc = item['candidate'], item['location']
        lines += [
            '', f'## Revision {index} · Original page {loc["page"]}', f'Original wording: {item.get("draft_quote", item["statement"])}',
            f'Selected evidence: {candidate["quote"]}', f'{candidate["title"]} · {candidate["url"]}',
            f'License: {candidate["license"]}. Source characters {candidate["start_offset"]}–{candidate["end_offset"]}.',
            f'Source text SHA-256: {candidate["digest"]}. Research run: {candidate["run_id"]}.',
        ]
        if candidate['retrieved_at']:
            lines.append(f"Source retrieved {candidate['retrieved_at']}.")
        if item.get('report'):
            lines += ['Wording approval does not change the saved evidence assessment.']
            lines += _saved_review_notes(item['report'])
        if item.get('researcher_follow_up'):
            lines.append('Researcher follow-up: ' + item['researcher_follow_up'])
    edited_ids = {item['claim_id'] for item in ordered}
    remaining = [item for item in review_items if item['claim_id'] not in edited_ids]
    if remaining:
        lines += ['', '# Selected claims without approved changes']
    for item in remaining:
        location = item['location']
        report = item.get('report')
        lines += ['', f"## Original page {location['page'] or 'unknown'}", item['statement'],
                  f"Review status: {item['status'].replace('_', ' ')}."]
        if report:
            lines += _saved_review_notes(report)
        if item.get('researcher_follow_up'):
            lines.append('Researcher follow-up: ' + item['researcher_follow_up'])
    return '\n'.join(lines) + '\n'


def draft_next_steps(report):
    """Restrict embedded measurement excerpts just like their source citations."""
    from .quantity_review import POLICY

    citations = {c['label']: c for c in report.get('citations', [])}
    result = []
    for step in report.get('evidence_next_steps', []):
        if step.get('code') == POLICY:
            labels = step['citations']
            source = citations.get(labels[0]) if len(labels) == 1 else None
            if (not source or source.get('source_id') != step['source_id']
                    or source.get('digest') != step['digest'] or not reusable_quote(source)):
                step = {k: v for k, v in step.items() if k != 'quote'}
        result.append(step)
    return result
