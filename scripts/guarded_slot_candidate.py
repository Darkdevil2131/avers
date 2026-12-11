"""Evaluator-only, learned promotion into the final finding slot."""

from functools import lru_cache
import hashlib
import json
import math
import os
from pathlib import Path

import numpy as np

from ares import semantic_evidence_ranker as incumbent
from ares.agents import select_findings, terms
from scripts import pairwise_evidence_candidate as prior_features

POLICY = 'guarded-third-slot-v1'
FEATURES = (
    'bias', 'prior_delta', 'incumbent_score', 'challenger_score',
    'additional_query_coverage', 'paragraph_score_delta',
    *('delta_' + name for name in prior_features.FEATURES),
)
MAX_CHALLENGERS = 24


def identity(row):
    return row['source_id'], row['start_offset'], row['end_offset']


def options(citations, question):
    primary, ranked, prior, features = prior_features.rows(citations, question)
    findings = select_findings([item for item, _, _ in ranked], primary, diversify=True)
    if len(findings) != 3 or len({c['source_id'] for c in primary}) != 1:
        return primary, findings, []
    by_key = {identity(row): i for i, (row, _, _) in enumerate(ranked)}
    held = {identity(row) for row in findings}
    contexts = {ranked[by_key[identity(row)]][1] for row in findings[:2]}
    old = by_key[identity(findings[2])]
    ask = terms(question)
    seen = terms(findings[0]['statement']) | terms(findings[1]['statement'])
    remainder = ask - seen
    best = []
    for i in np.argsort(-prior, kind='stable'):
        row, context, paragraph_score = ranked[i]
        if identity(row) in held or context in contexts:
            continue
        if row['statement'] in {item['statement'] for item in findings}:
            continue
        novelty = (len(terms(row['statement']) & remainder)
                   - len(terms(findings[2]['statement']) & remainder)) / max(1, len(remainder))
        vec = np.r_[1., prior[i] - prior[old], prior[old], prior[i], novelty,
                    np.clip((paragraph_score - ranked[old][2]) / 4., -2., 2.),
                    features[i] - features[old]]
        best.append((row, vec))
        if len(best) >= MAX_CHALLENGERS:
            break
    return primary, findings, best


@lru_cache(maxsize=1)
def load_model():
    raw = Path(os.environ['ARES_SLOT_ARTIFACT']).read_bytes()
    data = json.loads(raw)
    incumbent_sha = incumbent.load_model()[1]
    weights = np.asarray(data['weights'], dtype=float)
    cutoff = data['cutoff']
    if (data['policy'] != POLICY or data['features'] != list(FEATURES)
            or data['incumbent_sha256'] != incumbent_sha or weights.shape != (len(FEATURES),)
            or not np.isfinite(weights).all()
            or (cutoff is not None and (type(cutoff) not in (int, float) or not math.isfinite(cutoff)))):
        raise ValueError('Invalid guarded-slot model or prepared selector identity')
    h = hashlib.sha256(raw + Path(__file__).read_bytes() + bytes.fromhex(incumbent_sha))
    return (weights, cutoff), h.hexdigest()


def pick(options_list, weights):
    scores = [round(float(v @ weights), 8) for _, v in options_list]
    i = max(range(len(scores)), key=scores.__getitem__)
    return i, scores[i]


def extract(citations, question):
    primary, findings, alternatives = options(citations, question)
    (weights, cutoff), _ = load_model()
    if alternatives and cutoff is not None:
        i, score = pick(alternatives, weights)
        if score >= cutoff:
            row, _ = alternatives[i]
            selected = select_findings([dict(row, guarded_slot_score=score)], primary, diversify=False)
            findings = findings[:2] + selected
    return [dict(row, method=POLICY) for row in findings]
