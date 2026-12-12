"""Verify archived source snapshots and reproduce the saved Markdown offline."""

import argparse
import hashlib
import json
from pathlib import Path

from .measurement_scope import BIOC_BODY_POLICY
from .report_export import export_markdown

FORMAT = 'ares-report-replay-v1'
MAX_SOURCE_BYTES = 12_000_000
MAX_BUNDLE_BYTES = 28_000_000


def source_references(report):
    reviewed = report.get('reviewed_claim') or {}
    return [*report['citations'], *reviewed.get('evidence', []),
            *(report.get('retrieval') or {}).get('paired_body_results', [])]


def replay_markdown(bundle):
    """Render the historical report without consulting current reviews or rerunning inference."""
    if bundle.get('format') != FORMAT:
        raise ValueError('Unsupported replay bundle format.')
    report = bundle['report']
    sources = bundle['sources']
    for snapshot in sources.values():
        actual = hashlib.sha256(snapshot['text'].encode()).hexdigest()
        if actual != snapshot['digest']:
            raise ValueError('Archived source hash does not match its text.')
    for reference in source_references(report):
        source = sources.get(reference['source_id'])
        if source is None or reference['digest'] != source['digest']:
            raise ValueError('Referenced source is missing or has a different hash.')
        if 'source-span-invalid' in reference.get('exclusions', []):
            continue
        start, end = reference['start_offset'], reference['end_offset']
        if not 0 <= start < end <= len(source['text']):
            raise ValueError('Archived reference has invalid offsets.')
        expected = source['text'][start:end]
        if reference.get('quote_truncated'):
            expected = expected[:2000]
        if reference['quote'] != expected:
            raise ValueError('Archived quote does not match the referenced source span.')
    citations = {citation['label']: citation for citation in report['citations']}
    for pair in (report.get("retrieval") or {}).get("paired_body_results", []):
        citation = citations.get(pair.get("citation"), {})
        trace = citation.get("source_trace", {})
        if pair.get("policy") == BIOC_BODY_POLICY and (
                trace.get("format") != "bioc.json" or citation.get("origin") != "ncbi_bioc_fulltext"):
            raise ValueError("Paired BioC measurement has no verified BioC original.")
        if (pair.get("exclusions") or pair.get("quote_truncated")
                or citation.get("source_id") != pair["source_id"]
                or not trace.get("original_verified") or not pair.get("archive_sha256")
                or trace.get("archive_sha256") != pair["archive_sha256"]):
            raise ValueError("Paired measurement does not match its cited original.")
    reviewed = report.get("reviewed_claim") or {}
    dependency = reviewed.get("study_dependency_audit") or {}
    if dependency.get("schema_version") == "exact-reviewed-dependency-v2":
        from .evidence import REVIEWED_LINK_LIMIT
        from .study_dependencies import audit_study_dependencies
        inferred = audit_study_dependencies(
            (item for item in reviewed["evidence"] if not item["exclusions"]),
            truncated=reviewed["link_count"] > REVIEWED_LINK_LIMIT,
        )
        if inferred != dependency:
            raise ValueError("Archived study-dependency audit differs from its reviewed evidence.")
    supplemental = report.get('supplemental_finding')
    if supplemental:
        from .protected_evidence import POLICY
        supporting = citations.get(supplemental["citation"])
        if not supporting or supporting.get("coverage_origin") != POLICY:
            raise ValueError("Archived additional finding has no recovered passage.")
    review = report.get('review_candidates', [])
    if review:
        from .evidence_review_reserve import MAX_REVIEW, POLICY, fingerprint
        from .source_trace import NONPRIMARY
        fingerprints = [fingerprint(row) for row in review]
        primary = {fingerprint(row) for row in report.get('findings', [])}
        if ((report.get('execution') or {}).get('finding_selection') != POLICY or len(review) > MAX_REVIEW
                or len(set(fingerprints)) != len(fingerprints) or primary.intersection(fingerprints)):
            raise ValueError('Archived optional quote list violates policy bounds or uniqueness.')
        for row in review:
            citation = citations.get(row['citation'], {})
            if (citation.get('source_trace', {}).get('status') in NONPRIMARY
                    or citation.get('origin', '').endswith(('_abstract', '_metadata'))):
                raise ValueError('Archived optional quote is not a primary source span.')
    for finding in [*report.get('findings', []), *([supplemental] if supplemental else []), *review]:
        citation = citations.get(finding['citation'])
        if not citation or citation['source_id'] != finding['source_id']:
            raise ValueError('Archived finding has no matching citation.')
        start, end = finding['start_offset'], finding['end_offset']
        if not citation['start_offset'] <= start < end <= citation['end_offset']:
            raise ValueError('Archived finding falls outside its cited passage.')
        source = sources[finding['source_id']]['text']
        if source[start:end] != finding['statement']:
            raise ValueError('Archived finding does not match its source span.')
    screen = report.get('claim_screen')
    if screen is not None:
        claim = report.get('reviewed_claim') or {}
        if not claim.get('claim_id') or claim['claim_id'] != screen.get('claim_id'):
            raise ValueError('Archived screening references a different claim.')
        for item in screen['items']:
            citation = citations.get(item['citation'])
            if (not citation or citation['source_id'] != item['source_id']
                    or citation.get('origin', '').endswith('_metadata')
                    or not citation['start_offset'] <= item['start_offset'] < item['end_offset'] <= citation['end_offset']
                    or sources[item['source_id']]['text'][item['start_offset']:item['end_offset']] != item['statement']):
                raise ValueError('Archived claim screening has an invalid evidence span.')
            context = item.get('context')
            if context is not None:
                if (not citation['start_offset'] <= context['start_offset'] <= item['start_offset']
                        or not item['end_offset'] <= context['end_offset'] <= citation['end_offset']
                        or sources[item['source_id']]['text'][context['start_offset']:context['end_offset']] != context['quote']):
                    raise ValueError('Archived claim screening has invalid source context.')
            elif screen['policy'] == 'deberta-context-v2':
                raise ValueError('Archived context screening is missing its source context.')
    proposals = [*report.get('hypotheses', []), *(item['candidate'] for item in
                 (report.get('critique') or {}).get('rejected_proposals', []))]
    for proposal in proposals:
        if 'design_review' in proposal:
            from .hypothesis_review import review_proposal
            if proposal['design_review'] != review_proposal(proposal, report['citations']):
                raise ValueError('Archived hypothesis design review differs from its recorded prerequisites.')
        if 'evidence_id' not in proposal:
            continue
        from .local_reasoner import evidence_spans
        offered = evidence_spans(report['citations']).get(proposal['evidence_id'])
        if (not offered or offered['citation'] != proposal['citation'] or offered['text'] != proposal['basis_quote']
                or offered['start'] != proposal['start_offset'] or offered['end'] != proposal['end_offset']
                or citations[offered['citation']]['source_id'] != proposal['source_id']):
            raise ValueError('Archived proposal differs from its selected evidence span.')
    if 'evidence_comparison' in report:
        from .study_identifiers import compare_evidence
        expected = compare_evidence(report['findings'], report['citations'], report['question'])
        if report['evidence_comparison'] != expected:
            raise ValueError('Archived comparison does not match the verified findings.')
    from . import quantity_review
    policy = (report.get('execution') or {}).get('quantity_review')
    recorded = [step for step in report.get('evidence_next_steps', []) if step.get('code') == quantity_review.POLICY]
    if policy or recorded:
        if policy != quantity_review.POLICY or recorded != quantity_review.review_steps(report):
            raise ValueError('Archived quantity checks do not reproduce from the original spans.')
    return export_markdown(bundle['saved_markdown'], report, [])


def verify_findings(bundle):
    """Rerun extraction over archived passages using the current local models."""
    replay_markdown(bundle)
    from .study_ranker import SELECTORS
    from .agents import extract
    from .retrieval import DENSE, RERANKER_MODEL

    report = bundle['report']
    original = report.get('findings', [])
    execution = report.get("execution") or {}
    policy = execution.get("finding_selection")
    selector = SELECTORS.get(policy)
    learned = selector is not None
    from . import evidence_review_reserve
    review_match = None
    if policy == evidence_review_reserve.POLICY and 'review_candidates' in report:
        rerun, extra = evidence_review_reserve.select(report['citations'], report['question'], include_review=True)
        review_match = extra == report['review_candidates']
    elif learned:
        rerun = selector[0](report['citations'], report['question'])
    else:
        rerun = extract(report['citations'], report['question'],
                        diversify=policy in {'study-diverse-v1', 'study-diverse-lexical-v2', 'study-diverse-lexical-v3', 'study-diverse-lexical-v4'},
                        rank_fallback=policy in {'study-diverse-lexical-v2', 'study-diverse-lexical-v3', 'study-diverse-lexical-v4'},
                        include_reported=policy in {'study-diverse-lexical-v3', 'study-diverse-lexical-v4'},
                        weight_passages=policy == 'study-diverse-lexical-v4')
    postprocessor = execution.get("finding_postprocessor")
    from . import compression_results, curing_results, curing_tables, measurement_audit
    if postprocessor == compression_results.POLICY:
        if not compression_results.scope(report["question"]):
            raise ValueError("Archived compression query is missing its test conditions.")
        rerun = compression_results.rank_findings(report["citations"], report["question"], rerun)
    elif postprocessor == compression_results.TREND_POLICY:
        if not compression_results.trend_scope(report["question"]):
            raise ValueError("Archived compression trend query is outside the supported scope.")
        rerun = compression_results.rank_trend_findings(report["citations"], report["question"], rerun)
    elif postprocessor == measurement_audit.POLICY:
        rerun = measurement_audit.rank_findings(report["citations"], rerun)
    elif postprocessor == curing_tables.POLICY:
        rerun = curing_tables.rank_findings(report["citations"], rerun)
    elif postprocessor == curing_results.POLICY:
        rerun = curing_results.rank_findings(report["citations"], rerun)
    elif postprocessor is not None:
        from . import space_review
        if postprocessor != space_review.FINDING_POLICY:
            raise ValueError("Unsupported archived finding postprocessor.")
        context = (report.get("reviewed_claim") or {}).get("fingerprint")
        if not isinstance(context, dict) or not space_review.can_rank_observations(context):
            raise ValueError("Archived Space ranking context is missing or incomplete.")
        rerun = space_review.rank_observation_findings(report["citations"], report["question"], rerun, context)
    fields = ('citation', 'source_id', 'statement', 'start_offset', 'end_offset', 'method')
    saved = [{key: item[key] for key in fields} for item in original]
    current = [{key: item[key] for key in fields} for item in rerun]
    recorded_model = (report.get('execution') or {}).get('finding_reranker') or {}
    recorded_hash = recorded_model.get('snapshot_sha256')
    current_hash = DENSE.reranker_artifact_hash if any(
        item['method'] == 'context-weighted-sentence-reranker-v2' for item in rerun
    ) else None
    identity_verified = bool(recorded_hash and current_hash and recorded_hash == current_hash
                             and recorded_model.get('model') == RERANKER_MODEL)
    if learned:
        recorded_hash = report['execution'].get('selector_sha256')
        current_hash = selector[1]()[1]
        identity_verified = current_hash == recorded_hash
    identity_mismatch = (learned or bool(recorded_hash)) and not identity_verified
    return {
        'match': saved == current and not identity_mismatch and review_match is not False,
        **({'review_candidates_match': review_match} if review_match is not None else {}),
        'saved_count': len(saved),
        'rerun_count': len(current),
        'saved': saved,
        'rerun': current,
        'scope': 'Extraction from archived cited passages with current local models. Retrieval and reasoning are not rerun.',
        'model_identity_verified': identity_verified,
        'recorded_model_sha256': recorded_hash,
        'current_model_sha256': current_hash,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('bundle', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--check-findings', action='store_true',
                        help='Compare current evidence extraction with the archived findings.')
    args = parser.parse_args()
    try:
        with args.bundle.open('rb') as stream:
            encoded = stream.read(MAX_BUNDLE_BYTES + 1)
        if len(encoded) > MAX_BUNDLE_BYTES:
            raise ValueError('Replay bundle exceeds size limit.')
        bundle = json.loads(encoded)
        rendered = replay_markdown(bundle)
        if args.check_findings:
            comparison = verify_findings(bundle)
            print(json.dumps(comparison, indent=2))
            if not comparison['match']:
                raise ValueError('Evidence extraction differs from the saved findings.')
        with args.output.open('x', encoding='utf-8') as output:
            output.write(rendered)
    except (OSError, TypeError, ValueError, KeyError, AttributeError) as exc:
        parser.exit(1, f'Replay failed: {exc}\n')


if __name__ == '__main__':
    main()
