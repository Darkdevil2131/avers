"""Bounded display projection of optional quotes, separate from primary findings."""

from urllib.parse import urlsplit

SCOPE = 'For review only. These quotes do not replace primary findings or change the assessment.'


def _url(value):
    if not isinstance(value, str) or any(c.isspace() or ord(c) < 32 or c == '\\' for c in value):
        return None
    try:
        parsed = urlsplit(value)
        if parsed.scheme in {'http', 'https'} and parsed.hostname and not parsed.username and not parsed.password:
            return value
    except ValueError:
        pass
    return None


def optional_quote_projection(report, *, stale=False):
    """Validate saved citation coordinates; include text only under existing reuse rules."""
    review = report.get('review_candidates') or []
    supplemental = report.get('supplemental_finding')
    if not review and not supplemental:
        return None
    if stale or report.get('outdated_sources') or report.get('review_links_changed'):
        return {'status': 'stale', 'scope': SCOPE, 'groups': []}

    # Deferred imports avoid a cycle with the existing revision renderer.
    from .draft_revision import reusable_quote
    from .evidence_review_reserve import MAX_REVIEW, POLICY as REVIEW_POLICY
    from .protected_evidence import POLICY as RECOVERY_POLICY
    from .source_trace import NONPRIMARY

    policy = (report.get('execution') or {}).get('finding_selection')
    if review and (policy != REVIEW_POLICY or len(review) > MAX_REVIEW):
        raise ValueError('Optional quote list violates its saved policy or size limit')
    if supplemental and policy != RECOVERY_POLICY:
        raise ValueError('Additional candidate has an unexpected saved policy')
    citations = {c['label']: c for c in report.get('citations', [])}
    seen = {' '.join(f['statement'].casefold().split()) for f in report.get('findings', [])}
    groups = []
    for heading, rows in [('Recovered source quote', [supplemental] if supplemental else []),
                          ('Other source quotes to check', review)]:
        items = []
        for row in rows:
            citation = citations.get(row['citation'])
            start, end = row['start_offset'], row['end_offset']
            fingerprint = ' '.join(row['statement'].casefold().split())
            if (not citation or row['source_id'] != citation['source_id']
                    or not citation['start_offset'] <= start < end <= citation['end_offset']
                    or citation['quote'][start-citation['start_offset']:end-citation['start_offset']] != row['statement']
                    or citation.get('source_trace', {}).get('status') in NONPRIMARY
                    or citation.get('origin', '').endswith(('_metadata', '_abstract'))
                    or fingerprint in seen):
                raise ValueError('Optional quote does not match a distinct primary citation span')
            if row is supplemental and citation.get('coverage_origin') != RECOVERY_POLICY:
                raise ValueError('Additional candidate has no recovered citation')
            seen.add(fingerprint)
            item = {'citation': row['citation'], 'title': ' '.join(citation.get('title', '').split())[:300],
                    'url': _url(citation.get('url')), 'digest': citation['digest'],
                    'start_offset': start, 'end_offset': end}
            if reusable_quote(citation):
                item['quote'] = row['statement']
            items.append(item)
        if items:
            groups.append({'heading': heading, 'items': items})
    return {'status': 'available', 'scope': SCOPE, 'groups': groups}


def optional_quote_lines(projection):
    if not projection:
        return []
    lines = ['## Additional quotes for review', '', projection['scope']]
    if projection['status'] == 'stale':
        return lines + ['Quotes withheld because source or review records changed. Rerun this claim.', '']
    for group in projection['groups']:
        lines += ['', group['heading']]
        for item in group['items']:
            lines += [f"[{item['citation']}] {item['title']}"]
            if item['url']:
                lines.append(item['url'])
            lines.append(f"Extracted characters {item['start_offset']}–{item['end_offset']}; "
                         f"source text SHA-256 {item['digest']}.")
            if 'quote' in item:
                lines.extend('> ' + line for line in item['quote'].splitlines())
            else:
                lines.append('Quote reuse is not verified. Consult the original source at the recorded location.')
    return lines + ['']
