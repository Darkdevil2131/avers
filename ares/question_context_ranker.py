"""Offline experimental CPU ranking of exact evidence spans for full-text questions."""

from collections import Counter
from functools import lru_cache
import hashlib
import json
import math
from pathlib import Path
import re

from . import question_ranker
from .agents import select_findings
from .rationale_ranker import words

POLICY = 'qasper-context-v2'
ARTIFACT = Path(__file__).with_name('question_context_weights_v2.json')
FEATURES = (*question_ranker.FEATURES, 'paragraph_coverage', 'nearby_coverage',
            'sentence_matches_bm25', 'question_concepts_close', 'covers_tail_in_context',
            'sentence_at_front', 'source_position', 'statistic_cue',
            'count_question_explicit_digit', 'method_cue_in_context')
_NUMBER = re.compile(r'\b\d+(?:[.,]\d+)?\b')
_STAT = re.compile(r'\b(?:accuracy|precision|recall|score|mean|median|variance|baseline|outperform\w*)\b', re.I)


def rows(citations, question):
    query = set(words(question))
    tail = set(words(question)[-4:])
    candidates = list(question_ranker.rows(citations, question))
    if not candidates:
        return
    by_label = {c['label']: c for c in citations}
    end = {}
    for c in citations:
        end[c['source_id']] = max(end.get(c['source_id'], 0), c['start_offset'] + len(c['quote']))
    frequencies = Counter()
    tokens = []
    for f, _ in candidates:
        counts = Counter(words(f['statement']))
        frequencies.update(query & counts.keys())
        tokens.append(counts)
    size = len(candidates)
    avg_len = sum(c.total() for c in tokens) / size
    idf = {t: math.log1p((size - frequencies[t] + .5) / (frequencies[t] + .5)) for t in sorted(query)}
    total_idf = sum(idf.values())

    def coverage(terms):
        return sum(idf[t] for t in sorted(query & set(terms))) / total_idf

    for (finding, base), counts in zip(candidates, tokens, strict=True):
        c = by_label[finding['citation']]
        passage = c['quote']
        left = finding['start_offset'] - c['start_offset']
        right = finding['end_offset'] - c['start_offset']
        start = passage.rfind('\n\n', 0, left)
        start = start + 2 if start >= 0 else 0
        stop = passage.find('\n\n', right)
        stop = stop if stop >= 0 else len(passage)
        nearby = passage[max(start, left - 180):min(stop, right + 180)]
        normalizer = 1.2 * (.25 + .75 * counts.total() / avg_len)
        bm25 = sum(idf[t] * (2.2 * counts[t]) / (counts[t] + normalizer)
                   for t in sorted(query & counts.keys())) / (2.2 * total_idf)
        sentence_tokens = words(finding['statement'])
        matches = [i for i, t in enumerate(sentence_tokens) if t in query]
        proximity = (len(set(sentence_tokens) & query) / (matches[-1] - matches[0] + 1)
                     if len(matches) > 1 else 0.)
        yield finding, (*base, coverage(words(passage[start:stop])), coverage(words(nearby)), bm25,
                        proximity, len(tail & set(words(nearby))) / max(1, len(tail)),
                        1.0 / (1 + left / 150),
                        finding['start_offset'] / max(1, end[finding['source_id']]),
                        bool(_STAT.search(finding['statement'])),
                        bool(question_ranker.COUNT.search(question) and _NUMBER.search(finding['statement'])),
                        bool(question_ranker.METHOD_QUESTION.search(question)
                             and question_ranker.METHOD_SENTENCE.search(nearby)))


@lru_cache(maxsize=1)
def load_model():
    raw = ARTIFACT.read_bytes()
    model = json.loads(raw)
    weights = model['weights']
    if (model['policy'] != POLICY or model['features'] != list(FEATURES)
            or len(weights) != len(FEATURES) or not all(math.isfinite(w) for w in weights)):
        raise ValueError('Invalid question context ranker artifact')
    return tuple(weights), hashlib.sha256(raw).hexdigest()


def extract(citations, question):
    weights, _ = load_model()
    ranked = [dict(f, method=POLICY, selection_score=sum(w * x for w, x in zip(weights, row, strict=True)))
              for f, row in rows(citations, question)]
    ranked.sort(key=lambda f: -f['selection_score'])
    return select_findings(ranked, citations, diversify=True)
