"""Evaluator-only same-snapshot fallback for sparse baseline retrieval."""

from ares import retrieval
from ares.source_trace import ARCHIVES, NONPRIMARY, load_trace
from scripts.lexical_coverage_candidate import nonoverlapping

POLICY = 'sparse-dense-append-v1'
SPARSE_BELOW = 6
DENSE_PROBE = 5
EXTRA_LIMIT = 2
ORIGINS = ARCHIVES | {'user_supplied'}


def supplement(db, project_id, baseline, details, dense_order, limit):
    run = {'policy': POLICY, 'added': 0}
    if not baseline or not (details.get('mode') == 'hybrid' and details.get('reranked')):
        return baseline, dict(run, outcome='no_hybrid_baseline')
    if len(baseline) >= min(SPARSE_BELOW, limit):
        return baseline, dict(run, outcome='not_sparse')
    anchor = baseline[0]
    origin = anchor.get('origin')
    if origin not in ORIGINS or any(p['source_id'] != anchor['source_id'] for p in baseline):
        return baseline, dict(run, outcome='out_of_scope')
    if load_trace(db, anchor['source_id'], origin, anchor.get('license_status'), {})['status'] in NONPRIMARY:
        return baseline, dict(run, outcome='excluded_provenance')
    room = min(EXTRA_LIMIT, limit - len(baseline))
    existing = {p['id'] for p in baseline}
    columns = ('url', 'digest', 'license_status', 'retrieved_at', 'title', 'study_id', 'origin', 'review_version')
    provenance = {field: anchor[field] for field in columns}
    rows = []
    # The original retriever's trace is already project/active/draft scoped.
    # Reuse original index rows from the same snapshot, not generated windows.
    for sid, left, right in dense_order[:DENSE_PROBE]:
        if sid != anchor['source_id']:
            continue
        row = db.execute('SELECT * FROM passages WHERE project_id=? AND source_id=? '
                         'AND start_offset=? AND end_offset=?', (project_id, sid, left, right)).fetchone()
        if row is not None and row['id'] not in existing:
            rows.append(dict(row, **provenance, coverage_origin=POLICY))
    appended = []
    for window in retrieval.expand_passages(db, rows):
        if len(appended) >= room:
            break
        if nonoverlapping(window, (*baseline, *appended)):
            appended.append(window)
    return baseline + appended, dict(run, added=len(appended),
                                     outcome='supplemented' if appended else 'no_distinct_window')


def wrapped_hybrid_search(original):
    """Used only by the disposable evaluator, not registered in application settings."""
    def search(storage, db, project_id, question, limit=8, *, diversify=False, **kwargs):
        dense_order = ()
        external_trace = kwargs.pop('trace', None)

        def observe(stage, coordinates):
            nonlocal dense_order
            if stage == 'dense_before_threshold':
                dense_order = coordinates[:DENSE_PROBE]
            if external_trace is not None:
                external_trace(stage, coordinates)

        baseline, details = original(storage, db, project_id, question, limit, diversify=diversify,
                                     trace=observe, **kwargs)
        if not diversify:
            return baseline, details
        chosen, audit = supplement(db, project_id, baseline, details, dense_order, limit)
        return chosen, dict(details, coverage_experiment=audit)
    return search
