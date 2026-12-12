"""Experimental within-study ranking of exact sentences in retrieved passages."""
from functools import lru_cache
import hashlib
import json
import math
from pathlib import Path
import re

from . import anchored_ranker, question_ranker, semantic_evidence_ranker, protected_evidence, evidence_review_reserve, rationale_ranker as base
from . import measurement_scope
from .agents import select_findings
from .study_identifiers import evidence_identity

POLICY = 'scifact-study-v2'
MEASUREMENT_POLICY = 'measurement-study-v1'
FEATURES = ('term_coverage', 'ordered_pairs', 'position', 'reports_result', 'direction', 'planned',
            'background', 'result_heading', 'measurement', 'claim_word_stems', 'conclusion_language')
CONCLUSION = re.compile(r'\b(?:thus|therefore|suggest|indicate|demonstrat|conclud|show|we found|our results)', re.I)
ARTIFACT = Path(__file__).with_name('study_weights_v2.json')
EXPANDED_POLICY = 'scifact-expanded-v3'
EXPANDED_ARTIFACT = Path(__file__).with_name('expanded_weights_v3.json')


def features(finding, original, query_words, end):
    words = set(base.words(finding['statement']))
    # A short prefix feature tolerates simple inflection variants without replacing the exact tokens.
    stems = {w[:5] for w in words if len(w) >= 5}
    return (original[0], original[1], finding['start_offset'] / max(1,end),
            *original[6:], len(stems & query_words) / max(1,len(query_words)),
            int(bool(CONCLUSION.search(finding['statement']))))


@lru_cache(maxsize=1)
def load_model():
    raw = ARTIFACT.read_bytes()
    data = json.loads(raw)
    weights = data['weights']
    if (data['policy'] != POLICY or data['features'] != list(FEATURES)
            or len(weights) != len(FEATURES) or not all(math.isfinite(w) for w in weights)):
        raise ValueError('Invalid within-study ranker artifact')
    # Both models are needed to reproduce the saved ranking.
    signature = hashlib.sha256(raw + bytes.fromhex(base.load_model()[1])).hexdigest()
    return weights, signature


def measurement_model():
    weights, parent = load_model()
    signature = hashlib.sha256(MEASUREMENT_POLICY.encode() + bytes.fromhex(parent)).hexdigest()
    return weights, signature


def extract_measurements(citations, question):
    return rank(citations, question, base.load_model()[0], load_model()[0], MEASUREMENT_POLICY)


def extract(citations, question):
    base_weights, _ = base.load_model()
    within_weights, _ = load_model()
    return rank(citations, question, base_weights, within_weights, POLICY)


@lru_cache(maxsize=1)
def load_expanded_model():
    raw = EXPANDED_ARTIFACT.read_bytes()
    data = json.loads(raw)
    weights = data['paper_weights'], data['sentence_weights']
    if (data['policy'] != EXPANDED_POLICY or data['paper_features'] != list(base.FEATURES)
            or data['sentence_features'] != list(FEATURES)
            or len(weights[0]) != len(base.FEATURES) or len(weights[1]) != len(FEATURES)
            or not all(math.isfinite(w) for row in weights for w in row)):
        raise ValueError('Invalid expanded ranker artifact')
    return weights, hashlib.sha256(raw).hexdigest()


def extract_expanded(citations, question):
    (paper_weights, sentence_weights), _ = load_expanded_model()
    return rank(citations, question, paper_weights, sentence_weights, EXPANDED_POLICY)


def rank(citations, question, base_weights, within_weights, policy):
    by_label = {c['label']: c for c in citations}
    ends = {}
    for c in citations:
        ends[c['source_id']] = max(ends.get(c['source_id'], 0), c['start_offset'] + len(c['quote']))
    query = {w[:5] for w in base.words(question) if len(w) >= 5}
    grouped = {}
    for finding, row in base.feature_rows(citations, question):
        study = evidence_identity(by_label[finding['citation']])
        paper_score = sum(w * v for w, v in zip(base_weights,row,strict=True))
        values = features(finding,row,query,ends[finding['source_id']])
        sentence_score = sum(w * v for w, v in zip(within_weights,values,strict=True))
        grouped.setdefault(study, []).append((paper_score, sentence_score, finding))
    ordered = sorted(grouped.values(), key=lambda rows:max(item[0] for item in rows), reverse=True)
    ranked = []
    scoped = policy == MEASUREMENT_POLICY and (
        measurement_scope.paired_request(question) or measurement_scope.observation_request(question))
    for group in ordered:
        rows = sorted(group, key=lambda item: -item[1])
        if scoped:
            # Stable partition within one study. Preserve the incumbent score,
            # tie order and study diversity. This never supplies a stance.
            rows.sort(key=lambda item: not measurement_scope.preferred(question, item[2]['statement']))
        for _, score, finding in rows:
            ranked.append(dict(finding, method=policy, selection_score=score))
    return select_findings(ranked,citations,diversify=True)


# Extraction and identity must always refer to the same version, including during replay.
SELECTORS = {base.POLICY: (base.extract, base.load_model), POLICY: (extract, load_model),
             MEASUREMENT_POLICY: (extract_measurements, measurement_model),
             EXPANDED_POLICY: (extract_expanded, load_expanded_model),
             question_ranker.POLICY: (question_ranker.extract, question_ranker.load_model),
             anchored_ranker.POLICY: (anchored_ranker.extract, anchored_ranker.load_model),
             semantic_evidence_ranker.POLICY: (semantic_evidence_ranker.extract, semantic_evidence_ranker.load_model),
             protected_evidence.POLICY: (protected_evidence.extract, protected_evidence.load_model),
             evidence_review_reserve.POLICY: (evidence_review_reserve.extract, evidence_review_reserve.load_model)}
