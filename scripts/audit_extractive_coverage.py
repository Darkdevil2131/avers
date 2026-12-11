"""Locate extractive-answer coverage losses in locked, real-paper ranking receipts.

This is a lexical diagnostic, not a test of scientific correctness. It does
not run a model or use annotations when selecting evidence.
"""

import argparse
from collections import Counter
import json
from pathlib import Path
import re

from ares.semantic_evidence_ranker import eligible_candidates
from scripts.audit_answer_reader import BASE, DOC_NAMES, audit, digest, keys, paper_case, read_artifact, require
from scripts.qasper_workload import SHA256, read_papers


def occurrences(text, phrase):
    """Find original coordinates without normalizing the coordinate system."""
    parts = phrase.split()
    if not parts:
        return []
    pattern = r'\s+'.join(re.escape(part) for part in parts)
    if parts[0][0].isalnum():
        pattern = r'(?<!\w)' + pattern
        if parts[0][0].isdigit():
            pattern = r'(?<!\d[.,])' + pattern
    if parts[-1][-1].isalnum():
        pattern += r'(?!\w)'
        if parts[-1][-1].isdigit():
            pattern += r'(?![.,]\d)'
    return [m.span() for m in re.finditer(pattern, text, re.IGNORECASE)]


def aligned_groups(case, annotations):
    """Bind each answer's fragments to that same annotator's evidence."""
    text = case['source']['text']
    groups, label_count = [], 0
    for ann in annotations:
        spans = ann.get('extractive_spans') or []
        phrases = {tuple(span.casefold().split()): span for span in spans if isinstance(span, str) and span.strip()}
        if not phrases:
            continue
        label_count += 1
        if ann.get('unanswerable') is True or ann.get('yes_no') is not None:
            continue
        gold = {p.strip() for p in ann.get('evidence') or [] if isinstance(p, str)}
        windows = [(a, b) for a, b in case['gold_spans'] if text[a:b] in gold]
        offsets = [
            [(a, b) for a, b in occurrences(text, phrase)
             if any(left <= a < b <= right for left, right in windows)]
            for phrase in phrases.values()
        ]
        # A partial alignment is not a complete answer; do not let a different
        # annotator's fragments or an unannotated occurrence fill the gap.
        if all(offsets):
            groups.append(offsets)
    return label_count, groups


def covers(groups, windows):
    """One annotation must be complete; one fragment cannot straddle windows."""
    return any(all(any(left <= a < b <= right for left, right in windows for a, b in offsets)
                   for offsets in group)
               for group in groups)


def by_selection(groups, selected, cited, eligible_single, eligible):
    first = bool(selected and covers(groups, selected[:1]))
    single = any(covers(groups, [span]) for span in selected)
    combined = covers(groups, selected)
    if first:
        stage = 'complete_first'
    elif single:
        stage = 'complete_quote_ranked_lower'
    elif combined:
        stage = 'complete_only_across_quotes'
    elif eligible_single:
        stage = 'eligible_complete_quote_not_selected'
    elif eligible:
        stage = 'eligible_fragments_only'
    elif cited:
        stage = 'lost_at_candidate_eligibility'
    else:
        stage = 'not_in_locked_citations'
    return {'stage': stage, 'first': first, 'any_single': single, 'combined': combined}


def coverage(case, annotations, archived, arms):
    label_count, groups = aligned_groups(case, annotations)
    if not groups:
        return {'annotation_status': 'extractive_not_aligned' if label_count else 'no_extractive_label',
                'extractive_annotations': label_count, 'aligned_annotations': 0}
    text, source_id = case['source']['text'], case['paper_id']
    windows = [(a, b) for a, b, _ in archived]
    citations = [dict(label=f'S{i + 1}', source_id=source_id, origin='user_supplied',
                      start_offset=a, end_offset=b, quote=text[a:b])
                 for i, (a, b) in enumerate(windows)]
    _, candidates = eligible_candidates(citations, case['question'])
    spans = []
    for candidate in candidates:
        a, b = candidate['start_offset'], candidate['end_offset']
        require(any(left <= a < b <= right for left, right in windows)
                and text[a:b] == candidate['statement'], 'Non-exact reconstructed candidate')
        spans.append((a, b))
    require(all(set(keys(row)) <= set(spans) for row in arms.values()),
            'Archived selection does not match the current eligibility implementation')
    cited, eligible = covers(groups, windows), covers(groups, spans)
    complete = sorted({(a, b) for a, b in spans if covers(groups, [(a, b)])})
    eligible_single = bool(complete)
    outcomes = {name: by_selection(groups, keys(row), cited, eligible_single, eligible)
                for name, row in arms.items()}
    return {'annotation_status': 'aligned', 'extractive_annotations': label_count,
            'aligned_annotations': len(groups), 'complete_in_citations': cited,
            'complete_across_eligible_quotes': eligible, 'complete_in_one_eligible_quote': eligible_single,
            'complete_candidate_coordinates': [[a, b, digest(text[a:b])] for a, b in complete],
            'arms': outcomes}


def measure(report, receipt_sha, papers):
    summary = audit(report, receipt_sha, papers)
    mode = summary['mode']
    rows, counts, difference, stages = [], Counter(), Counter(), {name: Counter() for name in (BASE, mode)}
    for meta, baseline, changed in zip(report['cohort'], report['cases'][BASE], report['cases'][mode], strict=True):
        case, _ = paper_case(papers, meta)
        qa, = (q for q in papers[case['paper_id']]['qas'] if q['question_id'] == case['question_id'])
        outcomes = coverage(case, [a['answer'] for a in qa['answers']], baseline['citation_coordinates'],
                            {BASE: baseline, mode: changed})
        counts[outcomes['annotation_status']] += 1
        if outcomes['annotation_status'] == 'aligned':
            for name, fields in outcomes['arms'].items():
                stages[name][fields['stage']] += 1
            for metric in ('first', 'any_single', 'combined'):
                change = int(outcomes['arms'][mode][metric]) - int(outcomes['arms'][BASE][metric])
                if change:
                    difference[metric + ('_gains' if change > 0 else '_losses')] += 1
            for metric in ('complete_in_citations', 'complete_across_eligible_quotes', 'complete_in_one_eligible_quote'):
                counts[metric] += int(outcomes[metric])
        rows.append({'paper_id': case['paper_id'], 'question_id': case['question_id'],
                     'question_sha256': digest(case['question']), **outcomes})
    return {key: summary[key] for key in ('mode', 'split', 'source_receipt_sha256', 'questions_verified',
                                          'scores_verified')} | {
        'counts': dict(counts), 'stages': {key: dict(value) for key, value in stages.items()},
        'paired_changes': {f'{metric}_{kind}': difference[f'{metric}_{kind}']
                           for metric in ('first', 'any_single', 'combined') for kind in ('gains', 'losses')},
        'cases': rows}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    parser.add_argument('receipts', nargs='+', type=Path)
    args = parser.parse_args()
    papers = read_papers()
    reports = [measure(*read_artifact(path, DOC_NAMES), papers) for path in args.receipts]
    with args.output.open('x', encoding='utf-8') as file:
        json.dump({'dataset': 'QASPER v0.3 test', 'dataset_sha256': SHA256,
                   'scope': 'Locked citation replay; exact annotated fragments, not complete scientific answers.',
                   'reports': reports}, file, indent=2)
        file.write('\n')
    for report in reports:
        print(json.dumps({k: v for k, v in report.items() if k != 'cases'}, sort_keys=True))


if __name__ == '__main__':
    main()
