"""Evaluator-only independent lexical pass over a represented source snapshot."""

import math

from ares import retrieval
from ares.source_trace import ARCHIVES, NONPRIMARY, load_trace

POLICY = 'snapshot-lexical-coverage-v1'
SEARCH_LIMIT = 32
SNAPSHOT_LIMIT = 16
RERANK_LIMIT = 12
RESERVED = 2
ORIGINS = ARCHIVES | {'user_supplied'}


def nonoverlapping(candidate, selected):
    # Avoid spending a slot on a window covering essentially the same text.
    left, right = candidate['start_offset'], candidate['end_offset']
    if right <= left:
        return False
    return all(
        candidate['source_id'] != other['source_id'] or
        4 * max(0, min(right, other['end_offset']) - max(left, other['start_offset']))
        < min(right - left, other['end_offset'] - other['start_offset'])
        for other in selected
    )


def recover(storage, db, project_id, question, baseline, details, *, limit,
            exclude_digest=None, exclude_draft_inputs=False):
    """Keep the leading passages; replace at most two weak same-snapshot tails."""
    status = {'policy': POLICY, 'candidates': 0, 'added': 0}
    if not baseline or not (details.get('mode') == 'hybrid' and details.get('reranked')):
        return baseline, dict(status, outcome='no_hybrid_baseline')
    first = baseline[0]
    origin = first.get('origin')
    if (limit < 3 or len(baseline) > limit or origin not in ORIGINS
            or len({p['source_id'] for p in baseline}) != 1):
        return baseline, dict(status, outcome='out_of_scope')
    if load_trace(db, first['source_id'], origin, first.get('license_status'), {})['status'] in NONPRIMARY:
        return baseline, dict(status, outcome='excluded_provenance')

    wider = storage.search(db, project_id, question, limit=SEARCH_LIMIT, per_snapshot=SNAPSHOT_LIMIT,
                           exclude_digest=exclude_digest, exclude_draft_inputs=exclude_draft_inputs)
    existing_ids = {p['id'] for p in baseline}
    exact = {(p['start_offset'], p['end_offset']) for p in baseline}
    source_rows = [p for p in wider if p['source_id'] == first['source_id'] and p['id'] not in existing_ids
                   and p['origin'] == origin and p['digest'] == first['digest']]
    expanded = retrieval.expand_passages(db, source_rows)
    candidates = [p for p in expanded if (p['start_offset'], p['end_offset']) not in exact
                  and nonoverlapping(p, baseline)][:RERANK_LIMIT]
    status['candidates'] = len(candidates)
    if not candidates:
        return baseline, dict(status, outcome='no_distinct_window')

    keep = max(1, limit - RESERVED)
    anchors, tail = baseline[:keep], baseline[keep:]
    # Score baseline tails and expanded candidates using the same inputs and
    # prepared local model. Failure cannot delete previously retrieved evidence.
    try:
        scores = [float(value) for value in
                  retrieval.DENSE.rerank(question, [p['text'] for p in (*tail, *candidates)])]
        if len(scores) != len(tail) + len(candidates) or not all(math.isfinite(value) for value in scores):
            raise ValueError('Invalid local coverage scores')
    except (ImportError, OSError, ValueError, RuntimeError, TypeError, OverflowError):
        return baseline, dict(status, outcome='reranker_unavailable')

    selected = list(anchors)
    best = sorted(zip(scores, (*tail, *candidates), strict=True), key=lambda row: -row[0])
    ids = {p['id'] for p in candidates}
    added = 0
    for score, row in best:
        if len(selected) >= limit:
            break
        if row['id'] not in ids:
            selected.append(row)
        elif added < RESERVED and nonoverlapping(row, selected):
            selected.append(dict(row, rerank_score=score, coverage_origin=POLICY))
            added += 1
    if not added:
        return baseline, dict(status, outcome='no_competitive_window')
    return selected, dict(status, added=added, outcome='supplemented')


def wrapped_hybrid_search(original):
    """Install only around a disposable evaluation; no application setting."""
    def search(storage, db, project_id, question, limit=8, *, diversify=False,
               backfill_sparse=False, exclude_digest=None, exclude_draft_inputs=False):
        baseline, details = original(storage, db, project_id, question, limit, diversify=diversify,
                                     backfill_sparse=backfill_sparse, exclude_digest=exclude_digest,
                                     exclude_draft_inputs=exclude_draft_inputs)
        if not diversify:
            return baseline, details
        chosen, trace = recover(storage, db, project_id, question, baseline, details, limit=limit,
                                exclude_digest=exclude_digest, exclude_draft_inputs=exclude_draft_inputs)
        return chosen, dict(details, coverage_experiment=trace)
    return search
