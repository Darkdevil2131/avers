"""Experimental lexical relevance ranking of exact quotations, with a fixed local model."""
from collections import Counter
from functools import lru_cache
import hashlib
import json
import math
from pathlib import Path
import re

from .agents import (DIRECTION, PLANNED_RESULT, QUESTION_WORDS, REPORTED_RESULT,
                     STOP, finding_candidates, select_findings)

BASELINE = 'study-diverse-lexical-v4'
POLICY = 'scifact-linear-v1'
ARTIFACT = Path(__file__).with_name('rationale_weights_v1.json')
FEATURES = (
    'sentence_coverage', 'query_pairs', 'title_coverage', 'passage_coverage',
    'retrieval_rank', 'within_passage_position', 'reports_result', 'direction',
    'goal_or_speculation', 'background_heading', 'results_heading', 'measurement',
)
TOKEN = re.compile(r'[^\W_]+', re.UNICODE)
SKIP = STOP | QUESTION_WORDS | set('a an of in to on by as at is it be or its their than between under about under into'.split())


def words(text):
    result = []
    for word in TOKEN.findall(text.casefold()):
        if word in SKIP:
            continue
        if len(word) > 4 and word.endswith('s') and not word.endswith(('us', 'ss', 'is')):
            word = word[:-1]
        result.append(word)
    return result


def feature_rows(citations, question):
    """Compute bounded query-relative features without reading other projects or annotations."""
    query_words = words(question)
    query = set(query_words)
    if not query:
        return
    query_pairs = set(zip(query_words, query_words[1:]))
    findings = finding_candidates(citations, question)
    doc_frequency = Counter()
    inputs = []
    for candidate in findings:
        tokens = words(candidate['statement'])
        unique = set(tokens)
        doc_frequency.update(unique & query)
        inputs.append((candidate, tokens, unique))
    weights = {t: 1 + math.log((1 + len(inputs)) / (1 + doc_frequency[t])) for t in query}
    total = sum(weights.values())

    def coverage(terms):
        return sum(weights[t] for t in sorted(query.intersection(terms))) / total

    contexts = {}
    for rank, c in enumerate(citations):
        contexts[c['label']] = (c, coverage(words(c.get('title', ''))), coverage(words(c['quote'])), 1 / (1 + rank))
    for candidate, tokens, unique in inputs:
        if not unique & query:
            continue
        c, title, passage, rank = contexts[candidate['citation']]
        statement = candidate['statement']
        proposed = bool(PLANNED_RESULT.search(statement))
        observed = bool(REPORTED_RESULT.search(statement))
        if statement.endswith('?') or (proposed and not observed and not DIRECTION.search(statement)):
            continue
        position = (candidate['start_offset'] - c['start_offset']) / max(1, len(c['quote']))
        features = (
            coverage(unique), len(query_pairs.intersection(zip(tokens, tokens[1:]))) / max(1, len(query_pairs)),
            title, passage, rank, position, int(observed), int(bool(DIRECTION.search(statement))),
            int(proposed), int(bool(re.match(r'^(?:background|objective|purpose|aim)\b', statement, re.I))),
            int(bool(re.match(r'^(?:results?|conclusions?|findings)\b', statement, re.I))),
            int(bool(candidate['measurements'])),
        )
        yield candidate, features


@lru_cache(maxsize=1)
def load_model():
    raw = ARTIFACT.read_bytes()
    model = json.loads(raw)
    if (model['policy'] != POLICY or model['features'] != list(FEATURES)
            or len(model['weights']) != len(FEATURES) or not all(math.isfinite(w) for w in model['weights'])):
        raise ValueError('Invalid evidence ranker artifact')
    return tuple(model['weights']), hashlib.sha256(raw).hexdigest()


def ranked_candidates(citations, question):
    weights, _ = load_model()
    scored = []
    for finding, values in feature_rows(citations, question):
        score = sum(weight * value for weight, value in zip(weights, values, strict=True))
        scored.append(dict(finding, method=POLICY, selection_score=score))
    scored.sort(key=lambda item: -item['selection_score'])
    return scored


def extract(citations, question):
    return select_findings(ranked_candidates(citations, question), citations, diversify=True)
