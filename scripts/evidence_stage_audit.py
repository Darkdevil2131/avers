"""Attribute misses to retrieval, capture/eligibility, or final ranking."""

from scripts.evaluate_question_context import match


def evidence_stage(case, citations, raw, eligible, findings):
    """Check exact paper coordinates; never use labels to modify a report."""
    source = case['source']['text']
    gold = case['gold_spans']

    def inspect(citation):
        start, end = citation['start_offset'], citation['end_offset']
        if not 0 <= start < end <= len(source) or citation['quote'] != source[start:end]:
            raise ValueError('Citation does not match the original paper')
        # Avoid crediting overlap with a few characters at a passage edge.
        return any(min(end, b) - max(start, a) >= 30 for a, b in gold)

    # Materialize to validate every offset even if an earlier item matched.
    retrieved = any(tuple(inspect(c) for c in citations))
    captured = any(tuple(match(case, f) for f in raw))
    available = any(tuple(match(case, f) for f in eligible))
    hits = [match(case, f) for f in findings]
    final = any(hits)
    if (available and not captured) or (captured and not retrieved) or (final and not available):
        raise ValueError('Exact evidence stages disagree')
    if not retrieved:
        return 'retrieval'
    if not captured:
        return 'capture'
    if not available:
        return 'eligibility'
    if not final:
        return 'top_three'
    return 'rank_one' if hits[0] else 'rank_two_or_three'
