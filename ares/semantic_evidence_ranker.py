"""Opt-in exact evidence extraction using a prepared local CPU cross-encoder."""

import hashlib
import math

from .agents import DIRECTION, PLANNED_RESULT, REPORTED_RESULT, finding_candidates, select_findings
from .source_trace import NONPRIMARY

POLICY = 'semantic-evidence-context-v1'


def load_model():
    from .retrieval import DENSE

    digest = DENSE.reranker_identity()
    return None, hashlib.sha256(POLICY.encode() + bytes.fromhex(digest)).hexdigest()


def _context(citation, finding):
    text = citation['quote']
    left = finding['start_offset'] - citation['start_offset']
    right = finding['end_offset'] - citation['start_offset']
    start = text.rfind('\n\n', 0, left)
    start = start + 2 if start >= 0 else 0
    end = text.find('\n\n', right)
    end = end if end >= 0 else len(text)
    return (finding['source_id'], citation['start_offset'] + start,
            citation['start_offset'] + end), text[max(start, left - 200):min(end, right + 200)][:1000]


def eligible_candidates(citations, question):
    """Return bounded original-source spans before neural ranking."""
    primary = [c for c in citations if not c.get('origin', '').endswith(('_metadata', '_abstract'))
               and c.get('source_trace', {}).get('status') not in NONPRIMARY]
    candidates = [f for f in finding_candidates(primary, question, require_query_term=False)
                  if not f['statement'].endswith('?') and (
                      not PLANNED_RESULT.search(f['statement'])
                      or REPORTED_RESULT.search(f['statement']) or DIRECTION.search(f['statement']))]
    return primary, candidates


def _rank(citations, question):
    from .retrieval import DENSE

    primary, candidates = eligible_candidates(citations, question)
    if not candidates:
        return primary, []
    by_label = {c['label']: c for c in primary}
    contexts = [_context(by_label[f['citation']], f) for f in candidates]
    inputs = list(dict.fromkeys([f['statement'] for f in candidates] + [s for _, s in contexts]))
    values = DENSE.rerank(question, inputs)
    if len(values) != len(inputs) or not all(math.isfinite(float(v)) for v in values):
        raise ValueError('Local evidence reranker returned invalid scores')
    scores = dict(zip(inputs, map(float, values), strict=True))
    ranked = sorted(
        ((dict(f, method=POLICY, selection_score=.65 * scores[f['statement']] + .35 * scores[text]),
          key, scores[text])
         for f, (key, text) in zip(candidates, contexts, strict=True)),
        key=lambda pair: -pair[0]['selection_score'],
    )
    # Do not spend all review slots on neighbouring sentences in the same context.
    chosen, repeated, seen = [], [], set()
    for row in ranked:
        context = row[1]
        (repeated if context in seen else chosen).append(row)
        seen.add(context)
    return primary, chosen + repeated


def extract(citations, question):
    primary, ordered = _rank(citations, question)
    return select_findings([item for item, _, _ in ordered], primary, diversify=True)
