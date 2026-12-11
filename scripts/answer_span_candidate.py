"""Evaluation-only quote selection using a pinned extractive reader."""

from functools import lru_cache
import hashlib
import json
import math
import os
import re
from pathlib import Path

import numpy as np

from ares import semantic_evidence_ranker as incumbent
from ares.agents import select_findings

POLICY = 'extractive-answer-anchor-v1'
REPO = 'onnx-community/tinyroberta-squad2-ONNX'
REVISION = '7c9f69b7e6228375169a4553bcfa6639152e3a69'
MODEL_SHA = '4db70e7a019e32bf652fb9d30a5c24d18b6949fae2f1dd00d9fe6d43052b77cd'
TOKENIZER_SHA = '7b62d797c95d1563d3467f48daad0eca3e150f2d587e7e687b557c9ef1b25473'
SOURCE_FILES = (
    ('onnx/model_quantized.onnx', 'model.onnx', MODEL_SHA, 82_141_214),
    ('tokenizer.json', 'tokenizer.json', TOKENIZER_SHA, 3_558_647),
)
FAMILIES = {'reader_margin': 0., 'reader_with_relevance': .5}
THRESHOLDS = (1., 2., 4., 6., 8.)
MAX_CITATIONS = 8
MAX_QUESTION_TOKENS = 64
MAX_TOKENS = 384
MAX_ANSWER_TOKENS = 24
# Serialization placeholders are directions to another location, not the
# evidence at that location. Plain human-readable “Figure 2” stays valid.
REFERENCE_MARKER = re.compile(
    r'(?<!\w)(?:(?:sec|fig|tab|eq|app|alg|lst):[A-Za-z0-9][A-Za-z0-9._/-]*'
    r'|(?:BIBREF|FIGREF|TABREF|SECREF|EQREF)[0-9]+\b)', re.I)



def check_file(path, sha, size):
    if path.stat().st_size != size:
        raise ValueError(f'Unexpected size for pinned answer reader artifact {path.name}')
    with path.open('rb') as stream:
        if hashlib.file_digest(stream, 'sha256').hexdigest() != sha:
            raise ValueError(f'Unexpected hash for pinned answer reader artifact {path.name}')


@lru_cache(maxsize=1)
def open_reader():
    from tokenizers import Tokenizer
    import onnxruntime as ort

    root = Path(os.environ['ARES_ANSWER_READER'])
    for _, name, sha, size in SOURCE_FILES:
        check_file(root / name, sha, size)
    tokenizer = Tokenizer.from_file(str(root / 'tokenizer.json'))
    tokenizer.enable_truncation(max_length=MAX_TOKENS, strategy='only_second')
    tokenizer.enable_padding(pad_id=tokenizer.token_to_id('<pad>'), pad_token='<pad>',
                             pad_to_multiple_of=8)
    options = ort.SessionOptions()
    options.intra_op_num_threads = 2
    options.inter_op_num_threads = 1
    options.log_severity_level = 3
    session = ort.InferenceSession(str(root / 'model.onnx'), sess_options=options,
                                   providers=['CPUExecutionProvider'])
    if set(i.name for i in session.get_inputs()) - {'input_ids', 'attention_mask', 'token_type_ids'}:
        raise ValueError('Unexpected input schema in pinned reader')
    if set(o.name for o in session.get_outputs()) != {'start_logits', 'end_logits'}:
        raise ValueError('Unexpected output schema in pinned reader')
    return tokenizer, session


def sentence_anchor(encoding, start, end, quote, left, right):
    """Read only token offsets fully inside the original candidate sentence."""
    if not 0 <= left < right <= len(quote) or len(start) != len(encoding.ids):
        raise ValueError('Invalid reader inputs or source bounds')
    tokens = [(i, a, b) for i, (a, b) in enumerate(encoding.offsets)
              if encoding.sequence_ids[i] == 1 and a < b]
    if not tokens or (encoding.overflowing and max(end_at for _, _, end_at in tokens) < right):
        return None
    kept = [(i, a, b) for i, a, b in tokens if left <= a < b <= right]
    if not kept:
        return None
    mask = np.asarray([v[0] for v in kept])
    diff = mask[None, :] - mask[:, None]
    valid = (diff >= 0) & (diff < MAX_ANSWER_TOKENS)
    pair_scores = start[mask, None] + end[None, mask] - start[0] - end[0]
    choices = np.flatnonzero(valid.ravel())
    if not choices.size:
        return None
    # Small constant ceiling; allow a lower-scoring content span when the
    # best raw position merely points to punctuation.
    best = choices[np.argsort(-pair_scores.ravel()[choices], kind='stable')[:8]]
    for k in best:
        i, j = np.unravel_index(k, pair_scores.shape)
        a, b = kept[i][1], kept[j][2]
        if a < b and any(ch.isalnum() for ch in quote[a:b]):
            return (round(float(pair_scores[i, j]), 6), a, b)
    return None


def identity(row):
    return row['source_id'], row['start_offset'], row['end_offset']


def assess(citations, question, *, primary_only=False):
    primary, ranked = incumbent._rank(citations, question)
    findings = select_findings([f for f, _, _ in ranked], primary, diversify=True)
    if (len(findings) != 3 or not 1 <= len(primary) <= MAX_CITATIONS
            or len({c['source_id'] for c in primary}) != 1):
        return findings, ranked, {}
    if primary_only:
        kept = {identity(f) for f in findings}
        ranked = [entry for entry in ranked if identity(entry[0]) in kept]
        labels = {row[0]["citation"] for row in ranked}
        primary = [c for c in primary if c["label"] in labels]
    tokenizer, reader = open_reader()
    if len(tokenizer.encode(question, add_special_tokens=False).ids) > MAX_QUESTION_TOKENS:
        return findings, ranked, {}
    anchors = {}
    book = {}
    for i in range(0, len(primary), 4):
        batch = primary[i:i + 4]
        enc = tokenizer.encode_batch([(question, c['quote']) for c in batch])
        if any(e.ids[0] != tokenizer.token_to_id('<s>') or len(e.ids) > MAX_TOKENS for e in enc):
            raise ValueError('Pinned answer reader token bounds violated')
        arrays = {
            'input_ids': np.asarray([e.ids for e in enc], dtype=np.int64),
            'attention_mask': np.asarray([e.attention_mask for e in enc], dtype=np.int64),
            'token_type_ids': np.asarray([e.type_ids for e in enc], dtype=np.int64),
        }
        starts, ends = reader.run(['start_logits', 'end_logits'], {i.name: arrays[i.name] for i in reader.get_inputs()})
        if starts.shape != ends.shape or starts.shape != arrays['input_ids'].shape:
            raise ValueError('Unexpected answer reader output shape')
        if not (np.isfinite(starts).all() and np.isfinite(ends).all()):
            raise ValueError('Invalid answer reader scores')
        for citation, encoding, start, end in zip(batch, enc, starts, ends, strict=True):
            book[citation['label']] = citation, encoding, start, end
    for row, _, _ in ranked:
        citation, encoding, start, end = book[row['citation']]
        origin = citation['start_offset']
        a, b = row['start_offset'] - origin, row['end_offset'] - origin
        assert citation['quote'][a:b] == row['statement']
        anchor = sentence_anchor(encoding, start, end, citation['quote'], a, b)
        if anchor is not None:
            margin, left, right = anchor
            anchors[identity(row)] = margin, origin + left, origin + right

    return findings, ranked, anchors


def options(citations, question):
    findings, ranked, anchors = assess(citations, question)
    if len(findings) != 3 or not anchors:
        return findings, []
    held = {identity(row) for row in findings}
    excluded_contexts = {key for row, key, _ in ranked if identity(row) in held - {identity(findings[2])}}
    old = findings[2]
    margin = anchors.get(identity(old))
    if margin is None:
        return findings, []
    retained_text = {row['statement'].casefold() for row in findings}
    trials = []
    for row, ctx, _ in ranked:
        key = identity(row)
        if key in held or ctx in excluded_contexts or row['statement'].casefold() in retained_text:
            continue
        hit = anchors.get(key)
        if hit is None or hit[0] <= 0:
            continue
        advantage = hit[0] - max(0., margin[0])
        relevant = max(-4., min(4., row['selection_score'] - old['selection_score']))
        trials.append((dict(row, answer_anchor={'start_offset': hit[1], 'end_offset': hit[2]}),
                       advantage, relevant))
    return findings, trials


def anchor_is_reference(row):
    if 'unresolved_reference' in row:
        return row['unresolved_reference'] is True
    anchor = row.get('answer_anchor')
    if not anchor:
        return False
    origin = row['start_offset']
    a, b = anchor['start_offset'] - origin, anchor['end_offset'] - origin
    if not 0 <= a < b <= len(row['statement']):
        return True
    return any(m.start() < b and a < m.end() for m in REFERENCE_MARKER.finditer(row['statement']))


def pick(trials, family, threshold, *, legacy_reference_anchors=False):
    if threshold is None or not trials:
        return None
    weight = FAMILIES[family]
    i = max(range(len(trials)), key=lambda i: (trials[i][1] + weight * trials[i][2]))
    row, advantage, relevance = trials[i]
    if not legacy_reference_anchors and anchor_is_reference(row):
        return None
    return i if advantage >= 1. and advantage + weight * relevance >= threshold else None


@lru_cache(maxsize=1)
def load_model():
    open_reader()
    raw = Path(os.environ['ARES_ANSWER_GUARD']).read_bytes()
    data = json.loads(raw)
    semantic = incumbent.load_model()[1]
    if (data['policy'] != POLICY or data['incumbent_sha256'] != semantic
            or data['model_sha256'] != MODEL_SHA or data['tokenizer_sha256'] != TOKENIZER_SHA
            or data['family'] not in FAMILIES
            or (data['threshold'] is not None and (not math.isfinite(data['threshold']) or data['threshold'] not in THRESHOLDS))):
        raise ValueError('Invalid or incompatible extractive answer calibration')
    h = hashlib.sha256(raw + Path(__file__).read_bytes() + bytes.fromhex(semantic)).hexdigest()
    return (data['family'], data['threshold']), h


def extract(citations, question, *, legacy_reference_anchors=False):
    (family, threshold), _ = load_model()
    if threshold is None:
        return [dict(f, method=POLICY) for f in incumbent.extract(citations, question)]
    findings, choices = options(citations, question)
    i = pick(choices, family, threshold, legacy_reference_anchors=legacy_reference_anchors)
    if i is not None:
        primary, _ = incumbent.eligible_candidates(citations, question)
        selected = select_findings([choices[i][0]], primary, diversify=False)
        findings = findings[:2] + selected
    return [dict(f, method=POLICY) for f in findings]
