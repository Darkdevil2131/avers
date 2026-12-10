"""Rejected third-slot experiment for offline evaluation only."""

import hashlib

from ares.agents import select_findings
from ares import semantic_evidence_ranker as incumbent

POLICY = 'semantic-context-reserve-v2'


def load_model():
    _, digest = incumbent.load_model()
    return None, hashlib.sha256(POLICY.encode() + bytes.fromhex(digest)).hexdigest()


def _identity(item):
    return item['source_id'], item['start_offset'], item['end_offset']


def reserve_findings(primary, ordered, baseline):
    """Keep the first two exact findings; consider one distinct high-context lead."""
    if len(baseline) < 2 or len({item['source_id'] for item in primary}) != 1:
        return [dict(item, method=POLICY) for item in baseline]
    anchors = baseline[:2]
    contexts_by_span = {_identity(item): context for item, context, _ in ordered}
    def novel(item, context):
        for anchor in anchors:
            if context == contexts_by_span[_identity(anchor)] or (
                max(item['start_offset'], anchor['start_offset']) <
                min(item['end_offset'], anchor['end_offset'])
            ):
                return False
        return True
    # ordering here only changes the third slot, never the anchor candidates
    alternative = next((item for item, context, _ in sorted(ordered, key=lambda row: -row[2])
                        if novel(item, context)), None)
    chosen = anchors + [alternative] if alternative is not None else baseline
    selected = select_findings(chosen, primary, diversify=True)
    return [dict(item, method=POLICY) for item in selected]


def extract(citations, question):
    primary, ordered = incumbent._rank(citations, question)
    baseline = select_findings([item for item, _, _ in ordered], primary, diversify=True)
    return reserve_findings(primary, ordered, baseline)
