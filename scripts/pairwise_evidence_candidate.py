"""Evaluator-only bounded re-ranking learned from QASPER training papers."""

from collections import Counter
from functools import lru_cache
import hashlib
import json
import math
import os
from pathlib import Path
import re

import numpy as np

from ares import semantic_evidence_ranker as incumbent
from ares.agents import REPORTED_RESULT, select_findings, terms

POLICY = 'semantic-pairwise-residual-v1'
FEATURES = ('standalone_delta', 'context_delta', 'rare_query_overlap',
            'context_query_overlap', 'paired_query_terms', 'quantity_answer',
            'causal_answer', 'method_answer', 'result_answer', 'planning_language',
            'relative_sentence_length', 'relative_passage_relevance')
WEIGHT_CAP = .9
_QUANTITY = re.compile(r'\b(?:how many|how much|what percentage|what proportion|how large)\b', re.I)
_CAUSAL = re.compile(r'\b(?:why|for what reason)\b', re.I)
_METHOD = re.compile(r'\b(?:which|what|how)\b.{0,100}\b(?:method|dataset|corpus|technique|approach|model)\b', re.I)
_RESULT = re.compile(r'\b(?:result|performance|improve|accuracy|compare|higher|lower)\w*\b', re.I)
_EXPLAIN = re.compile(r'\b(?:because|since|due to|therefore|as a result)\b', re.I)
_IMPLEMENT = re.compile(r'\b(?:trained|evaluated|applied|adopted|used|implemented|collected|consists)\b', re.I)


def _zscore(values):
    values = np.asarray(values, dtype=float)
    return np.clip((values - np.mean(values)) / max(float(np.std(values)), 1.0), -3, 3)


def rows(citations, question):
    primary, ranked = incumbent._rank(citations, question)
    if not ranked:
        return primary, [], np.empty(0), np.empty((0, len(FEATURES)))
    by_label = {c['label']: c for c in primary}
    query = terms(question)
    words = [terms(r['statement']) for r, _, _ in ranked]
    count = Counter(t for tokens in words for t in tokens if t in query)
    idf = {t: 1 + math.log((len(ranked) + 1) / (count[t] + 1)) for t in query}
    normalizer = max(sum(idf.values()), 1)
    baseline = _zscore([r['selection_score'] for r, _, _ in ranked])
    context = _zscore([v for _, _, v in ranked])
    standalone = _zscore([(r['selection_score'] - .35 * v) / .65 for r, _, v in ranked])
    lengths = _zscore([math.log1p(len(r['statement'])) for r, _, _ in ranked])
    passage = _zscore([by_label[r['citation']].get('rerank_score') or 0.0 for r, _, _ in ranked])
    quantity, causal, method, result = (bool(expr.search(question))
                                         for expr in (_QUANTITY, _CAUSAL, _METHOD, _RESULT))
    vectors = []
    for i, ((finding, _, _), tokens) in enumerate(zip(ranked, words, strict=True)):
        st = finding['statement']
        _, paragraph = incumbent._context(by_label[finding['citation']], finding)
        ordered = re.findall(r'\w+', st.casefold())
        neighbours = sum(a in query and b in query for a, b in zip(ordered, ordered[1:]))
        vectors.append((standalone[i] - baseline[i], context[i] - baseline[i],
                        sum(idf[t] for t in tokens & query) / normalizer,
                        len(terms(paragraph) & query) / max(len(query), 1),
                        min(3, neighbours) / 3, int(quantity and bool(finding['measurements'])),
                        int(causal and bool(_EXPLAIN.search(st))),
                        int(method and bool(_IMPLEMENT.search(st))),
                        int(result and bool(REPORTED_RESULT.search(st))),
                        int(bool(incumbent.PLANNED_RESULT.search(st))),
                        lengths[i], passage[i]))
    return primary, ranked, baseline, np.asarray(vectors)


@lru_cache(maxsize=1)
def load_model():
    path = Path(os.environ['ARES_PAIRWISE_ARTIFACT'])
    raw = path.read_bytes()
    model = json.loads(raw)
    semantic_hash = incumbent.load_model()[1]
    weights = np.asarray(model['weights'], dtype=float)
    if (model['policy'] != POLICY or model['features'] != list(FEATURES)
            or model['incumbent_sha256'] != semantic_hash or weights.shape != (len(FEATURES),)
            or not np.isfinite(weights).all() or np.max(np.abs(weights)) > WEIGHT_CAP):
        raise ValueError('Invalid pairwise evidence model or wrong local semantic snapshot')
    return weights, hashlib.sha256(raw + Path(__file__).read_bytes() + bytes.fromhex(semantic_hash)).hexdigest()


def extract(citations, question):
    primary, ranked, baseline, features = rows(citations, question)
    if not ranked:
        return []
    weights, _ = load_model()
    correction = np.clip(features @ weights, -.85, .85)
    scores = baseline + correction
    once, repeated, seen = [], [], set()
    for i in np.argsort(-scores, kind='stable'):
        finding, context, _ = ranked[i]
        entry = dict(finding, method=POLICY, selection_score=float(scores[i]))
        (repeated if context in seen else once).append(entry)
        seen.add(context)
    return select_findings(once + repeated, primary, diversify=True)
