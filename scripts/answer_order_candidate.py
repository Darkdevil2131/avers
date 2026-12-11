"""Evaluator-only: promote an answer-bearing quote without removing any quote."""

from functools import lru_cache
import hashlib
import json
import math
import os
from pathlib import Path

from ares import semantic_evidence_ranker as incumbent
from scripts import answer_span_candidate as reader

POLICY = 'extractive-answer-first-v1'
FAMILIES = reader.FAMILIES
THRESHOLDS = reader.THRESHOLDS
pick = reader.pick


def options(citations, question):
    findings, _, anchors = reader.assess(citations, question, primary_only=True)
    if len(findings) != 3:
        return findings, []
    best = findings[0]
    baseline = anchors.get(reader.identity(best))
    if baseline is None:
        return findings, []
    alternatives = []
    for row in findings[1:]:
        hit = anchors.get(reader.identity(row))
        if hit is not None and hit[0] > 0:
            alternatives.append((
                dict(row, answer_anchor={'start_offset': hit[1], 'end_offset': hit[2]}),
                hit[0] - max(0., baseline[0]),
                max(-4., min(4., row['selection_score'] - best['selection_score'])),
            ))
    return findings, alternatives


@lru_cache(maxsize=1)
def load_model():
    reader.open_reader()
    raw = Path(os.environ['ARES_ANSWER_GUARD']).read_bytes()
    data = json.loads(raw)
    semantic = incumbent.load_model()[1]
    if (data['policy'] != POLICY or data['incumbent_sha256'] != semantic
            or data['model_sha256'] != reader.MODEL_SHA or data['tokenizer_sha256'] != reader.TOKENIZER_SHA
            or data['family'] not in FAMILIES
            or (data['threshold'] is not None and (not math.isfinite(data['threshold']) or data['threshold'] not in THRESHOLDS))):
        raise ValueError('Invalid answer-first calibration')
    digest = hashlib.sha256(raw + Path(__file__).read_bytes()
                            + Path(reader.__file__).read_bytes() + bytes.fromhex(semantic)).hexdigest()
    return (data['family'], data['threshold']), digest


def extract(citations, question, *, legacy_reference_anchors=False):
    (family, threshold), _ = load_model()
    if threshold is None:
        return [dict(f, method=POLICY) for f in incumbent.extract(citations, question)]
    findings, choices = options(citations, question)
    i = pick(choices, family, threshold, legacy_reference_anchors=legacy_reference_anchors)
    if i is not None:
        row = choices[i][0]
        findings = [row] + [f for f in findings if reader.identity(f) != reader.identity(row)]
    return [dict(f, method=POLICY) for f in findings]
