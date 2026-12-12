"""Read-time disclosures without changing the immutable saved report."""


def curing_table_lines(table):
    heading = f'{table["label"]} ({table["id"]}): {table["specimen"].upper()}'
    if table.get("row"):
        heading += f', logical row {table["row"]}'
    lines = [heading + "."]
    if table.get("bulk_dose"):
        lines.append(f'Fiber dose: {table["bulk_dose"]} by bulk volume.')
    for age, cell in sorted(table["values"].items(), key=lambda pair: int(pair[0])):
        location = f'row {cell["row"]}, ' if cell.get("row") else ""
        lines.append(f'  {age} days: {cell["value"]} MPa, {location}column {cell["column"]}.')
    lines.append(f'Archived article XML SHA-256: {table["archive_sha256"]}.')
    return lines


def export_markdown(saved, payload, changed, review_links_changed=False, *, reclassified=()):
    lines=[]
    if changed:
        lines += ['> WARNING: Source reviews changed after this report was saved.',
                  '> This historical report may rely on retracted or excluded evidence. Run research again before relying on it.',
                  '> Affected source IDs: '+', '.join(sorted(set(changed))), '']
    if reclassified:
        lines += ['> WARNING: A cited or reviewed source is now registered as a project draft.',
                  '> Rerun the claim before relying on this historical report.', '']
    if review_links_changed:
        lines += ['> WARNING: Reviewed evidence was added after this assessment. Run research again to include it.', '']
    lines += [saved, '']
    from .review_quote_export import optional_quote_lines, optional_quote_projection
    lines += optional_quote_lines(optional_quote_projection(
        payload, stale=bool(changed or reclassified or review_links_changed)))
    traces = [c for c in payload.get('citations', []) if c.get('source_trace')]
    if traces:
        lines += ['## Source provenance', '']
        for citation in traces:
            kind = citation['source_trace']['status']
            label = kind.replace('_', ' ')
            lines.append(f"- [{citation['label']}] {label}."
                         + (" Discovery context only until the original is verified."
                            if kind in {'abstract_only', 'catalogue_record', 'original_unverified'} else ""))
        lines += ['']
    tables = [citation for citation in payload.get('citations', []) if citation.get('curing_table')]
    if tables:
        lines += ['## Archived table evidence', '']
        for citation in tables:
            lines += [f"[{citation['label']}] {citation['url']}", *curing_table_lines(citation['curing_table']), '']
    pairs = (payload.get("retrieval") or {}).get("paired_body_results", [])
    if pairs:
        lines += ["## Article body measurements requiring review", "",
                  "Check the cohort and both devices before inferring direction. "
                  "These additional spans come from the same cited studies.", ""]
        for pair in pairs:
            lines += [f"- [{pair['citation']}] Body characters {pair['start_offset']}–{pair['end_offset']} "
                      + " ".join(pair["quote"].split()), f"  Original SHA-256 {pair['archive_sha256']}"]
        lines += [""]
    steps = payload.get('evidence_next_steps', [])
    if steps:
        lines += ['## Evidence gaps and next actions', '']
        for step in steps:
            references = ' '.join(f'[{label}]' for label in step['citations'])
            lines += [f"- {step['observed']}" + (f' {references}' if references else ''),
                      f"  Next: {step['action']}"]
            if step.get('target'):
                lines += [f"  Look for: {step['target']}."]
        lines += ['']
    feedback = (payload.get('retrieval') or {}).get('applied_feedback', [])
    if feedback:
        lines += ['## Relevance feedback applied during retrieval', '']
        for vote in feedback:
            judgment = 'useful' if vote['relevant'] else 'not relevant'
            lines += [f"- Source {vote['source_id']} · {judgment} · review {vote['review_id']} · {vote['reviewed_at']}"]
    screen = payload.get('claim_screen')
    if screen:
        lines += ['## Automated claim screening', '', 'Claim: ' + payload['reviewed_claim']['statement'],
                  'Status: ' + screen['status'].replace('_', ' '),
                  'Machine suggestions for human review. The assessment uses reviewer-entered evidence.',
                  'Model revision: ' + screen['revision'], '']
        for item in screen['items']:
            lines += [f"- [{item['citation']}] {item['signal'].replace('_', ' ')} · characters "
                      f"{item['start_offset']}–{item['end_offset']}: {item['statement']}"]
            if item.get("reason", "").endswith("_review_required"):
                lines.append("  Withheld for review of " + item["reason"].removesuffix("_review_required").replace("_", " ") + ".")
            if item.get('context'):
                context = item['context']
                lines += [f"  Model context, characters {context['start_offset']}–{context['end_offset']}",
                          context['quote']]
    reviewed = payload.get('reviewed_claim')
    if reviewed:
        lines += ['## Reviewed claim assessment', '', reviewed['statement'],
                  f"{reviewed['assessment'].capitalize()} based on reviewer-entered evidence. {reviewed['reason']}",
                  'Study identifiers do not verify independence.']
        dependency = reviewed.get('study_dependency_audit') or {}
        if dependency.get('schema_version') == 'exact-reviewed-dependency-v2':
            if dependency.get('truncated'):
                lines += ['Review links exceeded the study-dependency audit limit.']
            elif dependency.get('candidates'):
                count = len(dependency['candidates'])
                lines += [f'Shared source identifiers or archive hashes: {count} linked groups to review.',
                          'Linked sources are not additional independent evidence. Unlinked sources may still depend on one another.']
        for item in reviewed['evidence']:
            eligibility = ', '.join(item['exclusions']) or 'eligible'
            lines += ['', f"- {item['title']} ({item['stance']}, {eligibility})",
                      item['url'], item['quote'], item['rationale'],
                      f"Review {item['id']} · characters {item['start_offset']}–{item['end_offset']} · SHA-256 {item['digest']}"]
            if item['quote_truncated']:
                lines += ['Showing the first 2,000 characters of the linked span.']
            if item['context']['fields']:
                lines += ['Context fields: ' + ', '.join(item['context']['fields'])]
        lines += ['']
    lines += ['## Model and proposal review disclosures', '',
              'Exact quotations establish provenance, not scientific truth. No experiment or scientific validation is implied.', '']
    reasoner=payload.get('reasoner') or {}
    lines += ['Local reasoning status: '+reasoner.get('status','not recorded')]
    if reasoner.get('reason'):lines += ['Reason: '+reasoner['reason']]
    if reasoner.get('retry'):
        lines += ['One model correction attempt followed a potential opposition; the result remains scientifically unvalidated.']
    lines += ['- '+x for x in reasoner.get('critic_warnings',[])]
    for note in (payload.get('critique') or {}).get('comparison_notes', []):
        lines += [f"Evidence comparison [{note['left']}] / [{note['right']}]: " + note['reason'].replace('_', ' ')]
    for pair in (payload.get('critique') or {}).get('potential_disagreements',[]):
        lines += ['', '### Potential evidence disagreement — requires review',
                  f"[{pair['left']}] / [{pair['right']}]: {pair['reason']}"]
        if pair.get('left_statement'):lines += [pair['left_statement']]
        if pair.get('right_statement'):lines += [pair['right_statement']]
        if pair.get('same_study_identifier'):lines += ['Both citations share a study identifier; do not count them as independent studies.']
        for comparison in pair.get('reported_exposure_comparison', []):
            field = comparison['field'].replace('_', ' ')
            first, second = comparison['left'], comparison['right']
            lines += [f"- Reported {field} {comparison['state']}: "
                      f"{first['quote']} (characters {first['start_offset']}–{first['end_offset']}) "
                      f"vs. {second['quote']} (characters {second['start_offset']}–{second['end_offset']})."]
        context = pair.get('reviewed_context')
        if context:
            lines += [f"Reviewed context: {context['state']}. {context['reason']}"]
            if context['fields']:
                lines += ['Context fields: ' + ', '.join(context['fields'])]
            if context['review_ids']:
                lines += ['Evidence review IDs: ' + ', '.join(context['review_ids'])]
        lines += ['- '+question for question in pair.get('review_questions',[])]
    for item in (payload.get('critique') or {}).get('rejected_proposals',[]):
        lines += ['', '### Rejected model proposal', item['candidate'].get('statement','Statement not recorded')]
        lines += ['- '+x for x in item['check'].get('reasons',[])]
    for proposal in payload.get('hypotheses',[]):
        lines += ['', '### Follow-up proposal — requires review', proposal['statement'],
                  'Evidence citation: '+proposal.get('citation','not recorded'),
                  'Basis quote: '+proposal.get('basis_quote','not recorded'),
                  'Mechanism: '+proposal.get('mechanism','not established'),
                  'Falsification: '+proposal.get('falsification','not established')]
        review = proposal.get('design_review')
        if review:
            lines += [
                'Design review: independent expert review required. No experiment has been executed.',
                'Original evidence anchors: ' + str(len(review['anchors'])) + '.',
                'Confirm a discriminating prediction, measurement and controls, independent units, '
                'a justified decision threshold and power, and safety and permissions.',
            ]
        if proposal.get('evidence_id'):
            lines += [f"Model-selected sentence {proposal['evidence_id']} · characters "
                      f"{proposal['start_offset']}–{proposal['end_offset']}. Citation resolved by ARES."]
        screen = proposal.get('prior_art')
        if screen:
            lines += [f"Literature title screen: {screen['status'].replace('_', ' ')}.",
                      screen['scope'], 'Novelty remains unverified.']
            search = screen.get('topic_search')
            if search:
                lines += [f"Topic search: {search['status'].replace('_', ' ')}."]
                if search.get('query'):
                    lines += [f"Query: {search['query']}", f"Bibliographic titles returned: {search['records']}."]
            if screen.get('publication_cutoff'):
                lines += [f"Publication cutoff (UTC date, exclusive): {screen['publication_cutoff']}."]
            for match in screen['matches']:
                dated = (f" · Published {match['publication_date']} · {match['publication_id']}"
                         if match.get('publication_date') else '')
                lines += [f"- {match['title']} · {match['url']}{dated}"]
            for lead in screen.get('unverified_leads', []):
                reason = lead['unverified_reason'].replace('_', ' ')
                lines += [f"- Unverified bibliographic lead ({reason}): {lead['title']} · {lead['url']}"]
        experiment = proposal.get('experiment_plan')
        if experiment:
            lines += ['Experiment proposal: ' + experiment['design']]
            contrast = experiment.get('contrast')
            if contrast:
                field = contrast['field'].replace('_', ' ')
                lines += [f"Proposed contrast: {field}, {contrast['left']['quote']} vs. {contrast['right']['quote']}."]
            for item in experiment.get('matching_reported_conditions', []):
                field = item['field'].replace('_', ' ')
                lines += [f"Matching reported {field}: {item['left']['quote']} and {item['right']['quote']}."]
            if experiment.get('controls'):
                lines += [experiment['controls']]
            lines += ['- ' + item for item in experiment['required_inputs']]
            if experiment.get('reason'):
                lines += ['Sample size pending. ' + experiment['reason']]
        for reference in proposal.get('evidence_refs', []):
            lines += [f"- [{reference['citation']}] Characters {reference['start_offset']}–{reference['end_offset']}: "
                      + reference['statement']]
        check=proposal.get('consistency_check') or {}
        direction=check.get('direction_check') or {}
        lines += ['Direction check: '+direction.get('status','not recorded'),
                  'Passing deterministic rules is not scientific approval. Context remains unverified.']
        lines += ['- '+x for x in check.get('limitations',[])]
    return '\n'.join(lines)+'\n'
