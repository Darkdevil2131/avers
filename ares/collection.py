"""Bounded collection and evidence-triggered follow-up planning."""

import re
import unicodedata
from concurrent.futures import ThreadPoolExecutor

from .compression_results import material_query
from . import curing_tables
from .source_artifacts import artifact_descriptor, verified_artifact
from .providers import ProviderError
from .study_identifiers import DOI, compare_evidence, study_identifier

MAX_SEARCHES = 2


def evidence_signals(findings, citations, criticism, question=None):
    """Counts describe retrieval coverage, never study quality or independence."""
    by_label = {citation['label']: citation for citation in citations}
    studies = {
        study_identifier(by_label[finding['citation']]['study_id'])
        for finding in findings if by_label[finding['citation']].get('study_id')
    }
    pairs = criticism['potential_disagreements']
    routes = {'context_mismatch': 0, 'shared_study': 0, 'review_conflict': 0, 'unresolved': 0}
    for pair in pairs:
        state = pair.get('reviewed_context', {}).get('state')
        if pair.get('same_study_identifier'):
            routes['shared_study'] += 1
        elif state == 'review-conflict':
            routes['review_conflict'] += 1
        elif state == 'context-mismatched' or any(
            condition['state'] == 'differs' for condition in pair.get('reported_exposure_comparison', [])
        ):
            routes['context_mismatch'] += 1
        else:
            routes['unresolved'] += 1
    for note in criticism.get('comparison_notes', []):
        if note['reason'] == 'review-conflict':
            routes['review_conflict'] += 1
        elif note['reason'] in {'context-mismatched', 'exposure_levels_differ'}:
            routes['context_mismatch'] += 1
    coverage = {}
    if question is not None:
        comparison = compare_evidence(findings, citations, question)
        coverage = {'answerable_source_groups': comparison['study_identifiers'],
                    'required_conditions': comparison['required_conditions']}
    return {
        **coverage,
        'candidate_findings': len(findings),
        'candidate_study_ids': len(studies),
        'potential_disagreements': len(pairs),
        'disagreement_routes': routes,
    }


def question_keywords(question):
    """Return a small, ordered list of literal tokens from the submitted question."""
    ignored = {'what', 'does', 'show', 'about', 'how', 'why', 'when', 'which', 'where',
               'the', 'and', 'with', 'from', 'under', 'effect', 'affect', 'evidence', 'this'}
    return list(dict.fromkeys(
        word.casefold() for word in re.findall(r'[^\W\d_]{3,}', question)
        if len(word) <= 80 and word.casefold() not in ignored
    ))[:5]


def follow_up(question, signals):
    # Only the question is approved for external search. Private findings inform
    # the decision but their contents never enter the generated query.
    tokens = question_keywords(question)
    if not tokens:
        return None
    base = ' AND '.join(f'"{word}"' for word in tokens)
    routes = signals['disagreement_routes']
    if routes['unresolved']:
        return ('counterevidence', base + ' AND (replication OR "no effect" OR disagreement OR comparison)',
                'The first retrieval flagged opposing findings without a known shared study identifier or documented context mismatch.')
    if routes['context_mismatch']:
        return ('compare_study_conditions', base + ' AND ("test conditions" OR protocol OR "study design")',
                'Opposing findings differ in reviewed context or explicitly reported conditions. Search for methods and comparable evidence.')
    if signals.get('required_conditions') and not signals['answerable_source_groups']:
        return ('find_reported_conditions', base + ' AND (methods OR protocol OR conditioning)',
                'Retrieved findings do not state the requested measurements at the requested stage.')
    if signals.get('answerable_source_groups', signals['candidate_study_ids']) < 2:
        return ('broaden_search', ' OR '.join(f'"{word}"' for word in tokens),
                'Fewer than two distinct source groups supplied a usable observation.')
    return None


_WASP_QUERY_TARGET = re.compile(r"\bwasp[\s‐‑‒–—-]+([0-9]{1,6})[ \t]*([b-z])\b")
_ATMOSPHERE_QUANTITIES = {
    "CO2": ("carbon dioxide",),
    "SO2": ("sulfur dioxide", "sulphur dioxide"),
    "CH4": ("methane",),
}


def _wasp_counterevidence_base(question):
    """Build a bounded query from the approved question, not draft context."""
    normalized = unicodedata.normalize("NFKC", question).casefold()
    targets = set(_WASP_QUERY_TARGET.findall(normalized))
    if len(targets) != 1:
        return None
    words = " " + " ".join(re.findall(r"[^\W_]+", normalized)) + " "
    quantities = [
        (formula, *names)
        for formula, names in _ATMOSPHERE_QUANTITIES.items()
        if any(f" {name} " in words for name in (formula.lower(), *names))
    ]
    # Only the CO2 route has a completed live provider comparison.
    if len(quantities) != 1 or quantities[0][0] != "CO2":
        return None
    number, suffix = next(iter(targets))
    aliases = " OR ".join(f'"{term}"' for term in quantities[0])
    return f'("WASP-{number}{suffix}" OR "WASP-{number} {suffix}") AND ({aliases})'


def draft_counterevidence(question):
    anchored = _wasp_counterevidence_base(question)
    if anchored:
        return ("counterevidence",
                anchored + ' AND (comparison OR reanalysis OR variability OR "non-detection" OR independent OR constraints)',
                "Look for comparative or contrary research on the planet and quantity named in the approved question.")
    material = material_query(question)
    if material:
        return ("counterevidence",
                material + ' AND (replication OR comparison OR "no effect" OR disagreement)',
                "Look for comparisons or contrary results on the material and measurement named in the approved question.")
    tokens = question_keywords(question)
    if tokens:
        base = ' AND '.join(f'"{word}"' for word in tokens)
        return ('counterevidence', base + ' AND (replication OR disagreement OR "non-detection" OR comparison)',
                'The draft has candidate evidence. Check for opposing or independent observations.')


class EvidenceCollector:
    """At most two searches and four full-text attempts across both rounds."""

    def __init__(self, provider, store_sources, event, stopped, requested, *,
                 table_request=None, control_table_request=None, table_time=None,
                 prefer_root_archive=False):
        self.provider = provider
        self.store_sources = store_sources
        self.event = event
        self.stopped = stopped
        self.audit = {
            'requested': requested, 'status': 'not_requested', 'queries': [],
            'metadata_records': 0, 'fulltext_attempted': 0, 'fulltext_stored': 0,
            'errors': [], 'fallbacks': [], 'identity_unverified': [], 'bounded': False,
            'scope': 'Bounded literature collection; absence of results is not evidence against a hypothesis.',
        }
        self.urls = set()
        self.records = []
        self.seen = set()
        self.references = []
        self.expected_dois = {}
        self.resolved_archive_source = None
        self.prefer_root_archive = prefer_root_archive
        self.table_request = table_request
        self.control_table_request = control_table_request
        self.table_time = table_time or (lambda: True)
        self.resolved_table_source = None

    def discover(self, query):
        """Discover metadata without mutating the project or writing events."""
        search = getattr(self.provider, 'search_with_provenance', None)
        if callable(search):
            found, provenance = search(query)
            return list(found), provenance
        return list(self.provider.search(query)), {}

    def collect(self, strategy, query, reason, fetch_limit, *, discovery=None, retain_next_root=False, preferred_doi=None):
        if self.stopped():
            self.audit['bounded'] = True
            return
        self.event('planner_decision', {'strategy': strategy, 'query': query, 'reason': reason})
        entry = {'query': query, 'strategy': strategy, 'reason': reason}
        self.audit['queries'].append(entry)
        search_succeeded = True
        try:
            records, provenance = self.discover(query) if discovery is None else discovery()
            entry.update(provenance)
        except ProviderError as exc:
            search_succeeded = False
            message = str(exc)[:300]
            stage = 'search' if strategy == 'primary_evidence' else strategy
            self.audit['errors'].append({'stage': stage, 'message': message})
            self.event('external_search_failed', {'message': message, 'strategy': strategy})
            # References from the first round remain eligible after search failure.
            records = []
        if self.stopped():
            self.audit['bounded'] = True
            return
        fresh = []
        for record in records:
            if record['url'] not in self.urls:
                self.urls.add(record['url'])
                fresh.append(record)
        if fresh:
            if not self.store_sources(fresh):
                self.audit['bounded'] = True
                return
            self.records.extend(fresh)
        self.audit['metadata_records'] = len(self.urls)
        if search_succeeded:
            self.event('external_search_completed', {'provider': entry.get('provider', 'not recorded'), 'count': len(fresh),
                                                     'content': 'metadata', 'strategy': strategy})
        roots = list(dict.fromkeys(
            record['pmcid'] for record in records if record.get('is_open_access') and record.get('pmcid')
            and record['pmcid'] not in self.seen
        ))
        if len(roots) > 2:
            self.audit['bounded'] = True
        if not callable(getattr(self.provider, 'fulltext', None)):
            return
        preferred = None
        if preferred_doi and not self.stopped():
            preferred = self.resolve_preferred(preferred_doi, records)
            if preferred and preferred not in self.seen:
                roots = [preferred] + [pmcid for pmcid in roots if pmcid != preferred]
        # Reserve one slot for an open result discovered but not attempted in the first round.
        deferred = [entry for entry in self.references if entry[1] == 0]
        references = [entry for entry in self.references if entry[1] != 0]
        frontier = deferred + [(pmcid, 0) for pmcid in roots[:2]] + references
        if preferred_doi and preferred and preferred not in self.seen:
            # An exact same-paper check gets one existing slot, not a new budget.
            frontier = [(preferred, 0)] + [(pmcid, depth) for pmcid, depth in frontier if pmcid != preferred]
        self.references = []
        self.fetch(frontier, fetch_limit)
        if retain_next_root and len(roots) > 2:
            self.references.insert(0, (roots[2], 0))

    def cited_abstract_doi(self, citations, findings):
        """Choose at most one same-paper archive check from the consented discovery results."""
        if (self.stopped() or len(self.seen) >= 4 or 'archive_resolution' in self.audit
                or not callable(getattr(self.provider, 'fulltext_from_archive', None))):
            return None
        by_label = {item['label']: item for item in citations}
        relevant = [by_label[item['citation']] for item in findings if item['citation'] in by_label]
        if any(c.get('source_trace', {}).get('status') == 'open_archive' for c in relevant):
            return None
        discovered = {study_identifier(r['study_id']) for r in self.records
                      if r.get('origin') == 'crossref_abstract' and r.get('study_id')}
        candidates = {study_identifier(c.get('study_id') or '') for c in relevant
                      if c.get('origin') == 'crossref_abstract'}
        candidates = {d for d in candidates & discovered if DOI.fullmatch(d)}
        return next(iter(candidates)) if len(candidates) == 1 else None

    def resolve_preferred(self, doi, records):
        # The DOI comes from the consented Crossref branch. Only an exact ID
        # mapping can redirect one existing document slot to the PMC copy.
        pmcid = next((record['pmcid'] for record in records
                      if record.get('is_open_access') and record.get('pmcid')
                      and study_identifier(record.get('study_id') or '') == doi), None)
        resolution = {'doi': doi, 'status': 'not_mapped', 'provider': 'literature catalogue'}
        resolver = getattr(self.provider, 'resolve_pmcid', None)
        resolver_with_provenance = getattr(self.provider, 'resolve_pmcid_with_provenance', None)
        if pmcid is None and (callable(resolver_with_provenance) or callable(resolver)):
            resolution['provider'] = 'NCBI PMC ID Converter'
            try:
                if callable(resolver_with_provenance):
                    pmcid, provenance = resolver_with_provenance(doi, stopped=self.stopped)
                    resolution.update(provenance)
                else:
                    pmcid = resolver(doi)
            except ProviderError as exc:
                resolution['status'] = 'unavailable'
                if exc.attempts:
                    resolution['provider'] = exc.attempts[-1]['provider']
                    resolution['attempts'] = exc.attempts
        if pmcid:
            self.expected_dois[pmcid] = doi
            resolution.update(status='mapped', pmcid=pmcid)
        if not self.stopped():
            self.audit['archive_resolution'] = resolution
            self.event('archive_resolution_completed', resolution)
        return pmcid

    def fetch(self, frontier, limit):
        width = 2 if getattr(self.provider, 'concurrent_fulltext', False) is True else 1
        while frontier and len(self.seen) < limit and not self.stopped():
            batch = []
            while frontier and len(batch) < width and len(self.seen) < limit:
                pmcid, depth = frontier.pop(0)
                if pmcid in self.seen:
                    continue
                self.seen.add(pmcid)
                batch.append((pmcid, depth))
                self.audit['fulltext_attempted'] += 1
                self.event('spider_fetch', {'pmcid': pmcid, 'depth': depth, 'source': 'open-access archive APIs'})
            if not batch:
                continue
            if len(batch) > 1:
                self.event('parallel_document_fetch', {'documents': [pmcid for pmcid, _ in batch]})
                with ThreadPoolExecutor(max_workers=width) as pool:
                    results = list(pool.map(self.download, *zip(*batch)))
            else:
                results = [self.download(*batch[0])]
            for (pmcid, depth), result in zip(batch, results):
                if self.stopped():
                    self.audit['bounded'] = True
                    break
                self.accept_document(frontier, pmcid, depth, result)
        self.references = [(pmcid, depth) for pmcid, depth in frontier if pmcid not in self.seen]

    def collect_abstracts(self, discovery):
        """Persist the parallel catalogue response on the database-owning thread."""
        self.audit['abstracts_stored'] = 0
        branch = {'provider': 'Crossref', 'status': 'budget_exhausted'}
        self.audit['crossref'] = branch
        try:
            records = discovery()
        except ProviderError as exc:
            branch['status'] = 'unavailable'
            self.audit['errors'].append({'stage': 'crossref', 'message': str(exc)})
        else:
            if self.stopped():
                self.audit['bounded'] = True
            elif records:
                source_ids = self.store_sources(records)
                if source_ids:
                    self.records.extend(records)
                    self.audit['abstracts_stored'] = len(source_ids)
                    branch.update(status='collected', source_ids=source_ids)
                else:
                    self.audit['bounded'] = True
            else:
                branch['status'] = 'no_eligible_abstracts'
        self.event('abstract_search_completed', {**branch, 'count': self.audit['abstracts_stored']})

    def download(self, pmcid, depth=0):
        try:
            archive_fetch = getattr(self.provider, 'fulltext_from_archive', None)
            if callable(archive_fetch) and (pmcid in self.expected_dois or (depth == 0 and self.prefer_root_archive)):
                return archive_fetch(pmcid)
            return self.provider.fulltext(pmcid)
        except ProviderError as exc:
            return exc

    def native_table(self, pmcid, depth, document):
        """Try one extra representation of a discovered paper, not one more study."""
        if (self.table_request is None and self.control_table_request is None) or self.stopped():
            return document, False
        metadata = document.get('document', {})
        origin = document.get('origin')
        if origin in {'europepmc_fulltext', 'ncbi_oai_fulltext'}:
            return document, self._verified_table(document)
        fetch = getattr(self.provider, 'table_archive', None)
        doi = study_identifier(document.get('study_id') or '')
        if (depth != 0 or origin != 'ncbi_bioc_fulltext' or not callable(fetch)
                or not doi or not DOI.fullmatch(doi) or metadata.get('identity_status') != 'matched'
                or metadata.get('requested_pmcid') != pmcid or 'table_archive' in self.audit):
            return document, False
        compatible = (curing_tables.matching_prose(document['text'], self.table_request) if self.table_request
                      else curing_tables.control_prose_for_lookup(document['text']))
        if not compatible:
            return document, False
        if not self.table_time():
            self._table_status(pmcid, 'budget_exhausted')
            return document, False
        try:
            archive = fetch(pmcid)
        except ProviderError as error:
            self._table_status(pmcid, 'unavailable', attempts=error.attempts)
            return document, False
        if self.stopped():
            return document, False
        attrs = archive.get('document', {})
        if (attrs.get('requested_pmcid') != pmcid
                or study_identifier(archive.get('study_id') or '') != doi):
            self._table_status(pmcid, 'identity_mismatch')
            return document, False
        if not self._verified_table(archive):
            self._table_status(pmcid, 'no_verified_table')
            return document, False
        self._table_status(pmcid, 'collected')
        # Store the stronger representation only. Do not count BioC plus XML
        # as two studies or discard the useful BioC copy if this lookup failed.
        return archive, True

    def _verified_table(self, archive):
        attrs = archive.get('document', {})
        descriptor = artifact_descriptor(archive.get('origin'), archive.get('license_status'), attrs)
        if not descriptor or descriptor['format'] != 'xml':
            return False
        try:
            verified_artifact(descriptor, attrs)
        except ValueError:
            return False
        if self.table_request:
            return curing_tables.binding(archive['text'], attrs, self.table_request) is not None
        return (self.control_table_request is not None
                and curing_tables.missing_control_cell(attrs, self.control_table_request["age"]) is not None)

    def _table_status(self, pmcid, status, **extra):
        if self.stopped():
            return
        result = {'pmcid': pmcid, 'provider': 'NCBI PMC OAI', 'status': status, **extra}
        self.audit['table_archive'] = result
        if status != 'collected':
            self.audit['errors'].append({'stage': 'table_archive', 'message': status.replace('_', ' '),
                                         'pmcid': pmcid, **extra})
        self.event('table_archive_checked', result)

    def accept_document(self, frontier, pmcid, depth, document):
        if not isinstance(document, ProviderError) and pmcid in self.expected_dois:
            if study_identifier(document.get('study_id') or '') != self.expected_dois[pmcid]:
                document = ProviderError('Retrieved archive did not confirm the catalogue DOI.')
        if isinstance(document, ProviderError):
            details = {'pmcid': pmcid, 'message': str(document)[:300]}
            if document.attempts:
                details['attempts'] = document.attempts
            self.audit['errors'].append({'stage': 'fulltext', **details})
            self.event('document_rejected', details)
            return
        document, table_bound = self.native_table(pmcid, depth, document)
        if self.stopped():
            self.audit['bounded'] = True
            return
        source_ids = self.store_sources([document])
        if not source_ids:
            self.audit['bounded'] = True
            return
        source_id, = source_ids
        if table_bound and self.resolved_table_source is None:
            self.resolved_table_source = source_id
        if pmcid in self.expected_dois:
            self.resolved_archive_source = source_id
        self.audit['fulltext_stored'] += 1
        details = {'source_id': source_id, 'pmcid': pmcid,
                   'characters': len(document['text']), 'license': document['license_status']}
        metadata = document.get('document', {})
        identity = metadata.get('identity_status')
        if identity:
            details['identity_status'] = identity
        if identity == 'not_reported':
            self.audit['identity_unverified'].append({'pmcid': pmcid, 'source_id': source_id})
        attempts = metadata.get('fulltext_attempts')
        if attempts:
            details['attempts'] = attempts
            self.audit['fallbacks'].append({'pmcid': pmcid, 'source_id': source_id, 'attempts': attempts})
        self.event('document_ingested', details)
        if depth == 0:
            frontier.extend((ref, 1) for ref in document['document']['references'][:2]
                            if ref not in self.seen)

    def finish(self):
        if self.references:
            self.audit['bounded'] = True
        evidence_collected = self.audit['fulltext_stored'] or self.audit.get('abstracts_stored', 0)
        if self.audit['errors'] or self.audit['bounded']:
            status = 'partial' if self.audit['metadata_records'] or evidence_collected else 'unavailable'
        elif evidence_collected:
            status = 'collected'
        else:
            status = 'metadata_only' if self.audit['metadata_records'] else 'no_results'
        self.audit['status'] = status
        self.event('collection_summary', self.audit)
