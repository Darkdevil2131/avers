"""Versioned, offline screening of source sentences against a user-recorded claim."""
from functools import lru_cache
import hashlib
import os
from pathlib import Path
import threading

import numpy as np

from .rationale_ranker import ranked_candidates
from .study_identifiers import evidence_identity

POLICY = 'deberta-nli-v1'
MODEL = 'cross-encoder/nli-deberta-v3-small'
REVISION = '80dd65bdcda723aee9ed855dc1c3082d8b3e6842'
ONNX = 'onnx/model_quint8_avx2.onnx'
MODEL_SHA = '03c2221313dc0c3eac9cec1f746d1319d33f2c2901fcce1c0f08f4daac9b6dae'
LABELS = ('possible_opposition', 'possible_support', 'unresolved')
MAX_PAIRS = 12
MAX_TOKENS = 384
THRESHOLD = .70
LOAD_LOCK = threading.Lock()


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
    return LABELS[label] if probs[label] >= THRESHOLD else 'unresolved', float(max(probs[:2]))


def screen(citations, claim, stopped=lambda: False):
    result = {'policy': POLICY, 'revision': REVISION, 'model_sha256': MODEL_SHA, 'items': [],
              'attempted': 0, 'over_token_limit': 0, 'status': 'no_candidates'}
    candidates = ranked_candidates(citations, claim)[:MAX_PAIRS]
    if not candidates:
        return result
    if stopped():
        return dict(result, status='budget_exhausted')
    try:
        model = load()
    except ModelUnavailable:
        return dict(result, status='model_unavailable')
    ranked = []
    for position, finding in enumerate(candidates):
        if stopped():
            return dict(result, status='budget_exhausted')
        result['attempted'] += 1
        try:
            scores = classify(model, finding['statement'], claim)
        except Exception:
            # Keep the job and its ordinary evidence report, discard partial model rankings.
            return dict(result, status='inference_failed')
        if scores is None:
            result['over_token_limit'] += 1
            continue
        label, strength = scores
        # Relevance remains important: two unrelated sentences can sound inconsistent.
        priority = strength + .5 / (1 + position / 3)
        item = {key: finding[key] for key in ('source_id', 'citation', 'statement', 'start_offset', 'end_offset')}
        ranked.append((priority, dict(item, signal=label)))
    ranked.sort(key=lambda pair: -pair[0])
    citations_by_label = {c['label']: c for c in citations}
    # Keep the first two positions in order of model + retrieval priority; reserve
    # the last slot for a different study when there is one.
    ordered = [item for _, item in ranked]
    first = ordered[:2]
    first_studies = {evidence_identity(citations_by_label[item['citation']]) for item in first}
    third = next((item for item in ordered[2:] if evidence_identity(citations_by_label[item['citation']])
                  not in first_studies), None)
    result['items'] = first + ([third] if third else ordered[2:3])
    result['status'] = 'completed' if ranked else 'input_too_long'
    return result
