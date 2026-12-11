"""Verify reader-ranking changes against archived QASPER text, offline only."""

import argparse
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
from zipfile import ZipFile

from scripts.qasper_workload import SHA256, read_papers, select_cases

MAX_BYTES = 2_000_000
BASE = 'hybrid_semantic_selector'
DOC_NAMES = {'answer-span-results.json', 'answer-order-results.json'}
POLICIES = {'answer-span': 'extractive-answer-anchor-v1',
            'answer-order': 'extractive-answer-first-v1'}


def sha(data):
    return hashlib.sha256(data).hexdigest()


def digest(text):
    return sha(text.encode())


def require(ok, text):
    if not ok:
        raise ValueError(text)


def read_artifact(path, names):
    with ZipFile(path) as archive:
        entries = archive.infolist()
        require(len(entries) == 1 and entries[0].filename in names
                and 0 < entries[0].file_size <= MAX_BYTES, 'Artifact envelope is not the expected bounded JSON')
        with archive.open(entries[0], 'r') as item:
            data = item.read(MAX_BYTES + 1)
    require(len(data) <= MAX_BYTES, 'Artifact is oversized')
    return json.loads(data), sha(data)


def measure_flags(case, row):
    text = case['source']['text']
    citations = row['citation_coordinates']
    for left, right, h in citations:
        require(0 <= left < right <= len(text) and digest(text[left:right]) == h,
                'Archived citation hash or span differs from canonical source')
    choices = row['selected_spans']
    require(len(choices) <= 3, 'Too many primary findings')
    hits = []
    for finding in choices:
        left, right = finding['start_offset'], finding['end_offset']
        require(any(a <= left < right <= b for a, b, _ in citations)
                and digest(text[left:right]) == finding['statement_sha256'],
                'Archived finding hash or span differs from a verified citation')
        hit = any(a <= left < right <= b for a, b in case['gold_spans'])
        require(hit is finding['annotated_match'], 'Archived match does not reproduce against the labels')
        hits.append(hit)
    any_hit, first = any(hits), bool(hits and hits[0])
    require(any_hit is row['any'] and first is row['first'],
            'Archived match summary does not reproduce against the labels')
    return first, any_hit


def normalized(text):
    return ' '.join(text.casefold().split())


def phrase_support(quotes, extractive):
    """A lexical diagnostic, never an answer- or claim-correctness score."""
    haystacks = [normalized(q) for q in quotes]
    lists = [sorted({normalized(span) for span in group if span.strip()}) for group in extractive]
    counts = []
    for spans in filter(None, lists):
        found = sum(any(re.search(r'(?<!\w)' + re.escape(span) + r'(?!\w)', q) for q in haystacks)
                    for span in spans)
        counts.append({'matched_phrases': found, 'annotated_phrases': len(spans)})
    return counts


def paper_case(papers, meta):
    paper_id, question_id = meta['paper_id'], meta['question_id']
    paper = papers[paper_id]
    qa = [q for q in paper['qas'] if q['question_id'] == question_id]
    require(len(qa) == 1, 'Expected one official question record')
    case = select_cases({paper_id: dict(paper, qas=qa)}, 1, topics=None)[0]
    require(digest(case['question']) == meta['question_sha256']
            and digest(case['source']['text']) == meta['text_sha256'],
            'Cohort lock does not match canonical question or document')
    raw = [a['answer'].get('extractive_spans') or [] for a in qa[0]['answers']]
    return case, [g for g in raw if g]


def keys(row):
    return [(r['start_offset'], r['end_offset']) for r in row['selected_spans']]


def replay(case, before, after, name, calibration):
    # Reconstruct the already-archived citation windows, not a fresh search.
    # The genuine paper text and all slice hashes were checked first.
    from ares import semantic_evidence_ranker as incumbent
    from scripts import answer_order_candidate, answer_span_candidate

    text = case['source']['text']
    source = case['paper_id']
    citations = [
        dict(label=f'S{i + 1}', source_id=source, study_id=source, origin='user_supplied',
             url=case['source']['url'], quote=text[a:b], digest=digest(text),
             start_offset=a, end_offset=b)
        for i, (a, b, _) in enumerate(before['citation_coordinates'])
    ]
    selector = answer_span_candidate if name == 'answer-span' else answer_order_candidate
    previous_artifact = os.environ.get('ARES_ANSWER_GUARD')
    with tempfile.TemporaryDirectory(prefix='ares-answer-reader-audit-') as d:
        path = Path(d) / 'answer-guard.json'
        path.write_text(json.dumps(calibration), encoding='utf-8')
        os.environ['ARES_ANSWER_GUARD'] = str(path)
        selector.load_model.cache_clear()
        try:
            previous = incumbent.extract(citations, case['question'])
            ranked = selector.extract(citations, case['question'], legacy_reference_anchors=True)
            guarded = selector.extract(citations, case['question'])
        finally:
            selector.load_model.cache_clear()
            if previous_artifact is None:
                os.environ.pop('ARES_ANSWER_GUARD', None)
            else:
                os.environ['ARES_ANSWER_GUARD'] = previous_artifact
    def offsets(findings):
        return [(f['start_offset'], f['end_offset']) for f in findings]
    reproduced = offsets(previous) == keys(before) and offsets(ranked) == keys(after)
    proposed = next((row for row in ranked if 'answer_anchor' in row), None) if reproduced else None
    anchor = proposed.get('answer_anchor') if proposed else None
    if anchor:
        left, right = anchor['start_offset'], anchor['end_offset']
        require(any(f['start_offset'] <= left < right <= f['end_offset'] for f in ranked),
                'Reader anchor was outside every selected exact finding')
        anchor = dict(anchor, text_sha256=digest(text[left:right]))
    def hit(row):
        return any(a <= row['start_offset'] < row['end_offset'] <= b for a, b in case['gold_spans'])

    return {'same_selected_offsets': reproduced, 'answer_anchor': anchor,
            'unresolved_reference_anchor': answer_span_candidate.anchor_is_reference(proposed) if proposed else None,
            'guarded_kept_incumbent': offsets(guarded) == keys(before),
            'guarded_kept_historical_candidate': offsets(guarded) == keys(after),
            'guarded_first': bool(guarded and hit(guarded[0])), 'guarded_any': any(hit(row) for row in guarded)}


def audit(report, archived_sha, papers, calibration=None):
    require(report['evaluated_archive_sha256'] == SHA256 and report['test_archive_sha256'] == SHA256,
            'Audit requires the pinned official QASPER test release')
    alternatives = set(report['cases']) - {BASE}
    require(len(alternatives) == 1 and alternatives <= POLICIES.keys(), 'Not a paired reader benchmark receipt')
    name = alternatives.pop()
    if calibration is not None:
        require(calibration['policy'] == POLICIES[name] and
                calibration['incumbent_sha256'] == report['selector_sha256'],
                'Calibration does not correspond to the paired benchmark selector')
    base, other = report['cases'][BASE], report['cases'][name]
    require(report['questions'] == len(base) == len(other) == len(report['cohort']),
            'Cohort size and paired receipt do not agree')
    changed, moves = [], 0
    totals = {left: Counter() for left in (BASE, name)}
    seen = set()
    for meta, x, y in zip(report['cohort'], base, other, strict=True):
        identifier = meta['paper_id'], meta['question_id']
        require(identifier == (x['paper_id'], x['question_id']) == (y['paper_id'], y['question_id'])
                and identifier not in seen, 'Question pairing or uniqueness mismatch')
        seen.add(identifier)
        case, labels = paper_case(papers, meta)
        require(x['citation_coordinates'] == y['citation_coordinates'],
                'Citations differ between selectors; not a ranking-only comparison')
        if name == 'answer-order':
            require(sorted(keys(x)) == sorted(keys(y)), 'Ordering variant removed or added a quote')
        else:
            require(keys(x)[:2] == keys(y)[:2], 'Last-slot variant altered the first two quotes')
        before, after = measure_flags(case, x), measure_flags(case, y)
        for label, (first, any_hit) in zip((BASE, name), (before, after), strict=True):
            totals[label]['first'] += int(first)
            totals[label]['any'] += int(any_hit)
        moves += keys(x) != keys(y)
        if before == after:
            continue
        text = case['source']['text']
        slot = 0 if name == 'answer-order' else 2
        require(len(keys(x)) > slot and len(keys(y)) > slot, 'Decisive replacement slot missing')
        changed.append({
            'paper_url': case['source']['url'], 'paper_id': meta['paper_id'],
            'question_id': meta['question_id'], 'question_sha256': meta['question_sha256'],
            'before_first': before[0], 'after_first': after[0], 'before_any': before[1], 'after_any': after[1],
            'displaced': x['selected_spans'][slot], 'promoted': y['selected_spans'][slot],
            'before_slot_phrase_support': phrase_support([text[slice(*keys(x)[slot])]], labels),
            'after_slot_phrase_support': phrase_support([text[slice(*keys(y)[slot])]], labels),
            **({'reader_replay': replay(case, x, y, name, calibration)} if calibration is not None else {}),
        })
    move_key = 'first_slot_moves' if name == 'answer-order' else 'last_slot_changes'
    require(moves == report['scores'][name][move_key], 'Reported move count does not match paired rows')
    for label, values in totals.items():
        for metric in ('first', 'any'):
            require(values[metric] == report['scores'][label][metric], 'Reported score does not match paired rows')
    for metric in ('first', 'any'):
        gains = sum(not e['before_' + metric] and e['after_' + metric] for e in changed)
        losses = sum(e['before_' + metric] and not e['after_' + metric] for e in changed)
        require(gains == report['scores'][name][metric + '_gains']
                and losses == report['scores'][name][metric + '_losses'],
                'Reported gains/losses do not match paired rows')
    return {'mode': name, 'split': report['split'], 'source_receipt_sha256': archived_sha,
            'questions_verified': len(base), 'changed_selections': moves,
            'scores_verified': {k: dict(v) for k, v in totals.items()}, 'decisive_cases': changed}


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('output', type=Path)
    cli.add_argument('receipt', nargs='+', type=Path)
    cli.add_argument('--span-guard', type=Path)
    cli.add_argument('--order-guard', type=Path)
    args = cli.parse_args()
    guards = {mode: read_artifact(path, {'answer-guard.json'})[0] if path else None
              for mode, path in [('answer-span', args.span_guard), ('answer-order', args.order_guard)]}
    papers = read_papers()
    results = []
    for path in args.receipt:
        report, archived_sha = read_artifact(path, DOC_NAMES)
        modes = set(report['cases']) - {BASE}
        guard = guards.get(next(iter(modes))) if len(modes) == 1 else None
        results.append(audit(report, archived_sha, papers, guard))
    with args.output.open('x', encoding='utf-8') as out:
        json.dump({'dataset': 'QASPER v0.3 test', 'dataset_sha256': SHA256,
                   'scope': 'Offline diagnosis of locked receipts. Paragraph and phrase counts are not scientific validity.',
                   'reports': results}, out, indent=2)
        out.write('\n')
    print(json.dumps([{'mode': r['mode'], 'split': r['split'], 'questions': r['questions_verified'],
                       'decisive_cases': len(r['decisive_cases'])} for r in results]))


if __name__ == '__main__':
    main()
