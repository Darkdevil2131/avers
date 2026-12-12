"""Offline development experiment. Return a permutation, never change a saved run.

Use with verified report replays and the existing offline scorer. An extra
body lead outside the selected findings can never become a ranked quote.
"""
from ares.quantity_review import review_steps


def body_order(report):
    """Consider one uniquely scoped calculation among the first three only."""
    findings = report['findings'][:3]
    original = list(range(len(findings)))
    if len(findings) < 2 or len({f['source_id'] for f in findings}) != 1:
        return original
    # Exclude paired leads outside the selected citation windows. Avoid
    # promoting a match based on whether the arithmetic agrees with a claim.
    checks = review_steps(dict(report, findings=findings, retrieval={}))
    if len(checks) != 1:
        return original
    check, = checks
    matches = [i for i, f in enumerate(findings)
               if f['citation'] in check['citations'] and f['statement'] == check['quote']
               and f['start_offset'] == check['start_offset'] and f['end_offset'] == check['end_offset']]
    if len(matches) != 1:
        return original
    index, = matches
    return [index, *(i for i in original if i != index)]
