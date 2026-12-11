"""Recover exact lower-ranked quotes into a review-only queue, never a verdict."""

import hashlib
from pathlib import Path

from .agents import select_findings
from . import semantic_evidence_ranker as incumbent

POLICY = 'semantic-review-reserve-v1'
MAX_REVIEW = 2
FIELDS = ('citation', 'source_id', 'start_offset', 'end_offset', 'statement')


def load_model():
    _, digest = incumbent.load_model()
    return None, hashlib.sha256(Path(__file__).read_bytes() + bytes.fromhex(digest)).hexdigest()


def fingerprint(row):
    return ' '.join(row['statement'].casefold().split())


def select(citations, question, *, include_review=False):
    primary, ranked = incumbent._rank(citations, question)
    selected = select_findings([row for row, _, _ in ranked], primary, diversify=True)
    findings = [dict(finding, method=POLICY) for finding in selected]
    if (not include_review or not findings
            or len({c['source_id'] for c in primary}) != 1):
        return findings, []
    used_text = {fingerprint(finding) for finding in findings}
    used_contexts = set()
    review = []
    # The incumbent combines two different signals. Keep one strong standalone
    # sentence and one strong paragraph-backed sentence it didn't select.
    for score in (
        lambda entry: (entry[0]['selection_score'] - .35 * entry[2]) / .65,
        lambda entry: .7 * entry[2] + .3 * entry[0]['selection_score'],
    ):
        eligible = [entry for entry in ranked if fingerprint(entry[0]) not in used_text
                    and entry[1] not in used_contexts]
        if not eligible:
            break
        finding, context, _ = max(eligible, key=score)
        review.append({key: finding[key] for key in FIELDS})
        used_text.add(fingerprint(finding))
        used_contexts.add(context)
    return findings, review


def extract(citations, question):
    return select(citations, question)[0]
