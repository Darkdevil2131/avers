"""An opt-in, offline ranking policy trained for full-text questions."""
from functools import lru_cache
import hashlib
import json
import math
from pathlib import Path
import re

from . import rationale_ranker as base
from .agents import select_findings

POLICY = 'qasper-question-v1'
ARTIFACT = Path(__file__).with_name('question_weights_v1.json')
FEATURES = (*base.FEATURES,
            'sentence_density', 'count_question_with_measurement',
            'method_question_with_method_cue', 'tail_question_overlap')
COUNT = re.compile(r'\b(?:how many|how much|what percentage|what proportion)\b', re.I)
METHOD_QUESTION = re.compile(r'\b(?:how|method|approach|technique|algorithm)\b', re.I)
METHOD_SENTENCE = re.compile(r'\b(?:use[sd]?|appl(?:y|ied)|method|approach|algorithm|consists?)\b', re.I)


def rows(citations, question):
    query = base.words(question)
    query_set, tail = set(query), set(query[-4:])
    count_question = bool(COUNT.search(question))
    method_question = bool(METHOD_QUESTION.search(question))
    for finding, row in base.feature_rows(citations, question):
        statement = finding['statement']
        tokens = base.words(statement)
        unique = set(tokens)
        yield finding, (*row,
                        len(unique & query_set) / max(1, len(tokens)),
                        int(count_question and row[-1]),
                        int(method_question and bool(METHOD_SENTENCE.search(statement))),
                        len(unique & tail) / max(1, len(tail)))


@lru_cache(maxsize=1)
def load_model():
    raw = ARTIFACT.read_bytes()
    data = json.loads(raw)
    weights = data['weights']
    if (data['policy'] != POLICY or data['features'] != list(FEATURES)
            or len(weights) != len(FEATURES) or not all(math.isfinite(v) for v in weights)):
        raise ValueError('Invalid question ranker artifact')
    return weights, hashlib.sha256(raw).hexdigest()


def extract(citations, question):
    weights, _ = load_model()
    ranked = [dict(f, method=POLICY, selection_score=sum(
        a * b for a, b in zip(weights, features, strict=True)))
        for f, features in rows(citations, question)]
    ranked.sort(key=lambda f: -f['selection_score'])
    return select_findings(ranked, citations, diversify=True)
