"""Keep the primary evidence order while reserving a slot for a wider exact match."""

from functools import lru_cache
import hashlib

POLICY = 'study-v2-anchored-backfill-v1'
TIER = 'supplemental_snapshot_passage'


@lru_cache(maxsize=1)
def load_model():
    from .study_ranker import load_model as primary_model

    weights, digest = primary_model()
    return weights, hashlib.sha256(bytes.fromhex(digest) + POLICY.encode()).hexdigest()


def extract(citations, question):
    from .study_ranker import extract as primary_rank

    primary = [c for c in citations if not c.get(TIER)]
    extra = [c for c in citations if c.get(TIER)]
    main = primary_rank(primary, question)
    if not primary or not extra:
        return main
    # The worker marks only same-snapshot extras. Fail closed if replay
    # cannot verify this structural relationship from the supplied citations.
    source_ids = {c['source_id'] for c in primary}
    if len(source_ids) != 1 or any(c['source_id'] not in source_ids for c in extra):
        raise ValueError('Supplemental evidence must share the single primary snapshot')
    earlier = {(f['source_id'], f['statement']) for f in main}
    supplements = [f for f in primary_rank(extra, question)
                   if (f['source_id'], f['statement']) not in earlier]
    if not supplements:
        return main
    return main[:2] + [dict(supplements[0], method=POLICY)]


def reasoner_context(citations, findings):
    """Bound model input to two primary citations plus the selected supplement."""
    from .source_trace import NONPRIMARY

    selected = {f['citation'] for f in findings if f['method'] == POLICY}
    if not selected:
        return citations, None
    primary = [c for c in citations if not c.get(TIER)
               and not c.get('origin', '').endswith('_metadata')]
    supplemental = next((c for c in citations if c['label'] in selected and c.get(TIER)
                         and c.get('source_trace', {}).get('status') not in NONPRIMARY), None)
    if supplemental is None or not primary:
        return citations, None
    return primary[:2] + [supplemental], supplemental['label']
