"""Evaluator-only joint sentence/context scoring; no serving registration."""

import hashlib
import math
from pathlib import Path

from ares import semantic_evidence_ranker as incumbent
from ares.agents import select_findings

POLICY = 'semantic-joint-context-v1'


def load_model():
    _, digest = incumbent.load_model()
    # Bind the experiment implementation as well as the prepared model bytes.
    return None, hashlib.sha256(Path(__file__).read_bytes() + bytes.fromhex(digest)).hexdigest()


def extract(citations, question):
    from ares.retrieval import DENSE

    primary, candidates = incumbent.eligible_candidates(citations, question)
    if not candidates:
        return []
    by_label = {c['label']: c for c in primary}
    contexts = [incumbent._context(by_label[f['citation']], f) for f in candidates]
    # The question is the cross-encoder's first input. The second explicitly
    # identifies the sentence being assessed, before its bounded local context.
    # These strings are scoring inputs only, never evidence or generated text.
    joint = ['Evidence sentence: ' + f['statement'][:1200] + '\nContext: ' + text
             for f, (_, text) in zip(candidates, contexts, strict=True)]
    inputs = list(dict.fromkeys([f['statement'] for f in candidates] + joint))
    values = DENSE.rerank(question, inputs)
    if len(values) != len(inputs) or not all(math.isfinite(float(v)) for v in values):
        raise ValueError('Local evidence reranker returned invalid scores')
    scores = dict(zip(inputs, map(float, values), strict=True))
    ranked = sorted(
        [(dict(f, method=POLICY,
               selection_score=.65 * scores[f['statement']] + .35 * scores[text]), key)
         for f, (key, _), text in zip(candidates, contexts, joint, strict=True)],
        key=lambda row: -row[0]['selection_score'],
    )
    # Hold eligibility, paragraph diversity, study diversity and top-k constant.
    chosen, repeated, seen = [], [], set()
    for finding, key in ranked:
        (repeated if key in seen else chosen).append(finding)
        seen.add(key)
    return select_findings(chosen + repeated, primary, diversify=True)
