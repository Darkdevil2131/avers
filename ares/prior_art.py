"""Bounded topic search and local screening of literature titles."""

from datetime import date
import re

from .agents import terms
from .collection import MAX_SEARCHES, question_keywords
from .providers import ProviderError
from .study_identifiers import DOI, study_identifier

SCREEN_POLICY = 'dated-title-leads-v1'
_DATE = re.compile(r'[0-9]{4}-[0-9]{2}-[0-9]{2}')
_GEN_PMC = re.compile(r'PMC[0-9]{1,12}')
GENERIC = set('changing reported measured response otherwise matched conditions may change test testable study proposal effect'.split())


def search_prior_art(question, collection, provider, stopped, event):
    """Use at most the remaining search slot. Send only question keywords."""
    result = {'status': 'not_requested', 'query': None, 'records': 0}
    if not collection['requested']:
        return result, []
    if len(collection['queries']) >= MAX_SEARCHES or stopped():
        return {**result, 'status': 'budget_exhausted'}, []
    keywords = question_keywords(question)[:3]
    if len(keywords) < 2:
        return {**result, 'status': 'insufficient_query_terms'}, []
    query = ' AND '.join(f'"{word}"' for word in keywords)
    result['query'] = query
    if any(entry['query'] == query for entry in collection['queries']):
        return {**result, 'status': 'already_searched'}, []
    collection['queries'].append({
        'query': query, 'strategy': 'prior_art',
        'reason': 'Use the remaining search slot to check related literature titles.',
    })
    event('external_search_started', {'provider': 'Europe PMC', 'strategy': 'prior_art'})
    try:
        search = getattr(provider, 'search_titles', provider.search)
        records = list(search(query))
    except ProviderError:
        event('external_search_failed', {'strategy': 'prior_art', 'message': 'Literature title search unavailable.'})
        return {**result, 'status': 'unavailable'}, []
    titles = [record for record in records if record.get('origin') != 'ncbi_metadata']
    if any(item.get('origin') == 'ncbi_summary_metadata' for item in titles):
        result['provider'] = 'NCBI PMC Summary'
        collection['queries'][-1]['provider'] = result['provider']
    status = 'completed' if len(titles) == len(records) else 'titles_unavailable'
    event('external_search_completed', {'strategy': 'prior_art', 'count': len(titles), 'content': 'titles', 'status': status})
    return {**result, 'status': status, 'records': len(titles)}, titles


def _calendar_day(value):
    if not isinstance(value, str) or not _DATE.fullmatch(value):
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def _aliases(record):
    keys = set()
    for field in ('study_id', 'url', 'pmcid'):
        value = record.get(field)
        if isinstance(value, str) and 0 < len(value) <= 1000:
            identifier = study_identifier(value)
            if DOI.fullmatch(identifier) or _GEN_PMC.fullmatch(identifier):
                keys.add(identifier)
    # A URL can suppress duplicate records from the same exact resource, but
    # cannot be treated as a verified publication identifier.
    url = record.get('url')
    if isinstance(url, str) and 0 < len(url) <= 1000:
        keys.add(url)
    return keys


def _publication_groups(records):
    """Merge explicit DOI/PMCID aliases without guessing from title similarity."""
    groups = []
    for record in records:
        identifiers = _aliases(record)
        merged, retained = [record], []
        for aliases, copies in groups:
            if identifiers & aliases:
                identifiers |= aliases
                merged.extend(copies)
            else:
                retained.append((aliases, copies))
        groups = retained + [(identifiers, merged)]
    return groups


def screen_prior_art(proposal, question, citations, records, collection, search=None, *, publication_cutoff=None):
    """Surface bounded title leads, never a verdict about novelty or precedence."""
    cutoff = _calendar_day(publication_cutoff)
    objective = terms(question) - GENERIC
    candidate = terms(proposal['statement']) - GENERIC
    if proposal['kind'] != 'model_generated_candidate':
        candidate |= objective
    anchors = {proposal.get('source_id')} | {
        ref['source_id'] for ref in proposal.get('evidence_refs', [])
    }
    anchors.discard(None)
    dated, unresolved = [], []
    excluded = {'on_or_after_cutoff': 0, 'publication_date_uncertain': 0, 'identifier_uncertain': 0}
    for aliases, group in _publication_groups([*citations, *records]):
        if any(item.get('source_id') in anchors for item in group):
            continue
        dois = sorted(key for key in aliases if DOI.fullmatch(key))
        pmcids = sorted(key for key in aliases if _GEN_PMC.fullmatch(key))
        identity = next(iter(dois or pmcids), None)
        conflict = len(dois) > 1 or len(pmcids) > 1
        options = []
        for item in group:
            url, title = item.get('url'), item.get('title')
            if not isinstance(url, str) or not isinstance(title, str):
                continue
            overlap = (terms(title) - GENERIC) & candidate
            if len(overlap) < 2:
                continue
            score = (len(overlap & objective), len(overlap))
            options.append((score, {'title': title, 'url': url, 'matched_terms': sorted(overlap)}))
        if not options:
            continue
        score, match = sorted(options, key=_order)[0]
        # Conflicting date or identifier records stay unverified. Only structured
        # bibliographic dates are used, never arbitrary dates found in prose.
        dates = {_calendar_day(item.get('publication_date')) for item in group}
        dates.discard(None)
        day = next(iter(dates)) if len(dates) == 1 else None
        match.update({'publication_id': identity if not conflict else None,
                      'publication_date': day.isoformat() if day else None})
        if not identity or conflict:
            reason = 'identifier_uncertain'
        elif not day or not cutoff:
            reason = 'publication_date_uncertain'
        elif day >= cutoff:
            excluded['on_or_after_cutoff'] += 1
            continue
        else:
            dated.append((score, match))
            continue
        excluded[reason] += 1
        unresolved.append((score, {**match, 'unverified_reason': reason}))
    matches = [entry[1] for entry in sorted(dated, key=_order)[:5]]
    unverified = [entry[1] for entry in sorted(unresolved, key=_order)[:5]]
    status = 'possible_overlap' if matches else 'no_title_overlap_found'
    if not matches and (not cutoff or unverified or collection['status'] in {'not_requested', 'unavailable', 'partial'}
                        or (search and search['status'] != 'completed')):
        status = 'screen_incomplete'
    return {
        'status': status,
        'matches': matches,
        'unverified_leads': unverified,
        'exclusions': excluded,
        'policy': SCREEN_POLICY,
        'publication_cutoff': cutoff.isoformat() if cutoff else None,
        'scope': 'Bounded title overlap among retrieved records. Only sources with a stable identifier and '
                 'documented publication before the cutoff are listed as dated leads. Search results are '
                 'not a reconstruction of the literature available at that time.',
        'collection_status': collection['status'],
        'topic_search': search or {'status': 'not_recorded'},
        'novelty_verified': False,
    }


def _order(entry):
    score, match = entry
    return (-score[0], -score[1], match['title'], match['url'])
