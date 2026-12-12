"""Versioned, offline screening of source sentences against a user-recorded claim."""
from decimal import Decimal
from functools import lru_cache
import hashlib
import os
from pathlib import Path
import re
import threading

import numpy as np

from .rationale_ranker import POLICY as LINEAR_POLICY, words
from .study_ranker import SELECTORS
from .measurement_scope import SCREEN_POLICY, screening_hold

POLICY = 'deberta-nli-v1'
CONTEXT_POLICY = 'deberta-context-v2'
MODEL = 'cross-encoder/nli-deberta-v3-small'
REVISION = '80dd65bdcda723aee9ed855dc1c3082d8b3e6842'
ONNX = 'onnx/model_quint8_avx2.onnx'
MODEL_SHA = '03c2221313dc0c3eac9cec1f746d1319d33f2c2901fcce1c0f08f4daac9b6dae'
LABELS = ('possible_opposition', 'possible_support', 'unresolved')
MAX_PAIRS = 3
MAX_TOKENS = 384
THRESHOLD = .70
LOAD_LOCK = threading.Lock()

_UNIT = r'(?:hour|day|week|month|year)s?'
_NUMBER = r'\d+(?:\.\d+)?'
_TIME = re.compile(
    rf'\b(?:({_NUMBER})(?:\s+|\s*[-‐‑]\s*)({_UNIT})|({_UNIT})\s+({_NUMBER}))\b', re.I)
_AMBIGUOUS_LEFT = re.compile(
    r'(?:\d\s*(?:[,/–—-]|and|or|to)|\b(?:before|within|approximately|about|than)|[<>≤≥±])\s*$',
    re.I)
_AMBIGUOUS_RIGHT = re.compile(r'^\s*(?:[,/–—-]|and|or|to)\s*\d', re.I)


def _timepoints(text):
    """Recognize simple explicit times. Never infer equivalence or resolve a range."""
    points = set()
    for match in _TIME.finditer(text):
        number, unit, leading_unit, trailing_number = match.groups()
        if (_AMBIGUOUS_LEFT.search(text[:match.start()])
                or _AMBIGUOUS_RIGHT.search(text[match.end():])):
            return None
        points.add((Decimal(number or trailing_number), (unit or leading_unit).lower().rstrip('s')))
    return points


class ModelUnavailable(Exception):
    pass


@lru_cache(maxsize=1)
def _load(cache):
    from huggingface_hub import hf_hub_download
    from tokenizers import Tokenizer
    import onnxruntime as ort

    def artifact(filename):
        return Path(hf_hub_download(MODEL, filename, revision=REVISION, cache_dir=cache,
                                    token=False, local_files_only=True))

    model, tokenizer = artifact(ONNX), artifact('tokenizer.json')
    with model.open('rb') as stream:
        if hashlib.file_digest(stream, 'sha256').hexdigest() != MODEL_SHA:
            raise ModelUnavailable('Local claim-review model failed its integrity check')
    # For regular Git files the Hub cache blob name is the upstream Git object ID.
    data = tokenizer.read_bytes()
    blob = hashlib.sha1(f'blob {len(data)}\0'.encode() + data, usedforsecurity=False).hexdigest()
    if tokenizer.resolve().name != blob:
        raise ModelUnavailable('Local claim-review tokenizer failed its integrity check')
    tok = Tokenizer.from_str(data.decode())
    tok.no_truncation()
    tok.no_padding()
    options = ort.SessionOptions()
    options.intra_op_num_threads = 2
    options.inter_op_num_threads = 1
    return tok, ort.InferenceSession(str(model), options, providers=['CPUExecutionProvider'])


def load():
    # Concurrent callers share a single verified model per worker process.
    try:
        with LOAD_LOCK:
            return _load(os.environ.get('ARES_CLAIM_MODEL_CACHE', 'state/claim-review'))
    except Exception as exc:
        raise ModelUnavailable('Pinned local claim-review model is unavailable or invalid') from exc


def classify(model, premise, claim):
    tokenizer, session = model
    encoding = tokenizer.encode(premise, claim)
    if len(encoding.ids) > MAX_TOKENS:
        return None
    fields = {'input_ids': encoding.ids, 'attention_mask': encoding.attention_mask,
              'token_type_ids': encoding.type_ids}
    inputs = {item.name: np.array([fields[item.name]], dtype=np.int64) for item in session.get_inputs()}
    logits = np.asarray(session.run(None, inputs)[0], dtype=np.float64)
    if logits.shape != (1, 3) or not np.isfinite(logits).all():
        raise ValueError('Invalid claim-review scores')
    probs = np.exp(logits[0] - logits.max())
    probs /= probs.sum()
    label = int(probs.argmax())
    return LABELS[label] if probs[label] >= THRESHOLD else 'unresolved'


def topical_overlap(premise, claim):
    """Conservative routing prerequisite; lexical overlap cannot establish a scientific stance."""
    terms = set(words(claim))
    shared = terms.intersection(words(premise))
    return len(shared) >= 2 and 2 * len(shared) >= len(terms)


def evidence_context(citation, finding):
    """Use surrounding complete sentences from the same audited passage, up to 1,600 characters."""
    from .text_spans import sentence_spans
    text = citation['quote']
    offset = citation['start_offset']
    left, right = finding['start_offset'] - offset, finding['end_offset'] - offset
    if not 0 <= left < right <= len(text) or text[left:right] != finding['statement']:
        raise ValueError('Screening finding differs from its cited span')
    spans = list(sentence_spans(text))
    selected = next((i for i, bounds in enumerate(spans) if bounds == (left, right)), None)
    if selected is not None:
        start, end = max(0, selected - 1), min(len(spans), selected + 2)
        context_left, context_right = spans[start][0], spans[end - 1][1]
        if context_right - context_left <= 1600:
            left, right = context_left, context_right
    return {'quote': text[left:right], 'start_offset': offset + left, 'end_offset': offset + right}


def screen(citations, claim, stopped=lambda: False, *, selector_policy=LINEAR_POLICY, policy=POLICY,
           population_review_required=False):
    if policy not in {POLICY, CONTEXT_POLICY}:
        raise ValueError('Unknown claim screening policy')
    by_label = {c['label']: c for c in citations}
    result = {'policy': policy, 'revision': REVISION, 'model_sha256': MODEL_SHA, 'items': [],
              'selector': selector_policy, 'timepoint_policy': 'explicit-single-time-v1',
              'scope_policy': SCREEN_POLICY,
              'attempted': 0, 'over_token_limit': 0, 'limited_overlap': 0, 'status': 'no_candidates'}
    if population_review_required:
        # Do not pass out-of-scope populations into the direction model or
        # treat a policy hold as a successful model prediction.
        return dict(result, status="population_review_required")
    # Stance models can rate unrelated observations as opposites. Preserve the
    # published evidence selector's ordering; stance cannot promote a passage.
    select, _ = SELECTORS[selector_policy]
    candidates = select(citations, claim)[:MAX_PAIRS]
    if not candidates:
        return result
    model = None
    # Keep the trace even when a later item exhausts the budget or fails.
    # The overall failed status still disqualifies every partial prediction
    # from evaluation; these items exist only to diagnose the attempted run.
    items = result['items']
    requested = _timepoints(claim)
    for finding in candidates:
        if stopped():
            return dict(result, status='budget_exhausted')
        item = {key: finding[key] for key in ('source_id', 'citation', 'statement', 'start_offset', 'end_offset')}
        item['signal'] = 'unresolved'
        items.append(item)
        premise = finding['statement']
        if policy == CONTEXT_POLICY:
            item['context'] = evidence_context(by_label[finding['citation']], finding)
            premise = item['context']['quote']
        # Time is an eligibility check only. Context cannot supply a missing
        # measurement, and a multi-time sentence cannot bind a value to a time.
        if requested is None or (requested and (
                len(requested) != 1 or _timepoints(finding['statement']) != requested)):
            item['reason'] = 'timepoint_review_required'
            continue
        if any(a < finding['end_offset'] and finding['start_offset'] < b
               for a, b in by_label.get(finding['citation'], {}).get('abstract_ranges', [])):
            item['reason'] = 'abstract_review_required'
            continue
        hold = screening_hold(claim, finding['statement'])
        if hold:
            item['reason'] = hold
            continue
        # Neighbouring sentences may explain a selected sentence, but must not
        # make a weakly related selection eligible for directional screening.
        if not topical_overlap(finding['statement'], claim):
            item['reason'] = 'limited_topic_overlap'
            result['limited_overlap'] += 1
            continue
        if model is None:
            try:
                model = load()
            except ModelUnavailable:
                item['reason'] = 'model_unavailable'
                return dict(result, status='model_unavailable')
        result['attempted'] += 1
        try:
            signal = classify(model, premise, claim)
        except Exception:
            item['reason'] = 'inference_failed'
            return dict(result, status='inference_failed')
        if signal is None:
            result['over_token_limit'] += 1
            item['reason'] = 'input_too_long'
        else:
            item['signal'] = signal
            item['reason'] = 'model_prediction'
    result.update(items=items, status='completed')
    return result
